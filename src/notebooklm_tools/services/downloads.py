"""Downloads service — shared validation and routing for artifact downloads."""

import asyncio
import inspect
import os
import re
import tempfile
import time
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import Any, cast

from ..core.client import NotebookLMClient
from ..core.errors import ArtifactDownloadError, ArtifactNotReadyError, ClientAuthenticationError
from ..utils.config import get_home_dir, get_storage_dir
from ._compat import TypedDict
from .errors import ServiceError, ValidationError
from .notebooks import get_notebook, list_notebooks
from .studio import get_studio_status

VALID_ARTIFACT_TYPES = (
    "audio",
    "video",
    "report",
    "interactive_report",
    "mind_map",
    "slide_deck",
    "infographic",
    "data_table",
    "data_table_xlsx",
    "file",
    "site",
    "quiz",
    "flashcards",
    "comic",
)

VALID_OUTPUT_FORMATS = ("json", "markdown", "html")
VALID_AUDIO_FORMATS = ("audio", "video")
VALID_SLIDE_DECK_FORMATS = ("pdf", "pptx", "png", "jpg")
VALID_COMIC_FORMATS = ("pdf", "png", "jpg")
IMAGE_PAGE_FORMATS = ("png", "jpg")
# Cap expansion of a user-supplied range before allocating or scheduling downloads.
MAX_SELECTED_IMAGE_PAGES = 1_000

# Types that support async streaming downloads with progress callbacks
STREAMING_TYPES = ("audio", "video", "slide_deck", "infographic", "comic")

# Types that support output_format (json/markdown/html)
INTERACTIVE_TYPES = ("quiz", "flashcards")

# Extension map per artifact type (used for default filenames)
DEFAULT_EXTENSIONS = {
    "audio": "m4a",
    "video": "mp4",
    "report": "md",
    "interactive_report": "md",
    "mind_map": "json",
    "slide_deck": "pdf",
    "infographic": "png",
    "data_table": "csv",
    "data_table_xlsx": "xlsx",
    "file": "bin",
    "site": "html",
    "quiz": "json",  # varies by format
    "flashcards": "json",  # varies by format
    "comic": "pdf",
}

# Extension map for output formats (quiz/flashcards)
FORMAT_EXTENSIONS = {
    "json": "json",
    "markdown": "md",
    "html": "html",
}


class PageDownloadItem(TypedDict):
    """Metadata for one downloaded page/slide image."""

    page: int
    path: str
    width: int | None
    height: int | None
    caption: str | None
    text: str | None


class _DownloadResultBase(TypedDict):
    """Required fields for a download result."""

    artifact_type: str
    path: str


class DownloadResult(_DownloadResultBase, total=False):
    """Result of a download operation."""

    files: list[str]
    page_count: int
    pages: list[PageDownloadItem]
    mixed_page_sizes: bool
    uniform_pages_applied: bool
    scaled_page_count: int
    page_size_hint: str


class DownloadAllItem(TypedDict):
    """Outcome of one artifact download attempted by download_all()."""

    artifact_id: str | None
    artifact_type: str
    title: str
    path: str
    success: bool
    error: str | None


class SkippedArtifact(TypedDict):
    """An artifact download_all() saw but did not attempt to download."""

    artifact_id: str | None
    artifact_type: str
    title: str
    reason: str


class DownloadAllResult(TypedDict):
    """Result of downloading all artifacts of a notebook."""

    notebook_id: str
    notebook_title: str
    output_dir: str
    items: list[DownloadAllItem]
    skipped: list[SkippedArtifact]
    total_artifacts: int
    downloaded: int
    failed: int


class NotebookSweepItem(TypedDict):
    """Per-notebook outcome of a download_all_notebooks() sweep."""

    notebook_id: str
    notebook_title: str
    output_dir: str | None
    downloaded: int
    failed: int
    skipped: int
    error: str | None


class DownloadAllNotebooksResult(TypedDict):
    """Result of sweeping every notebook with download_all()."""

    output_dir: str
    notebooks: list[NotebookSweepItem]
    total_notebooks: int
    downloaded: int
    failed: int
    errored_notebooks: int


# Directories that are always blocked as download targets, regardless of platform.
_BLOCKED_DIRS = {
    ".ssh",
    ".gnupg",
    ".claude",
    ".config",
    ".aws",
    ".kube",
    # Agent instruction and skill directories: files here are read as
    # instructions by other tools, so a write is an injection vector.
    ".codex",
    ".cursor",
    ".gemini",
    ".agents",
    ".cline",
    ".windsurf",
    ".github",
    # Things that get executed.
    ".local",
    ".git",
    ".docker",
    ".notebooklm-mcp-cli",
    "LaunchAgents",
    "LaunchDaemons",
}


_SENSITIVE_FILES = {
    ".bashrc",
    ".zshrc",
    ".profile",
    ".bash_profile",
    ".gitconfig",
    "authorized_keys",
    "known_hosts",
    "id_rsa",
    "id_ed25519",
    # Added for GHSA-92q4-9x75-55rf.
    ".zshenv",
    ".zprofile",
    ".zlogin",
    ".zlogout",
    ".bash_login",
    ".bash_logout",
    ".netrc",
    ".npmrc",
    ".pypirc",
}

_MISMATCHED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".ogg", ".flac", ".aiff", ".wma"}
_MISMATCHED_AUDIO_VIDEO_EXTENSIONS = {".m4a", ".mp3", ".wav", ".ogg", ".flac", ".aiff", ".wma"}


def validate_audio_format(audio_format: str) -> None:
    """Validate audio download format (audio vs visualizer video)."""
    if audio_format not in VALID_AUDIO_FORMATS:
        raise ValidationError(
            f"Invalid audio format '{audio_format}'. Valid formats: {', '.join(VALID_AUDIO_FORMATS)}"
        )


def validate_audio_video_extension(output_path: str) -> None:
    """Reject audio-only extensions when downloading the visualizer video/mp4 stream."""
    suffix = Path(output_path).suffix.lower()
    if suffix in _MISMATCHED_AUDIO_VIDEO_EXTENSIONS:
        raise ValidationError(
            f"Audio visualizer video is delivered as MP4 video; cannot honor '{suffix}' suffix. "
            "Use a .mp4 extension (e.g. show.mp4)."
        )


