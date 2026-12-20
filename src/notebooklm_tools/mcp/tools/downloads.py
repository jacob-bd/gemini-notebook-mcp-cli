"""Download tools - Consolidated download_artifact for all artifact types."""

import asyncio

from ...services import ServiceError, ValidationError
from ...services import downloads as downloads_service
from ._utils import ResultDict, coerce_list, error_result, get_client, logged_tool


@logged_tool()
def download_artifact(
    notebook_id: str,
    artifact_type: str,
    output_path: str,
    artifact_id: str | None = None,
    output_format: str = "json",
    audio_format: str = "audio",
    slide_deck_format: str = "pdf",
    comic_format: str = "pdf",
    pages: list[int] | str | None = None,
    uniform_pages: bool = False,
    wait: bool = False,
    wait_timeout: float = 180.0,
    poll_interval: float = 5.0,
) -> ResultDict:
    """Download any NotebookLM artifact to a file (or directory of PNG/JPG images).

    Downloads are staged atomically and are idempotent (re-running overwrites
    the same destination cleanly, so it is safe to retry after a client or
    bridge timeout).

    Unified download tool replacing 9 separate download tools.
    Supports all artifact types: audio, video, report, mind_map, slide_deck,
    infographic, data_table, file, site, quiz, flashcards, comic.

    Args:
        notebook_id: Notebook UUID
        artifact_type: Type of artifact to download:
            - audio: Audio Overview (M4A/MP4 audio by default; pass audio_format="video"
              with a .mp4 output_path to download the visualizer MP4 video when available,
              such as for Immersive Audio Overviews)
            - video: Video Overview (MP4)
            - report: Report (Markdown)
            - mind_map: Mind Map (JSON)
            - slide_deck: Slide Deck (PDF, PPTX, or per-slide images via slide_deck_format="png"|"jpg")
            - infographic: Infographic (PNG)
            - data_table: Data Table (CSV)
            - data_table_xlsx: Data Table Excel export (XLSX)
            - file: Generic Studio file export
            - site: Interactive site / web app (HTML). Sites take 2-5 minutes to
              generate. Poll studio_status on short calls, then download with wait=False
              once completed (or use wait=True only on hosts without short per-call timeouts).
            - quiz: Quiz (json|markdown|html)
            - flashcards: Flashcards (json|markdown|html)
            - comic: Comic (PDF, or per-page images via comic_format="png"|"jpg"; "jpg"
              downloads ~6x smaller full-res JPEGs that stay under 5 MB vision API caps).
              Comics take 2-15 minutes to generate. On bridged/remote MCP clients with
              short per-call timeouts (~60-140s), poll studio_status every 60-90s and
              call download_artifact with wait=False once completed instead of a long
              wait_timeout.
        output_path: Where to save the file (or output directory for image page sets),
            relative to the download directory (e.g. "podcast.m4a", "show.mp4",
            "comic_pages", or "comic_page_2.jpg"). Downloads are confined to that
            directory; a path outside it is refused. It defaults to
            ~/Downloads/gemini-notebook and the operator can move it with
            NOTEBOOKLM_DOWNLOAD_DIR. The saved absolute path (and files/pages metadata
            including caption and per-page script text for image downloads) comes back
            in the result.
        artifact_id: Optional specific artifact ID (uses latest if not provided)
        output_format: For quiz/flashcards only: json|markdown|html (default: json)
        audio_format: For audio only: "audio" (default, AAC in .m4a) or "video"
            (visualizer .mp4 video stream, matching Gemini Notebook's "Download video"
            action on Audio Overviews / Immersive Audio when available)
        slide_deck_format: For slide_deck only: pdf (default), pptx, png, or jpg
        comic_format: For comic only: pdf (default), png, or jpg
        pages: Optional 1-based page/slide numbers (e.g. [2, 4] or "2,4-5") to
            download when comic_format or slide_deck_format is "png" or "jpg".
            Omit to download all pages/slides.
        uniform_pages: For comic PDF only: when True, scales any smaller (e.g.
            half-resolution revised) pages up to the largest page box locally so
            every page renders at a uniform size in PDF viewers.
        wait: Poll while the artifact download is still propagating. Avoid long waits
            on bridged/remote MCP clients with short per-call tool timeouts; prefer
            polling studio_status and calling download_artifact with wait=False once ready.
        wait_timeout: Service polling budget when ``wait`` is enabled; internal
            CDN retries and the file transfer can extend total wall time
        poll_interval: Seconds between readiness checks

    Returns:
        dict with status and saved file path (plus files, page_count, and per-page
        metadata including caption and full intended script text — note that text/caption
        are generation metadata, not OCR of rendered pixels; comic PDF downloads also
        report mixed_page_sizes and uniform_pages_applied when applicable)

    Example:
        download_artifact(notebook_id="abc123", artifact_type="audio", output_path="podcast.m4a")
        download_artifact(notebook_id="abc123", artifact_type="audio", output_path="show_visualizer.mp4", audio_format="video")
        download_artifact(notebook_id="abc123", artifact_type="comic", output_path="comic.pdf", uniform_pages=True)
        download_artifact(notebook_id="abc123", artifact_type="comic", output_path="comic_pages", comic_format="jpg")
        download_artifact(notebook_id="abc123", artifact_type="comic", output_path="page2.png", comic_format="png", pages=[2])
        download_artifact(notebook_id="abc123", artifact_type="slide_deck", output_path="slides_jpg", slide_deck_format="jpg", pages="1,4-5")
    """
    try:
        client = get_client()
        download_result = asyncio.run(
            downloads_service.download_async(
                client,
                notebook_id,
                artifact_type,
                output_path,
                artifact_id=artifact_id,
                output_format=output_format,
                slide_deck_format=slide_deck_format,
                comic_format=comic_format,
                audio_format=audio_format,
                pages=pages,
                uniform_pages=uniform_pages,
                wait=wait,
                wait_timeout=wait_timeout,
                poll_interval=poll_interval,
                enforce_root=True,
            )
        )
        return {"status": "success", **download_result}
    except ValidationError as e:
        message = str(e)
        if message.startswith("Unknown artifact type "):
            message = message.replace("Unknown artifact type", "Unknown artifact_type", 1)
        return error_result(message)
    except ServiceError as e:
        return error_result(e.user_message, hint=e.hint)
    except Exception as e:
        return error_result(str(e))