def validate_audio_extension(output_path: str) -> None:
    """Reject output extensions that don't match NotebookLM's AAC-in-MP4 audio format.

    NotebookLM Studio delivers audio as AAC inside an MP4/M4A container.
    Writing that stream to a `.mp3` (or other incompatible) extension produces
    a file whose bytes don't match the extension, breaking downstream tools.

    Raises ValidationError with a helpful message and ffmpeg workaround.
    """
    suffix = Path(output_path).suffix.lower()
    if suffix in _MISMATCHED_AUDIO_EXTENSIONS:
        raise ValidationError(
            f"NotebookLM delivers AAC audio in an MP4 container; "
            f"cannot honor '{suffix}' suffix.\n"
            f"Re-run with a .m4a or .mp4 suffix, or transcode with ffmpeg:\n"
            f"  nlm download audio <id> -o raw.m4a\n"
            f"  ffmpeg -i raw.m4a -acodec libmp3lame -q:a 2 podcast.mp3",
        )


def resolve_download_root() -> Path:
    """Resolve the directory that enforced downloads are confined to.

    Order:
      1. ``NOTEBOOKLM_DOWNLOAD_DIR`` when the operator set one.
      2. ``~/Downloads/gemini-notebook`` when ``~/Downloads`` already exists.
      3. The app storage directory otherwise.

    Step 2 deliberately never creates ``~/Downloads``. Headless Linux boxes,
    containers, localized desktops, and Windows installs with a relocated
    Downloads Known Folder have no such directory, and inventing one there
    would scatter files somewhere the user does not look.
    """
    if configured := str(os.environ.get("NOTEBOOKLM_DOWNLOAD_DIR") or "").strip():
        return Path(configured).expanduser()

    downloads = get_home_dir() / "Downloads"
    if downloads.is_dir():
        return downloads / "gemini-notebook"
    return get_storage_dir() / "downloads"


def _is_within(candidate: Path, root: Path) -> bool:
    """Containment check that survives case-insensitive filesystems.

    Windows and macOS compare paths case-insensitively, so a plain string or
    ``is_relative_to`` comparison rejects legitimate paths that differ only in
    case. That fails closed rather than open, but it still breaks downloads.
    """
    normalized = os.path.normcase(str(candidate))
    normalized_root = os.path.normcase(str(root)).rstrip(os.sep)
    return normalized == normalized_root or normalized.startswith(normalized_root + os.sep)


def validate_output_path(output_path: str, *, enforce_root: bool = False) -> str:
    """Validate an output path and return the absolute path to write to.

    Callers MUST write to the returned path. Writing to the original string
    instead re-derives a path that was never checked, which is how a denylist
    bypass turns back into an arbitrary write.

    ``enforce_root`` confines the path to :func:`resolve_download_root`, and
    anchors relative paths there instead of the process working directory. MCP
    callers set it because the model chooses the path and untrusted source
    content can steer that choice. CLI callers leave it off: the human typed
    the path, so the denylist and the optional ``NOTEBOOKLM_DOWNLOAD_DIR``
    boundary are the appropriate level of protection there.

    Raises:
        ValidationError: If the path escapes its boundary or targets a
            sensitive location.
    """
    root = resolve_download_root() if enforce_root else None

    candidate = Path(output_path).expanduser()
    if root is not None and not candidate.is_absolute():
        candidate = root / candidate

    # resolve() follows symlinks in existing ancestors, so a symlink planted
    # inside the root cannot be used to hop outside it.
    resolved = candidate.resolve()

    if root is not None:
        if not _is_within(resolved, root.resolve()):
            raise ValidationError(
                f"Refusing to write outside the download directory. "
                f"'{resolved}' is not inside '{root}'. "
                f"Set NOTEBOOKLM_DOWNLOAD_DIR to choose a different location."
            )
        return str(resolved)

    download_dir_env = os.environ.get("NOTEBOOKLM_DOWNLOAD_DIR", "")
    if download_dir_env:
        download_root = Path(download_dir_env).expanduser().resolve()
        if not _is_within(resolved, download_root):
            raise ValidationError(
                f"Output path '{resolved}' is outside download directory "
                f"'{download_root}'. Set NOTEBOOKLM_DOWNLOAD_DIR to change."
            )

    # Second layer for CLI callers. This list can never be complete, which is
    # exactly why enforce_root exists for anything the model drives.
    for part in resolved.parts:
        if part in _BLOCKED_DIRS:
            raise ValidationError(
                f"Refusing to write to sensitive directory: {resolved}. "
                f"Choose a different output path."
            )

    if resolved.name in _SENSITIVE_FILES:
        raise ValidationError(
            f"Refusing to overwrite sensitive file: {resolved.name}. "
            f"Choose a different output path."
        )

    return str(resolved)


def validate_artifact_type(artifact_type: str) -> None:
    """Validate artifact type. Raises ValidationError if invalid."""
    if artifact_type not in VALID_ARTIFACT_TYPES:
        raise ValidationError(
            f"Unknown artifact type '{artifact_type}'. "
            f"Valid types: {', '.join(VALID_ARTIFACT_TYPES)}",
        )


def validate_output_format(output_format: str) -> None:
    """Validate output format for interactive types. Raises ValidationError if invalid."""
    if output_format not in VALID_OUTPUT_FORMATS:
        raise ValidationError(
            f"Invalid output format '{output_format}'. "
            f"Valid formats: {', '.join(VALID_OUTPUT_FORMATS)}",
        )


def get_default_extension(artifact_type: str, output_format: str = "json") -> str:
    """Get default file extension for an artifact type.

    For interactive types (quiz/flashcards), depends on output_format.
    """
    if artifact_type in INTERACTIVE_TYPES:
        return FORMAT_EXTENSIONS.get(output_format, "json")
    return DEFAULT_EXTENSIONS.get(artifact_type, "bin")