@logged_tool()
def download_all_artifacts(
    notebook_id: str | None = None,
    output_dir: str = ".",
    artifact_types: list[str] | str | None = None,
    output_format: str = "json",
    slide_deck_format: str = "pdf",
    comic_format: str = "pdf",
    all_notebooks: bool = False,
    skip_existing: bool = False,
) -> ResultDict:
    """Download all completed studio artifacts of one notebook — or every notebook.

    Creates a subdirectory of output_dir named after each notebook title and
    saves every completed artifact there, named after its title with the
    type's default extension (report → .md, mind_map → .json, video → .mp4,
    slide_deck → .pdf/.pptx or PNG folder, comic → .pdf or PNG folder,
    site → .html, ...).
    Artifacts that are still generating or failed are skipped and listed in
    the result. A failure on one artifact (or one notebook in a sweep) does
    not stop the others.

    Args:
        notebook_id: Notebook UUID (omit when all_notebooks=True)
        output_dir: Base directory for the per-notebook folders, relative to
            the download directory (default: the download directory itself).
            Paths outside it are refused; see download_artifact.
        artifact_types: Restrict to these types, e.g. ["video", "slide_deck",
            "mind_map", "report"]. Default: all types.
        output_format: For quiz/flashcards only: json|markdown|html
        slide_deck_format: For slide decks only: pdf (default), pptx, png, or jpg
        comic_format: For comics only: pdf (default), png, or jpg
        all_notebooks: Sweep every notebook in the account instead of one
        skip_existing: Skip artifacts whose target file already exists —
            makes repeated runs incremental

    Returns:
        dict with status, output_dir, and per-artifact items (single notebook)
        or per-notebook outcomes (sweep), plus downloaded/failed counts

    Example:
        download_all_artifacts(notebook_id="abc123", output_dir="exports")
        download_all_artifacts(all_notebooks=True, output_dir="exports", skip_existing=True)
    """
    if all_notebooks == (notebook_id is not None):
        return error_result("Provide either notebook_id or all_notebooks=True (not both).")
    try:
        client = get_client()
        if all_notebooks:
            result = asyncio.run(
                downloads_service.download_all_notebooks(
                    client,
                    output_dir,
                    artifact_types=coerce_list(artifact_types),
                    output_format=output_format,
                    slide_deck_format=slide_deck_format,
                    comic_format=comic_format,
                    skip_existing=skip_existing,
                    enforce_root=True,
                )
            )
        else:
            result = asyncio.run(
                downloads_service.download_all(
                    client,
                    notebook_id,
                    output_dir,
                    artifact_types=coerce_list(artifact_types),
                    output_format=output_format,
                    slide_deck_format=slide_deck_format,
                    comic_format=comic_format,
                    skip_existing=skip_existing,
                    enforce_root=True,
                )
            )
        problems = result["failed"] + result.get("errored_notebooks", 0)
        if problems == 0:
            status = "success"
        elif result["downloaded"] > 0:
            status = "partial"
        else:
            status = "error"
        return {"status": status, **result}
    except ValidationError as e:
        return error_result(str(e))
    except ServiceError as e:
        return error_result(e.user_message, hint=e.hint)
    except Exception as e:
        return error_result(str(e))