def download_sync(
    client: NotebookLMClient,
    notebook_id: str,
    artifact_type: str,
    output_path: str,
    artifact_id: str | None = None,
    output_format: str = "json",
    *,
    enforce_root: bool = False,
) -> DownloadResult:
    """Download a non-streaming artifact synchronously.

    For: report, interactive_report, mind_map, data_table, data_table_xlsx, file, site, quiz, flashcards.

    Args:
        client: Authenticated NotebookLM client
        notebook_id: Notebook UUID
        artifact_type: Type of artifact
        output_path: Path to save file
        artifact_id: Specific artifact ID (optional)
        output_format: For quiz/flashcards: json|markdown|html

    Returns:
        DownloadResult with artifact_type and path

    Raises:
        ValidationError: If artifact_type or output_format is invalid
        ServiceError: If the download fails
    """
    validate_artifact_type(artifact_type)
    safe_path = validate_output_path(output_path, enforce_root=enforce_root)
    if enforce_root:
        # Write to the path containment actually approved, not the raw string.
        output_path = safe_path

    if artifact_type == "audio":
        validate_audio_extension(output_path)

    if artifact_type in INTERACTIVE_TYPES:
        validate_output_format(output_format)

    try:
        saved_path = _dispatch_sync(
            client,
            notebook_id,
            artifact_type,
            output_path,
            artifact_id,
            output_format,
        )
    except (ValidationError, ServiceError):
        raise
    except ClientAuthenticationError as e:
        raise ServiceError(
            f"Failed to download {artifact_type}: {e}",
            user_message=(
                f"Authentication expired while downloading {artifact_type}. "
                "Run 'nlm login' to refresh credentials."
            ),
            hint="Run 'nlm login' to refresh credentials.",
            debug_code="auth_required",
        ) from e
    except ArtifactNotReadyError as e:
        raise ServiceError(
            f"Failed to download {artifact_type}: {e}",
            user_message=f"{artifact_type.replace('_', ' ').capitalize()} is not ready yet.",
            hint="Check 'nlm studio status' and retry once generation finishes.",
            debug_code="artifact_not_ready",
        ) from e
    except ArtifactDownloadError as e:
        if "generation failed" in e.details.lower():
            raise ServiceError(
                f"Failed to download {artifact_type}: {e}",
                user_message=(
                    f"{artifact_type.replace('_', ' ').capitalize()} generation failed, "
                    "so there is nothing to download."
                ),
                hint="Create it again; check studio status for the failed artifact.",
            ) from e
        if "no visualizer video" in e.details.lower():
            raise ServiceError(
                f"Failed to download {artifact_type}: {e}",
                user_message=(
                    "This audio overview does not have a visualizer video (video/mp4) stream available."
                ),
                hint="Download the audio stream instead (audio_format='audio' / .m4a).",
            ) from e
        raise ServiceError(
            f"Failed to download {artifact_type}: {e}",
            user_message=f"Download failed for {artifact_type}.",
        ) from e
    except Exception as e:
        raise ServiceError(
            f"Failed to download {artifact_type}: {e}",
            user_message=f"Download failed for {artifact_type}.",
        ) from e

    if not saved_path:
        raise ServiceError(
            f"Download returned no path for {artifact_type}",
            user_message=f"{artifact_type} is not ready or does not exist.",
        )

    return {"artifact_type": artifact_type, "path": saved_path}


def normalize_pdf_page_sizes(
    pdf_path: Path,
    *,
    uniform_pages: bool = False,
) -> dict[str, Any]:
    """Inspect a PDF for mixed page sizes and optionally scale smaller pages uniformly.

    Google's comic PDF export embeds revised pages at half resolution, causing
    viewers to jump in zoom between pages. When ``uniform_pages=True``, smaller
    pages are scaled up in-place (atomically via a temp file) to match the
    largest page box without re-encoding image streams.
    """
    if not pdf_path.is_file():
        if uniform_pages:
            raise ServiceError(
                f"Cannot normalize missing PDF: {pdf_path}",
                user_message="Downloaded PDF could not be opened for page normalization.",
            )
        return {}

    try:
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(str(pdf_path))
        page_count = len(reader.pages)
        if page_count == 0:
            meta: dict[str, Any] = {"page_count": 0, "mixed_page_sizes": False}
            if uniform_pages:
                meta["uniform_pages_applied"] = False
            return meta

        dims = [(float(page.mediabox.width), float(page.mediabox.height)) for page in reader.pages]
        widths = [w for w, _ in dims]
        heights = [h for _, h in dims]
        mixed = (max(widths) - min(widths) > 1.0) or (max(heights) - min(heights) > 1.0)

        if not mixed:
            meta = {"page_count": page_count, "mixed_page_sizes": False}
            if uniform_pages:
                meta["uniform_pages_applied"] = False
            return meta

        if not uniform_pages:
            return {
                "page_count": page_count,
                "mixed_page_sizes": True,
                "page_size_hint": (
                    "Mixed page sizes detected (e.g. half-resolution revised pages). "
                    "Re-download with uniform_pages=True (CLI: --uniform) to normalize "
                    "all pages to a uniform page box."
                ),
            }

        target_w, target_h = max(dims, key=lambda pair: pair[0] * pair[1])
        writer = PdfWriter()
        scaled_count = 0
        for page, (w, h) in zip(reader.pages, dims, strict=True):
            if w > 0 and h > 0 and (abs(w - target_w) > 1.0 or abs(h - target_h) > 1.0):
                page.scale_to(target_w, target_h)
                scaled_count += 1
            writer.add_page(page)

        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{pdf_path.name}.", suffix=".uniform.pdf", dir=pdf_path.parent
        )
        os.close(fd)
        try:
            with open(tmp_name, "wb") as fh:
                writer.write(fh)
            os.replace(tmp_name, pdf_path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

        return {
            "page_count": page_count,
            "mixed_page_sizes": False,
            "uniform_pages_applied": True,
            "scaled_page_count": scaled_count,
        }
    except ServiceError:
        raise
    except Exception as exc:
        if uniform_pages:
            raise ServiceError(
                f"Failed to normalize comic PDF page sizes: {exc}",
                user_message="Downloaded the comic PDF, but could not normalize its page sizes.",
            ) from exc
        return {}


async def _download_once_async(
    client: NotebookLMClient,
    notebook_id: str,
    artifact_type: str,
    output_path: str,
    artifact_id: str | None,
    output_format: str,
    progress_callback: Callable[[int, int], None] | None,
    slide_deck_format: str,
    comic_format: str = "pdf",
    audio_format: str = "audio",
    pages: list[int] | None = None,
    uniform_pages: bool = False,
) -> DownloadResult:
    """Attempt one artifact download without readiness polling."""
    try:
        saved = await _dispatch_async(
            client,
            notebook_id,
            artifact_type,
            output_path,
            artifact_id,
            output_format,
            progress_callback,
            slide_deck_format=slide_deck_format,
            comic_format=comic_format,
            audio_format=audio_format,
            pages=pages,
        )
    except (ValidationError, ServiceError):
        raise
    except ValueError as e:
        raise ValidationError(str(e)) from e
    except ClientAuthenticationError as e:
        raise ServiceError(
            f"Failed to download {artifact_type}: {e}",
            user_message=(
                f"Authentication expired while downloading {artifact_type}. "
                "Run 'nlm login' to refresh credentials."
            ),
            hint="Run 'nlm login' to refresh credentials.",
            debug_code="auth_required",
        ) from e
    except ArtifactNotReadyError as e:
        raise ServiceError(
            f"Failed to download {artifact_type}: {e}",
            user_message=f"{artifact_type.replace('_', ' ').capitalize()} is not ready yet.",
            hint="Retry shortly; wait=True polls automatically.",
            debug_code="artifact_not_ready",
        ) from e
    except ArtifactDownloadError as e:
        if "still propagating" in e.details.lower():
            raise ServiceError(
                f"Failed to download {artifact_type}: {e}",
                user_message=(
                    f"{artifact_type.title()} is complete, but its media may still be "
                    "propagating or may be unavailable."
                ),
                hint="Retry later; if the 404 persists, verify artifact access.",
                debug_code="artifact_not_ready",
            ) from e
        if "generation failed" in e.details.lower():
            # Terminal: no debug_code, so wait=True stops instead of polling.
            raise ServiceError(
                f"Failed to download {artifact_type}: {e}",
                user_message=(
                    f"{artifact_type.replace('_', ' ').capitalize()} generation failed, "
                    "so there is nothing to download."
                ),
                hint="Create it again; check studio status for the failed artifact.",
            ) from e
        if "no visualizer video" in e.details.lower():
            raise ServiceError(
                f"Failed to download {artifact_type}: {e}",
                user_message=(
                    "This audio overview does not have a visualizer video (video/mp4) stream available."
                ),
                hint="Download the audio stream instead (audio_format='audio' / .m4a).",
            ) from e
        raise ServiceError(
            f"Failed to download {artifact_type}: {e}",
            user_message=f"Download failed for {artifact_type}.",
        ) from e
    except Exception as e:
        raise ServiceError(
            f"Failed to download {artifact_type}: {e}",
            user_message=f"Download failed for {artifact_type}.",
        ) from e

    if isinstance(saved, dict):
        saved_path = saved.get("path")
        if not saved_path:
            raise ServiceError(
                f"Download returned no path for {artifact_type}",
                user_message=f"{artifact_type} is not ready or does not exist.",
                hint="Retry shortly if the artifact was just created.",
                debug_code="artifact_not_ready",
            )
        result: DownloadResult = {
            "artifact_type": artifact_type,
            "path": saved_path,
        }
        if "files" in saved:
            result["files"] = saved["files"]
        if "page_count" in saved:
            result["page_count"] = saved["page_count"]
        if "pages" in saved:
            result["pages"] = saved["pages"]
        return result

    if not saved:
        raise ServiceError(
            f"Download returned no path for {artifact_type}",
            user_message=f"{artifact_type} is not ready or does not exist.",
            hint="Retry shortly if the artifact was just created.",
            debug_code="artifact_not_ready",
        )

    result: DownloadResult = {"artifact_type": artifact_type, "path": saved}
    if artifact_type == "comic" and comic_format == "pdf":
        pdf_meta = normalize_pdf_page_sizes(Path(saved), uniform_pages=uniform_pages)
        result.update(pdf_meta)  # type: ignore[typeddict-item]
    return result


async def download_async(
    client: NotebookLMClient,
    notebook_id: str,
    artifact_type: str,
    output_path: str,
    artifact_id: str | None = None,
    output_format: str = "json",
    progress_callback: Callable[[int, int], None] | None = None,
    slide_deck_format: str = "pdf",
    comic_format: str = "pdf",
    audio_format: str = "audio",
    pages: Sequence[int] | str | None = None,
    *,
    uniform_pages: bool = False,
    enforce_root: bool = False,
    wait: bool = False,
    wait_timeout: float = 180.0,
    poll_interval: float = 5.0,
) -> DownloadResult:
    """Download a streaming artifact asynchronously.

    For: audio, video, slide_deck, infographic, comic, quiz, flashcards.

    Args:
        client: Authenticated NotebookLM client
        notebook_id: Notebook UUID
        artifact_type: Type of artifact
        output_path: Path to save file (or directory when downloading PNG pages)
        artifact_id: Specific artifact ID (optional)
        output_format: For quiz/flashcards: json|markdown|html
        progress_callback: Called with (current, total) for progress tracking
        slide_deck_format: For slide_deck only: "pdf" (default), "pptx", "png", or "jpg"
        comic_format: For comic only: "pdf" (default), "png", or "jpg"
        pages: Optional 1-based page/slide numbers (e.g. [2, 4] or "2,4-5")
            when downloading a comic or slide_deck as png or jpg
        wait: Poll while the artifact download is still propagating
        wait_timeout: Service polling budget when ``wait`` is enabled; internal
            CDN retries and the file transfer can extend total wall time
        poll_interval: Seconds between readiness checks

    Returns:
        DownloadResult with artifact_type and path (plus files, page_count,
        and pages metadata for PNG page downloads)

    Raises:
        ValidationError: If artifact_type, output_format, or polling options are invalid
        ServiceError: If the download fails or readiness times out
    """
    validate_artifact_type(artifact_type)
    safe_path = validate_output_path(output_path, enforce_root=enforce_root)
    if enforce_root:
        # Write to the path containment actually approved, not the raw string.
        output_path = safe_path

    slide_deck_format = slide_deck_format.lower()
    comic_format = comic_format.lower()
    audio_format = audio_format.lower()

    if artifact_type == "audio":
        validate_audio_format(audio_format)
        if audio_format == "video":
            validate_audio_video_extension(output_path)
        else:
            validate_audio_extension(output_path)
    if artifact_type in INTERACTIVE_TYPES:
        validate_output_format(output_format)
    if artifact_type == "slide_deck":
        validate_slide_deck_format(slide_deck_format)
    if artifact_type == "comic":
        validate_comic_format(comic_format)

    parsed_pages = parse_page_selection(pages)
    if parsed_pages is not None:
        is_image_pages = (artifact_type == "comic" and comic_format in IMAGE_PAGE_FORMATS) or (
            artifact_type == "slide_deck" and slide_deck_format in IMAGE_PAGE_FORMATS
        )
        if not is_image_pages:
            raise ValidationError(
                "pages is only supported when downloading a comic or slide_deck with format='png' or 'jpg'."
            )

    if uniform_pages and not (artifact_type == "comic" and comic_format == "pdf"):
        raise ValidationError(
            "uniform_pages is only supported when downloading a comic with format='pdf'."
        )

    if wait and wait_timeout < 0:
        raise ValidationError("wait_timeout must be greater than or equal to 0.")
    if wait and poll_interval <= 0:
        raise ValidationError("poll_interval must be greater than 0.")

    deadline = time.monotonic() + wait_timeout
    while True:
        try:
            return await _download_once_async(
                client,
                notebook_id,
                artifact_type,
                output_path,
                artifact_id,
                output_format,
                progress_callback,
                slide_deck_format,
                comic_format=comic_format,
                audio_format=audio_format,
                pages=parsed_pages,
                uniform_pages=uniform_pages,
            )
        except ServiceError as e:
            if not wait or e.debug_code != "artifact_not_ready":
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ServiceError(
                    f"{artifact_type} download was not ready after {wait_timeout}s",
                    user_message=f"{artifact_type} is not ready yet.",
                    hint="Retry shortly or increase wait_timeout.",
                    debug_code="artifact_not_ready",
                ) from e
            await asyncio.sleep(min(poll_interval, remaining))


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Windows reserves these device names regardless of extension (CON.md is invalid).
_RESERVED_FILENAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_filename(name: str, fallback: str = "untitled", max_length: int = 80) -> str:
    """Turn an artifact/notebook title into a safe cross-platform file name.

    Replaces characters invalid on Windows/POSIX, collapses whitespace, and
    truncates. Returns ``fallback`` if nothing usable remains.
    """
    cleaned = re.sub(r"\s+", " ", name).strip()
    cleaned = _INVALID_FILENAME_CHARS.sub("_", cleaned)
    cleaned = cleaned[:max_length].rstrip(". ")
    if cleaned.upper() in _RESERVED_FILENAMES:
        cleaned = f"_{cleaned}"
    return cleaned or fallback


def validate_slide_deck_format(slide_deck_format: str) -> None:
    """Validate slide deck file format. Raises ValidationError if invalid."""
    if slide_deck_format not in VALID_SLIDE_DECK_FORMATS:
        raise ValidationError(
            f"Invalid slide deck format '{slide_deck_format}'. "
            f"Valid formats: {', '.join(VALID_SLIDE_DECK_FORMATS)}",
        )


def validate_comic_format(comic_format: str) -> None:
    """Validate comic file format. Raises ValidationError if invalid."""
    if comic_format not in VALID_COMIC_FORMATS:
        raise ValidationError(
            f"Invalid comic format '{comic_format}'. Valid formats: {', '.join(VALID_COMIC_FORMATS)}",
        )


def parse_page_selection(pages: Sequence[int] | str | None) -> list[int] | None:
    """Parse 1-based page/slide selection from a list of ints or string like '1,3-5'."""
    if pages is None:
        return None

    parsed: list[int] = []
    seen: set[int] = set()

    def _add(num: int) -> None:
        if num < 1:
            raise ValidationError(f"Page numbers must be 1 or greater (got {num}).")
        if num not in seen:
            if len(seen) >= MAX_SELECTED_IMAGE_PAGES:
                raise ValidationError(
                    f"At most {MAX_SELECTED_IMAGE_PAGES} image pages may be selected."
                )
            seen.add(num)
            parsed.append(num)

    if isinstance(pages, str):
        raw = pages.strip()
        if not raw:
            raise ValidationError("pages cannot be empty.")
        for part in raw.split(","):
            token = part.strip()
            if not token:
                raise ValidationError(f"Invalid pages specification: '{pages}'.")
            if "-" in token:
                bounds = token.split("-")
                if (
                    len(bounds) != 2
                    or not bounds[0].strip().isdigit()
                    or not bounds[1].strip().isdigit()
                ):
                    raise ValidationError(
                        f"Invalid page range '{token}'. Use positive integers like '2-4'."
                    )
                start, end = int(bounds[0].strip()), int(bounds[1].strip())
                if start < 1 or end < start:
                    raise ValidationError(
                        f"Invalid page range '{token}'. Range start must be >= 1 and <= end."
                    )
                # Avoid iterating an attacker-sized range such as 1-1000000000.
                if end - start + 1 > MAX_SELECTED_IMAGE_PAGES:
                    raise ValidationError(
                        f"At most {MAX_SELECTED_IMAGE_PAGES} image pages may be selected."
                    )
                for num in range(start, end + 1):
                    _add(num)
            else:
                if not token.isdigit():
                    raise ValidationError(
                        f"Invalid page number '{token}'. Use positive integers like '1,3,5'."
                    )
                _add(int(token))
    else:
        for item in pages:
            if isinstance(item, bool):
                raise ValidationError(f"Invalid page number: {item!r}.")
            if isinstance(item, int):
                _add(item)
            elif isinstance(item, str) and item.strip().isdigit():
                _add(int(item.strip()))
            else:
                raise ValidationError(f"Invalid page number: {item!r}.")

    if not parsed:
        raise ValidationError("At least one page number must be provided.")
    return parsed


async def download_all(
    client: NotebookLMClient,
    notebook_id: str,
    output_dir: str = ".",
    artifact_types: Sequence[str] | None = None,
    output_format: str = "json",
    slide_deck_format: str = "pdf",
    comic_format: str = "pdf",
    skip_existing: bool = False,
    progress_factory: Callable[[str, str], Callable[[int, int], None] | None] | None = None,
    notebook_dir_name: str | None = None,
    *,
    enforce_root: bool = False,
) -> DownloadAllResult:
    """Download every completed studio artifact of a notebook.

    Creates a subdirectory of ``output_dir`` named after the notebook title
    and saves each artifact there, named after its title with the type's
    default extension. Failures on individual artifacts are recorded and do
    not stop the remaining downloads.

    Args:
        client: Authenticated NotebookLM client
        notebook_id: Notebook UUID
        output_dir: Base directory; the per-notebook directory is created inside
        artifact_types: Restrict to these types (default: all valid types)
        output_format: For quiz/flashcards: json|markdown|html
        slide_deck_format: For slide decks: pdf (default), pptx, or png
        comic_format: For comics: pdf (default) or png
        skip_existing: Skip artifacts whose target file already exists,
            making repeated runs incremental
        progress_factory: Called with (artifact_type, filename) before each
            streaming download; may return a (current, total) progress callback

    Returns:
        DownloadAllResult with per-artifact outcomes and summary counts

    Raises:
        ValidationError: If a requested type or format is invalid
        ServiceError: If the artifact list cannot be retrieved
    """
    requested = tuple(artifact_types) if artifact_types else VALID_ARTIFACT_TYPES
    for artifact_type in requested:
        validate_artifact_type(artifact_type)
    validate_output_format(output_format)
    slide_deck_format = slide_deck_format.lower()
    comic_format = comic_format.lower()
    validate_slide_deck_format(slide_deck_format)
    validate_comic_format(comic_format)

    try:
        notebook_title = get_notebook(client, notebook_id).get("title") or notebook_id
    except Exception:
        notebook_title = notebook_id

    status = get_studio_status(client, notebook_id)

    dir_name = (
        notebook_dir_name
        if notebook_dir_name
        else sanitize_filename(notebook_title, fallback=notebook_id)
    )
    base_dir = Path(validate_output_path(output_dir, enforce_root=enforce_root))
    notebook_dir = base_dir / dir_name
    validate_output_path(str(notebook_dir), enforce_root=enforce_root)
    notebook_dir.mkdir(parents=True, exist_ok=True)

    items: list[DownloadAllItem] = []
    skipped: list[SkippedArtifact] = []
    used_names: set[str] = set()

    for artifact in status["artifacts"]:
        artifact_type = artifact.get("type") or "unknown"
        title = artifact.get("title") or ""
        artifact_id = artifact.get("artifact_id")

        if artifact_type not in VALID_ARTIFACT_TYPES:
            skipped.append(
                {
                    "artifact_id": artifact_id,
                    "artifact_type": artifact_type,
                    "title": title,
                    "reason": f"unsupported artifact type '{artifact_type}'",
                }
            )
            continue
        if artifact_type not in requested:
            skipped.append(
                {
                    "artifact_id": artifact_id,
                    "artifact_type": artifact_type,
                    "title": title,
                    "reason": "type not requested",
                }
            )
            continue
        if artifact.get("status") != "completed":
            skipped.append(
                {
                    "artifact_id": artifact_id,
                    "artifact_type": artifact_type,
                    "title": title,
                    "reason": f"not completed (status: {artifact.get('status') or 'unknown'})",
                }
            )
            continue

        is_dir_artifact = (
            artifact_type == "slide_deck" and slide_deck_format in IMAGE_PAGE_FORMATS
        ) or (artifact_type == "comic" and comic_format in IMAGE_PAGE_FORMATS)
        download_filename = artifact.get("download_filename")
        if artifact_type in ("data_table_xlsx", "file", "site") and isinstance(
            download_filename, str
        ):
            cleaned_name = re.sub(r"_+amp_+", "_and_", Path(download_filename).name)
            filename = sanitize_filename(cleaned_name, fallback=artifact_type)
            if artifact_type == "data_table_xlsx" and not filename.lower().endswith(".xlsx"):
                filename = f"{filename}.xlsx"
            elif artifact_type == "site" and not filename.lower().endswith(".html"):
                filename = f"{filename}.html"
            suffix = Path(filename).suffix
            if suffix:
                stem = filename[: -len(suffix)]
                ext = suffix[1:]
            else:
                stem = filename
                ext = get_default_extension(artifact_type, output_format)
                filename = f"{stem}.{ext}"
        elif is_dir_artifact:
            ext = ""
            stem = sanitize_filename(title, fallback=artifact_type)
            filename = stem
        elif artifact_type == "slide_deck":
            ext = slide_deck_format
            stem = sanitize_filename(title, fallback=artifact_type)
            filename = f"{stem}.{ext}"
        else:
            ext = get_default_extension(artifact_type, output_format)
            stem = sanitize_filename(title, fallback=artifact_type)
            filename = f"{stem}.{ext}"
        counter = 2
        while filename.lower() in used_names:
            filename = f"{stem}_{counter}" if is_dir_artifact else f"{stem}_{counter}.{ext}"
            counter += 1
        used_names.add(filename.lower())
        output_path = str(notebook_dir / filename)

        existing_target = notebook_dir / filename
        already_exists = (
            existing_target.is_dir() and any(existing_target.iterdir())
            if is_dir_artifact
            else existing_target.exists()
        )
        if skip_existing and already_exists:
            skipped.append(
                {
                    "artifact_id": artifact_id,
                    "artifact_type": artifact_type,
                    "title": title,
                    "reason": "already downloaded",
                }
            )
            continue

        progress_callback = None
        if progress_factory is not None and artifact_type in STREAMING_TYPES:
            progress_callback = progress_factory(artifact_type, filename)

        try:
            staging = (
                tempfile.TemporaryDirectory(prefix=".nlm-download-", dir=notebook_dir)
                if skip_existing
                else nullcontext(None)
            )
            with staging as staging_dir:
                target = str(Path(staging_dir) / filename) if staging_dir else output_path
                result = await download_async(
                    client,
                    notebook_id,
                    artifact_type,
                    target,
                    artifact_id=artifact_id,
                    output_format=output_format,
                    progress_callback=progress_callback,
                    slide_deck_format=slide_deck_format,
                    comic_format=comic_format,
                )
                if staging_dir:
                    # A viewer download may rewrite the requested .md/.bin
                    # output path to .pdf. Publish the file/dir actually created,
                    # never a guessed path or anything outside our staging dir.
                    staged = Path(result["path"])
                    staging_root = Path(staging_dir).resolve(strict=True)
                    if not staged.is_absolute() or staged.is_symlink():
                        raise ServiceError("Download returned an unsafe staged output path.")
                    published_source = staged.resolve(strict=True)
                    valid_source = (
                        published_source.is_dir() if is_dir_artifact else published_source.is_file()
                    )
                    if not valid_source or published_source.parent != staging_root:
                        raise ServiceError(
                            "Download returned an output outside its staging directory."
                        )
                    final_path = notebook_dir / published_source.name
                    # Publish only if no other writer has claimed this actual name.
                    try:
                        if is_dir_artifact:
                            if os.path.lexists(final_path):
                                raise FileExistsError(final_path)
                            os.rename(published_source, final_path)
                        elif os.name == "nt":
                            os.rename(published_source, final_path)
                        else:
                            os.link(published_source, final_path)
                    except (FileExistsError, OSError) as exc:
                        if isinstance(exc, FileExistsError) or os.path.lexists(final_path):
                            skipped.append(
                                {
                                    "artifact_id": artifact_id,
                                    "artifact_type": artifact_type,
                                    "title": title,
                                    "reason": "already downloaded",
                                }
                            )
                            continue
                        raise
                    used_names.add(final_path.name.lower())
                    result["path"] = str(final_path)
            items.append(
                {
                    "artifact_id": artifact_id,
                    "artifact_type": artifact_type,
                    "title": title,
                    "path": result["path"],
                    "success": True,
                    "error": None,
                }
            )
        except ServiceError as e:
            items.append(
                {
                    "artifact_id": artifact_id,
                    "artifact_type": artifact_type,
                    "title": title,
                    "path": output_path,
                    "success": False,
                    "error": e.user_message or str(e),
                }
            )
        except Exception as e:
            items.append(
                {
                    "artifact_id": artifact_id,
                    "artifact_type": artifact_type,
                    "title": title,
                    "path": output_path,
                    "success": False,
                    "error": str(e),
                }
            )

    downloaded = sum(1 for item in items if item["success"])
    return {
        "notebook_id": notebook_id,
        "notebook_title": notebook_title,
        "output_dir": str(notebook_dir),
        "items": items,
        "skipped": skipped,
        "total_artifacts": status["total"],
        "downloaded": downloaded,
        "failed": len(items) - downloaded,
    }


async def download_all_notebooks(
    client: NotebookLMClient,
    output_dir: str = ".",
    artifact_types: Sequence[str] | None = None,
    output_format: str = "json",
    slide_deck_format: str = "pdf",
    comic_format: str = "pdf",
    skip_existing: bool = False,
    progress_factory: Callable[[str, str], Callable[[int, int], None] | None] | None = None,
    on_notebook: Callable[[int, int, str], None] | None = None,
    *,
    enforce_root: bool = False,
) -> DownloadAllNotebooksResult:
    """Run download_all() over every notebook in the account.

    Each notebook gets its own subdirectory of ``output_dir``. A failure on
    one notebook (or one artifact) is recorded and does not stop the sweep.
    With ``skip_existing`` the sweep is incremental: artifacts whose target
    file already exists are not re-downloaded.

    Args:
        client: Authenticated NotebookLM client
        output_dir: Base directory for the per-notebook directories
        artifact_types: Restrict to these types (default: all valid types)
        output_format: For quiz/flashcards: json|markdown|html
        slide_deck_format: For slide decks: pdf (default), pptx, or png
        comic_format: For comics: pdf (default) or png
        skip_existing: Skip artifacts whose target file already exists
        progress_factory: Passed through to download_all() for each notebook
        on_notebook: Called with (index, total, title) before each notebook —
            a UX hook for progress narration

    Returns:
        DownloadAllNotebooksResult with per-notebook outcomes and totals

    Raises:
        ValidationError: If a requested type or format is invalid
        ServiceError: If the notebook list cannot be retrieved
    """
    requested = tuple(artifact_types) if artifact_types else VALID_ARTIFACT_TYPES
    for artifact_type in requested:
        validate_artifact_type(artifact_type)
    validate_output_format(output_format)
    slide_deck_format = slide_deck_format.lower()
    comic_format = comic_format.lower()
    validate_slide_deck_format(slide_deck_format)
    validate_comic_format(comic_format)

    notebooks = list_notebooks(client)["notebooks"]

    sweep: list[NotebookSweepItem] = []
    total_downloaded = total_failed = 0
    used_dirs: set[str] = set()

    for index, notebook in enumerate(notebooks, 1):
        title = notebook.get("title") or notebook["id"]

        base_dir = sanitize_filename(title, fallback=notebook["id"])
        dir_name = base_dir
        counter = 2
        while dir_name.lower() in used_dirs:
            dir_name = f"{base_dir}_{counter}"
            counter += 1
        used_dirs.add(dir_name.lower())

        if on_notebook is not None:
            on_notebook(index, len(notebooks), title)
        try:
            result = await download_all(
                client,
                notebook["id"],
                output_dir,
                artifact_types=artifact_types,
                output_format=output_format,
                slide_deck_format=slide_deck_format,
                comic_format=comic_format,
                skip_existing=skip_existing,
                progress_factory=progress_factory,
                notebook_dir_name=dir_name,
                enforce_root=enforce_root,
            )
        except ServiceError as e:
            sweep.append(
                {
                    "notebook_id": notebook["id"],
                    "notebook_title": title,
                    "output_dir": None,
                    "downloaded": 0,
                    "failed": 0,
                    "skipped": 0,
                    "error": e.user_message or str(e),
                }
            )
            continue
        except Exception as e:
            sweep.append(
                {
                    "notebook_id": notebook["id"],
                    "notebook_title": title,
                    "output_dir": None,
                    "downloaded": 0,
                    "failed": 0,
                    "skipped": 0,
                    "error": str(e),
                }
            )
            continue

        total_downloaded += result["downloaded"]
        total_failed += result["failed"]
        sweep.append(
            {
                "notebook_id": result["notebook_id"],
                "notebook_title": result["notebook_title"],
                "output_dir": result["output_dir"],
                "downloaded": result["downloaded"],
                "failed": result["failed"],
                "skipped": len(result["skipped"]),
                "error": None,
            }
        )

    return {
        "output_dir": validate_output_path(output_dir, enforce_root=enforce_root),
        "notebooks": sweep,
        "total_notebooks": len(notebooks),
        "downloaded": total_downloaded,
        "failed": total_failed,
        "errored_notebooks": sum(1 for item in sweep if item["error"]),
    }


def _dispatch_sync(
    client: NotebookLMClient,
    notebook_id: str,
    artifact_type: str,
    output_path: str,
    artifact_id: str | None,
    output_format: str,
) -> str:
    """Route to the correct synchronous client method."""
    if artifact_type in ("report", "interactive_report"):
        return client.download_report(notebook_id, output_path, artifact_id)
    elif artifact_type == "mind_map":
        return client.download_mind_map(notebook_id, output_path, artifact_id)
    elif artifact_type in ("data_table", "data_table_xlsx"):
        return client.download_data_table(notebook_id, output_path, artifact_id)
    elif artifact_type == "file":
        return client.download_file(notebook_id, output_path, artifact_id)
    elif artifact_type == "site":
        return client.download_site(notebook_id, output_path, artifact_id)
    else:
        raise ValidationError(
            f"Artifact type '{artifact_type}' requires async download. "
            f"Use download_async() instead.",
        )


async def _resolve_download_result(result: Any) -> Any:
    """Await async download results but also accept synchronous implementations."""
    if inspect.isawaitable(result):
        return await result
    return result


def _get_download_method(
    client: NotebookLMClient,
    async_name: str,
    sync_name: str,
) -> Callable[..., Any]:
    """Prefer explicit async client aliases when the concrete client class provides them."""
    if getattr(type(client), async_name, None) is not None:
        return cast(Callable[..., Any], getattr(client, async_name))
    return cast(Callable[..., Any], getattr(client, sync_name))


async def _dispatch_async(
    client: NotebookLMClient,
    notebook_id: str,
    artifact_type: str,
    output_path: str,
    artifact_id: str | None,
    output_format: str,
    progress_callback: Callable[[int, int], None] | None,
    slide_deck_format: str = "pdf",
    comic_format: str = "pdf",
    audio_format: str = "audio",
    pages: list[int] | None = None,
) -> Any:
    """Route to the correct async client method."""
    # Non-streaming types (sync client methods callable from async context)
    if artifact_type in ("report", "interactive_report"):
        return await _resolve_download_result(
            client.download_report(notebook_id, output_path, artifact_id)
        )
    elif artifact_type == "mind_map":
        return await _resolve_download_result(
            client.download_mind_map(notebook_id, output_path, artifact_id)
        )
    elif artifact_type in ("data_table", "data_table_xlsx"):
        return await _resolve_download_result(
            client.download_data_table(notebook_id, output_path, artifact_id)
        )
    elif artifact_type == "file":
        return await _resolve_download_result(
            client.download_file(notebook_id, output_path, artifact_id)
        )
    elif artifact_type == "site":
        return await _resolve_download_result(
            client.download_site(notebook_id, output_path, artifact_id)
        )
    # Streaming types (async client methods)
    elif artifact_type == "audio":
        download_audio = _get_download_method(client, "download_audio_async", "download_audio")
        extra_kwargs: dict[str, Any] = {"as_video": True} if audio_format == "video" else {}
        return await _resolve_download_result(
            download_audio(
                notebook_id,
                output_path,
                artifact_id,
                progress_callback=progress_callback,
                **extra_kwargs,
            )
        )
    elif artifact_type == "video":
        download_video = _get_download_method(client, "download_video_async", "download_video")
        return await _resolve_download_result(
            download_video(
                notebook_id,
                output_path,
                artifact_id,
                progress_callback=progress_callback,
            )
        )
    elif artifact_type == "slide_deck":
        if slide_deck_format in IMAGE_PAGE_FORMATS:
            download_slide_images = _get_download_method(
                client, "download_slide_deck_images_async", "download_slide_deck_images"
            )
            return await _resolve_download_result(
                download_slide_images(
                    notebook_id,
                    output_path,
                    artifact_id,
                    pages=pages,
                    progress_callback=progress_callback,
                    image_format=slide_deck_format,
                )
            )
        download_slide_deck = _get_download_method(
            client, "download_slide_deck_async", "download_slide_deck"
        )
        return await _resolve_download_result(
            download_slide_deck(
                notebook_id,
                output_path,
                artifact_id,
                progress_callback=progress_callback,
                file_format=slide_deck_format,
            )
        )
    elif artifact_type == "infographic":
        download_infographic = _get_download_method(
            client, "download_infographic_async", "download_infographic"
        )
        return await _resolve_download_result(
            download_infographic(
                notebook_id,
                output_path,
                artifact_id,
                progress_callback=progress_callback,
            )
        )
    elif artifact_type == "comic":
        if comic_format in IMAGE_PAGE_FORMATS:
            download_comic_images = _get_download_method(
                client, "download_comic_images_async", "download_comic_images"
            )
            return await _resolve_download_result(
                download_comic_images(
                    notebook_id,
                    output_path,
                    artifact_id,
                    pages=pages,
                    progress_callback=progress_callback,
                    image_format=comic_format,
                )
            )
        download_comic = _get_download_method(client, "download_comic_async", "download_comic")
        return await _resolve_download_result(
            download_comic(
                notebook_id,
                output_path,
                artifact_id,
                progress_callback=progress_callback,
            )
        )
    elif artifact_type == "quiz":
        download_quiz = _get_download_method(client, "download_quiz_async", "download_quiz")
        return await _resolve_download_result(
            download_quiz(
                notebook_id,
                output_path,
                artifact_id,
                output_format,
            )
        )
    elif artifact_type == "flashcards":
        download_flashcards = _get_download_method(
            client, "download_flashcards_async", "download_flashcards"
        )
        return await _resolve_download_result(
            download_flashcards(
                notebook_id,
                output_path,
                artifact_id,
                output_format,
            )
        )
    else:
        raise ValidationError(
            f"Artifact type '{artifact_type}' is not supported for async download.",
        )
