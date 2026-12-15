"""Studio service — artifact creation, status, rename, delete.

Centralizes:
- Artifact type validation
- Constants code resolution (audio/video/slide/infographic/flashcard formats)
- Source ID resolution (fetch all when none provided)
- Mind map two-step pattern (generate → save)
- Result validation (artifact_id exists)
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from notebooklm_tools.core import constants
from notebooklm_tools.core.errors import ResourceExhaustedError, RPCDriftError, RPCError

from ._compat import TypedDict
from .errors import ServiceError, ValidationError

if TYPE_CHECKING:
    from notebooklm_tools.core.client import NotebookLMClient

logger = logging.getLogger(__name__)

# ---------- Constants ----------

VALID_ARTIFACT_TYPES = frozenset(
    [
        "audio",
        "video",
        "infographic",
        "slide_deck",
        "report",
        "interactive_report",
        "flashcards",
        "quiz",
        "data_table",
        "mind_map",
        "comic",
        "site",
    ]
)

# Comic prompts are capped by the UI at 5000 characters.
_COMIC_PROMPT_MAX_CHARS = 5000
# Shown when a comic create/status path fails: Comic is rolled out per account.
_COMIC_ROLLOUT_HINT = (
    "Comic is rolled out per Google account; it may not be available on this account yet."
)
_SITE_ROLLOUT_HINT = (
    "Interactive sites require an adult (18+) Google account with web site generation enabled."
)
_IMMERSIVE_AUDIO_ROLLOUT_HINT = (
    "Immersive Audio (Beta) is rolled out per Google account; it may not be available "
    "on this account yet. Check notebook.google.com to verify availability."
)

# Type-2 report formats the API accepts for classic (text) reports. Interactive
# reports are selected with report_format="Interactive" (or artifact_type=
# "interactive_report") and additionally take a template argument.
_CLASSIC_REPORT_FORMATS = frozenset(
    {
        constants.REPORT_FORMAT_BRIEFING_DOC,
        constants.REPORT_FORMAT_STUDY_GUIDE,
        constants.REPORT_FORMAT_BLOG_POST,
        constants.REPORT_FORMAT_CUSTOM,
    }
)
_INTERACTIVE_REPORT_FORMAT = constants.REPORT_FORMAT_INTERACTIVE.lower()

# batchexecute error code for INVALID_ARGUMENT. Studio type 9 (Data table) was
# removed from the Studio panel and create_studio now rejects it with this code.
_RPC_INVALID_ARGUMENT = 3
_DATA_TABLE_CHAT_ROUTE_HINT = (
    "Try asking for an Excel file in the notebook chat yourself, e.g. "
    "'Create an Excel file with a table of ... One row per ...'. "
    "The result appears as a data_table_xlsx artifact in 'nlm studio status', "
    "which 'nlm download data-table' and 'nlm export to-sheets' can handle."
)
# Chat fallback for data tables. A live request took ~105 s, close to the
# default 120 s query timeout, so allow more time.
_DATA_TABLE_CHAT_TIMEOUT = 300.0
_DATA_TABLE_CHAT_POLL_ATTEMPTS = 10
_DATA_TABLE_CHAT_POLL_INTERVAL = 3.0

_CINEMATIC_FOCUS_HINT = (
    "Use --focus to pass creative direction (visual style, narrative, audience)."
)

# Video formats with no visual style picker — full creative direction goes through --focus
_STYLELESS_VIDEO_FORMATS = frozenset({"cinematic", "short"})


# ---------- TypedDicts ----------


class CreateResult(TypedDict):
    """Result of creating a studio artifact."""

    artifact_type: str
    artifact_id: str
    status: str
    message: str


class MindMapResult(TypedDict):
    """Result of creating a mind map."""

    artifact_type: str
    artifact_id: str
    title: str
    root_name: str
    children_count: int
    mind_map_json: str
    message: str


class ArtifactPageInfo(TypedDict):
    """Per-page metadata for comics and slide decks."""

    page: int
    width: int | None
    height: int | None
    caption: str | None
    text: str | None


class ArtifactInfo(TypedDict, total=False):
    """Studio artifact info."""

    artifact_id: str
    type: str
    title: str
    status: str
    error_reason: str | None
    created_at: str | None
    elapsed_seconds: int | None
    download_filename: str | None
    mime_type: str | None
    url: str | None
    custom_instructions: str | None
    visual_style_prompt: str | None
    source_ids: list[str]
    audio_url: str | None
    audio_video_url: str | None
    artifact_url: str | None
    video_url: str | None
    infographic_url: str | None
    slide_deck_url: str | None
    slide_deck_page_count: int | None
    comic_url: str | None
    comic_page_count: int | None
    pages: list[ArtifactPageInfo] | None
    report_content: str | None
    report_prompt: str | None
    report_language: str | None
    element_count: int | None
    flashcard_count: int | None
    duration_seconds: int | None
    audio_format: str | None
    target_duration_minutes: int | None
    archetype_id: str | None
    show_description: str | None
    speaker_descriptions: list[dict[str, str]] | None
    sound_direction: str | None


class ImmersiveShow(TypedDict, total=False):
    """An AI-suggested or preview-expanded Immersive Audio show specification."""

    title: str
    premise: str
    archetype_id: str | None
    speaker_summary: str | None
    sound_summary: str | None
    preview_spec: list[Any] | None
    show_description: str | None
    speaker_descriptions: list[dict[str, str]] | None
    sound_direction: str | None


class ImmersiveShowsResult(TypedDict):
    """Result of listing AI-suggested Immersive Audio shows for a notebook."""

    notebook_id: str
    language: str
    durations: list[int]
    shows: list[ImmersiveShow]
    count: int


class ImmersivePreviewResult(TypedDict, total=False):
    """Result of generating a short Immersive Audio preview clip."""

    notebook_id: str
    output_path: str | None
    mime_type: str
    size_bytes: int
    duration_seconds: float | None
    show_spec: ImmersiveShow


class StatusResult(TypedDict):
    """Result of polling studio status."""

    artifacts: list[ArtifactInfo]
    total: int
    completed: int
    in_progress: int
    queued: int
    returned: int
    offset: int
    limit: int | None
    has_more: bool


class RenameResult(TypedDict):
    """Result of renaming an artifact."""

    artifact_id: str
    new_title: str


class ReviseResult(TypedDict):
    """Result of revising a slide deck."""

    artifact_type: str  # "slide_deck" or "comic"
    artifact_id: str  # new artifact UUID
    original_artifact_id: str  # original artifact UUID
    status: str  # "in_progress"
    message: str


class SlideInstruction(TypedDict):
    """Instruction for revising a single slide or comic page (1-based)."""

    slide: int
    instruction: str


class NewPage(TypedDict):
    """A comic page to add. ``after`` is a current page number; 0 = at the start."""

    after: int
    instruction: str


# ---------- Validation ----------


def validate_artifact_type(artifact_type: str) -> None:
    """Validate that artifact_type is one of the supported types.

    Raises:
        ValidationError: If artifact_type is invalid
    """
    if artifact_type not in VALID_ARTIFACT_TYPES:
        raise ValidationError(
            f"Unknown artifact type '{artifact_type}'. "
            f"Valid types: {', '.join(sorted(VALID_ARTIFACT_TYPES))}",
        )


def _validate_report_options(report_format: str, report_template: str) -> None:
    """Validate the report format/template combination.

    Classic (type 2) formats take no template; "Interactive" (type 11) is the
    only format that accepts one (currently ``learning_overview``).
    """
    if report_format.strip().lower() == _INTERACTIVE_REPORT_FORMAT:
        try:
            constants.INTERACTIVE_REPORT_TEMPLATES.get_code(report_template)
        except ValueError as e:
            raise ValidationError(f"Invalid report_template: {e}") from e
        return

    if report_format not in _CLASSIC_REPORT_FORMATS:
        valid = ", ".join(sorted(_CLASSIC_REPORT_FORMATS) + [constants.REPORT_FORMAT_INTERACTIVE])
        raise ValidationError(
            f"Invalid report_format: '{report_format}'. Must be one of: {valid}",
        )


def resolve_code(mapper: constants.CodeMapper, name: str, label: str) -> int:
    """Resolve a human-readable name to an integer code via constants.CodeMapper.

    Args:
        mapper: The CodeMapper instance (e.g. constants.AUDIO_FORMATS)
        name: The name to resolve (e.g. "deep_dive")
        label: Human-readable label for error messages (e.g. "audio format")

    Returns:
        The integer code

    Raises:
        ValidationError: If name is unknown
    """
    try:
        return mapper.get_code(name)
    except ValueError:
        raise ValidationError(
            f"Unknown {label} '{name}'. Valid options: {', '.join(mapper.names)}",
        ) from None


def _resolve_source_ids(
    client: NotebookLMClient,
    notebook_id: str,
    source_ids: list[str] | None,
) -> list[str]:
    """Resolve source IDs: use provided list or fetch all from notebook.

    Raises:
        ServiceError: If no sources found in notebook
    """
    if source_ids:
        return source_ids

    try:
        sources = client.get_notebook_sources_with_types(notebook_id)
        ids = [s["id"] for s in sources if s.get("id")]
    except Exception as e:
        raise ServiceError(
            f"Failed to fetch sources: {e}",
            user_message="Could not retrieve notebook sources.",
        ) from e

    if not ids:
        raise ValidationError(
            "No sources found in notebook. Add sources before creating artifacts.",
        )
    return ids


def _validate_result(result: Mapping[str, object] | None, artifact_type: str) -> str:
    """Validate creation result has an artifact_id.

    Returns:
        The artifact_id

    Raises:
        ServiceError: If result is missing or has no artifact_id
    """
    artifact_id = result.get("artifact_id") if result else None
    if not isinstance(artifact_id, str) or not artifact_id:
        raise ServiceError(
            f"NotebookLM rejected {artifact_type.replace('_', ' ')} creation — no artifact returned.",
            user_message=(
                f"NotebookLM rejected {artifact_type.replace('_', ' ')} creation. "
                f"Try again later or create from NotebookLM UI for diagnosis."
            ),
            hint=(
                _COMIC_ROLLOUT_HINT
                if artifact_type == "comic"
                else _SITE_ROLLOUT_HINT
                if artifact_type == "site"
                else None
            ),
        )
    return artifact_id


def _coerce_immersive_show(raw: Mapping[str, Any] | str | None) -> dict[str, Any] | None:
    """Parse and validate an optional ``immersive_show`` dict or JSON string."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as e:
            raise ValidationError(f"Invalid immersive_show JSON: {e}") from None
        if not isinstance(parsed, Mapping):
            raise ValidationError("immersive_show must be a JSON object/dictionary.")
        return dict(parsed)
    if not isinstance(raw, Mapping):
        raise ValidationError("immersive_show must be a dictionary or JSON object string.")
    return dict(raw)


def _validate_and_normalize_audio_options(
    *,
    audio_format: str,
    audio_length: str,
    audio_minutes: int | None,
    immersive_show: Mapping[str, Any] | str | None,
    focus_prompt: str,
) -> dict[str, Any]:
    """Validate audio options before any API call and return normalized payload args."""
    format_code = resolve_code(constants.AUDIO_FORMATS, audio_format, "audio format")
    show = _coerce_immersive_show(immersive_show)

    if format_code != constants.AUDIO_FORMAT_IMMERSIVE:
        if audio_minutes is not None:
            raise ValidationError("audio_minutes is only supported when audio_format='immersive'.")
        if show is not None:
            raise ValidationError("immersive_show is only supported when audio_format='immersive'.")
        length_code = resolve_code(constants.AUDIO_LENGTHS, audio_length, "audio length")
        return {
            "format_code": format_code,
            "length_code": length_code,
            "focus_prompt": focus_prompt,
            "target_duration_minutes": None,
            "archetype_id": None,
            "show_description": None,
            "speaker_descriptions": None,
            "sound_direction": None,
        }

    # Immersive Audio (format 6)
    if audio_length and audio_length.lower() != "default":
        valid_mins = ", ".join(str(d) for d in constants.IMMERSIVE_AUDIO_DURATIONS)
        raise ValidationError(
            f"audio_length='{audio_length}' is not supported for Immersive Audio. "
            f"Use audio_minutes ({valid_mins}) instead."
        )

    if audio_minutes is None:
        minutes = constants.DEFAULT_IMMERSIVE_AUDIO_MINUTES
    else:
        if isinstance(audio_minutes, bool) or not isinstance(audio_minutes, int):
            raise ValidationError(f"Invalid audio_minutes '{audio_minutes}'. Must be an integer.")
        if audio_minutes not in constants.IMMERSIVE_AUDIO_DURATIONS:
            valid_mins = ", ".join(str(d) for d in constants.IMMERSIVE_AUDIO_DURATIONS)
            raise ValidationError(
                f"Unknown audio_minutes '{audio_minutes}'. "
                f"Valid durations for Immersive Audio: {valid_mins} minutes."
            )
        minutes = audio_minutes

    archetype_id: str | None = None
    show_description: str | None = None
    speaker_descriptions: list[Any] | None = None
    sound_direction: str | None = None
    premise = ""

    if show is not None:
        raw_arch = show.get("archetype_id")
        if raw_arch is not None and not isinstance(raw_arch, str):
            raise ValidationError("immersive_show.archetype_id must be a string.")
        archetype_id = raw_arch.strip() if isinstance(raw_arch, str) and raw_arch.strip() else None

        raw_premise = show.get("premise")
        if raw_premise is not None and not isinstance(raw_premise, str):
            raise ValidationError("immersive_show.premise must be a string.")
        premise = raw_premise.strip() if isinstance(raw_premise, str) else ""

        raw_desc = show.get("show_description")
        if raw_desc is not None and not isinstance(raw_desc, str):
            raise ValidationError("immersive_show.show_description must be a string.")
        show_description = (
            raw_desc.strip() if isinstance(raw_desc, str) and raw_desc.strip() else None
        )

        raw_speakers = show.get("speaker_descriptions")
        if raw_speakers is not None and not isinstance(raw_speakers, list):
            raise ValidationError("immersive_show.speaker_descriptions must be a list.")
        speaker_descriptions = raw_speakers

        raw_sound = show.get("sound_direction")
        if raw_sound is not None and not isinstance(raw_sound, str):
            raise ValidationError("immersive_show.sound_direction must be a string.")
        sound_direction = (
            raw_sound.strip() if isinstance(raw_sound, str) and raw_sound.strip() else None
        )

    clean_focus = focus_prompt.strip()
    if premise and clean_focus:
        effective_focus = (
            clean_focus if clean_focus.startswith(premise) else f"{premise}\n\n{clean_focus}"
        )
    else:
        effective_focus = clean_focus or premise

    if len(effective_focus) > constants.IMMERSIVE_AUDIO_MAX_PROMPT_LENGTH:
        raise ValidationError(
            f"Immersive audio prompt must be at most {constants.IMMERSIVE_AUDIO_MAX_PROMPT_LENGTH} "
            f"characters (got {len(effective_focus)})."
        )

    return {
        "format_code": format_code,
        "length_code": None,
        "focus_prompt": effective_focus,
        "target_duration_minutes": minutes,
        "archetype_id": archetype_id,
        "show_description": show_description,
        "speaker_descriptions": speaker_descriptions,
        "sound_direction": sound_direction,
    }


def _validate_comic_options(
    *,
    comic_style: str,
    comic_length: str,
    orientation: str,
    focus_prompt: str,
) -> None:
    """Validate comic options before any API call.

    Raises:
        ValidationError: If the prompt is too long or a style, length, or
            orientation is not supported
    """
    if len(focus_prompt) > _COMIC_PROMPT_MAX_CHARS:
        raise ValidationError(
            f"Comic prompt must be at most {_COMIC_PROMPT_MAX_CHARS} characters "
            f"(got {len(focus_prompt)}).",
        )
    resolve_code(constants.COMIC_STYLES, comic_style, "comic style")
    resolve_code(constants.COMIC_LENGTHS, comic_length, "comic length")
    if orientation not in constants.COMIC_ORIENTATIONS:
        valid = ", ".join(constants.COMIC_ORIENTATIONS)
        raise ValidationError(
            f"Unknown comic orientation '{orientation}'. Valid options: {valid}",
        )


def _normalize_video_style(
    *,
    video_format: str,
    visual_style: str,
    video_style_prompt: str,
) -> tuple[str, str]:
    """Validate and normalize video style options before code resolution."""
    prompt = video_style_prompt.strip()
    style = visual_style

    if video_format in _STYLELESS_VIDEO_FORMATS:
        if style != "auto_select":
            raise ValidationError(
                f"video format '{video_format}' does not support --style. {_CINEMATIC_FOCUS_HINT}"
            )
        if prompt:
            raise ValidationError(
                f"video format '{video_format}' does not support --style-prompt. {_CINEMATIC_FOCUS_HINT}"
            )
        return style, ""

    if prompt:
        if style == "auto_select":
            style = "custom"
        elif style != "custom":
            raise ValidationError(
                "--style-prompt can only be used with --style custom "
                "(or omit --style to auto-select custom)",
            )
    elif style == "custom":
        raise ValidationError("--style custom requires --style-prompt")

    return style, prompt


# ---------- Creation ----------


def create_artifact(
    client: NotebookLMClient,
    notebook_id: str,
    artifact_type: str,
    *,
    source_ids: list[str] | None = None,
    # Audio
    audio_format: str = "deep_dive",
    audio_length: str = "default",
    audio_minutes: int | None = None,
    immersive_show: Mapping[str, Any] | str | None = None,
    # Video
    video_format: str = "explainer",
    visual_style: str = "auto_select",
    video_style_prompt: str = "",
    # Infographic
    orientation: str = "landscape",
    detail_level: str = "standard",
    infographic_style: str = "auto_select",
    # Slide deck
    slide_format: str = "detailed_deck",
    slide_length: str = "default",
    # Report
    report_format: str = "Briefing Doc",
    report_template: str = constants.DEFAULT_INTERACTIVE_REPORT_TEMPLATE,
    custom_prompt: str = "",
    # Quiz
    question_count: int = 2,
    # Shared
    difficulty: str = "medium",
    language: str = "en",
    focus_prompt: str = "",
    # Mind map
    title: str = "Mind Map",
    # Data table
    description: str = "",
    # Comic
    comic_style: str = "default",
    comic_length: str = "medium",
) -> CreateResult | MindMapResult:
    """Create a studio artifact. Unified function for all supported artifact types.

    Handles type validation, code resolution, source ID resolution,
    and result validation. Mind maps use the two-step generate→save pattern.
    Comic options (``comic_style``, ``comic_length``, ``orientation``) are
    validated before any API call; ``orientation`` is shared with infographics.

    Returns:
        CreateResult for standard artifacts, MindMapResult for mind maps

    Raises:
        ValidationError: Invalid artifact type, format, or missing required fields
        ServiceError: API call failures
    """
    validate_artifact_type(artifact_type)

    # "interactive_report" is sugar for a report with the Interactive format.
    if artifact_type == "interactive_report":
        artifact_type = "report"
        report_format = constants.REPORT_FORMAT_INTERACTIVE

    if artifact_type == "report":
        _validate_report_options(report_format, report_template)

    audio_options: dict[str, Any] | None = None
    if artifact_type == "audio":
        audio_options = _validate_and_normalize_audio_options(
            audio_format=audio_format,
            audio_length=audio_length,
            audio_minutes=audio_minutes,
            immersive_show=immersive_show,
            focus_prompt=focus_prompt,
        )

    if artifact_type == "comic":
        _validate_comic_options(
            comic_style=comic_style,
            comic_length=comic_length,
            orientation=orientation,
            focus_prompt=focus_prompt,
        )

    if artifact_type == "site":
        effective_prompt = focus_prompt.strip() or custom_prompt.strip()
        if not effective_prompt:
            raise ValidationError(
                "focus_prompt is required for site — describe the interactive site, audience, "
                "interactive widgets, and visual direction."
            )
        focus_prompt = effective_prompt

    if artifact_type == "video":
        # Cinematic/Short formats: --style-prompt maps to custom_instructions (same as
        # --focus), not visual_style_prompt. Remap before validation so the user can use either flag.
        if video_format in _STYLELESS_VIDEO_FORMATS and video_style_prompt.strip():
            if focus_prompt:
                focus_prompt = f"{focus_prompt}\n\n{video_style_prompt}"
            else:
                focus_prompt = video_style_prompt
            video_style_prompt = ""

        language_code = language.strip()
        if (
            video_format == "short"
            and language_code
            and language_code.split("-", 1)[0].lower() != "en"
        ):
            language_requirement = (
                f"Language requirement: Generate the entire Short in {language_code}, including "
                "narration, subtitles, and all on-screen text."
            )
            focus_prompt = (
                f"{language_requirement}\n\n{focus_prompt}"
                if focus_prompt
                else language_requirement
            )

        _normalize_video_style(
            video_format=video_format,
            visual_style=visual_style,
            video_style_prompt=video_style_prompt,
        )

    resolved_ids = _resolve_source_ids(client, notebook_id, source_ids)

    try:
        if artifact_type == "mind_map":
            return _create_mind_map(client, notebook_id, resolved_ids, title)

        result = _dispatch_create(
            client,
            notebook_id,
            artifact_type,
            resolved_ids,
            audio_format=audio_format,
            audio_length=audio_length,
            audio_options=audio_options,
            video_format=video_format,
            visual_style=visual_style,
            video_style_prompt=video_style_prompt,
            orientation=orientation,
            detail_level=detail_level,
            infographic_style=infographic_style,
            slide_format=slide_format,
            slide_length=slide_length,
            report_format=report_format,
            report_template=report_template,
            custom_prompt=custom_prompt,
            question_count=question_count,
            difficulty=difficulty,
            language=language,
            focus_prompt=focus_prompt,
            description=description,
            comic_style=comic_style,
            comic_length=comic_length,
        )

        artifact_id = _validate_result(result, artifact_type)
        assert result is not None
        return CreateResult(
            artifact_type=artifact_type,
            artifact_id=artifact_id,
            status=result.get("status", "in_progress"),
            message=result.get("message")
            or f"{artifact_type.replace('_', ' ').title()} generation started.",
        )

    except (ValidationError, ServiceError):
        raise
    except ResourceExhaustedError as e:
        raise ServiceError(
            f"Failed to create {artifact_type}: {e}",
            user_message=(
                f"Rate limited — {e}. "
                f"Wait a few minutes before retrying {artifact_type.replace('_', ' ')} creation."
            ),
            hint="NotebookLM limits how frequently artifacts can be created. "
            "Wait 1-2 minutes and try again.",
        ) from e
    except RPCError as e:
        short_detail = e.detail_type.rsplit(".", 1)[-1] if e.detail_type else ""
        detailed_data_table_error = (
            artifact_type == "data_table" and e.error_code == _RPC_INVALID_ARGUMENT
        )
        formatted_error = (
            f"Google API error code {e.error_code} ({short_detail})"
            if short_detail and not detailed_data_table_error
            else str(e)
        )
        hint = None
        if artifact_type == "comic":
            hint = _COMIC_ROLLOUT_HINT
        elif artifact_type == "site":
            hint = _SITE_ROLLOUT_HINT
        elif artifact_type == "audio" and audio_format.lower() == "immersive":
            hint = _IMMERSIVE_AUDIO_ROLLOUT_HINT
        raise ServiceError(
            f"Failed to create {artifact_type}: {formatted_error}",
            user_message=f"Could not create {artifact_type.replace('_', ' ')} — {formatted_error}.",
            hint=hint,
        ) from e
    except RPCDriftError as e:
        # Let the actionable NOTEBOOKLM_RPC_OVERRIDES guidance reach the user verbatim.
        raise ServiceError(message=str(e), user_message=str(e)) from e
    except Exception as e:
        logger.error("Studio create failed: %s: %s", type(e).__name__, e, exc_info=True)
        raise ServiceError(
            f"Failed to create {artifact_type}: {e}",
            user_message=f"Could not create {artifact_type.replace('_', ' ')}.",
        ) from e


def _dispatch_create(
    client: NotebookLMClient,
    notebook_id: str,
    artifact_type: str,
    source_ids: list[str],
    **kwargs: Any,
) -> dict[str, Any] | None:
    """Dispatch to the appropriate client method based on artifact_type."""

    if artifact_type == "audio":
        audio_opts = kwargs.get("audio_options") or _validate_and_normalize_audio_options(
            audio_format=kwargs["audio_format"],
            audio_length=kwargs["audio_length"],
            audio_minutes=kwargs.get("audio_minutes"),
            immersive_show=kwargs.get("immersive_show"),
            focus_prompt=kwargs["focus_prompt"],
        )
        if audio_opts["format_code"] == constants.AUDIO_FORMAT_IMMERSIVE:
            return client.create_audio_overview(
                notebook_id,
                source_ids=source_ids,
                format_code=audio_opts["format_code"],
                length_code=None,
                language=kwargs["language"],
                focus_prompt=audio_opts["focus_prompt"],
                target_duration_minutes=audio_opts["target_duration_minutes"],
                archetype_id=audio_opts["archetype_id"],
                show_description=audio_opts["show_description"],
                speaker_descriptions=audio_opts["speaker_descriptions"],
                sound_direction=audio_opts["sound_direction"],
            )
        return client.create_audio_overview(
            notebook_id,
            source_ids=source_ids,
            format_code=audio_opts["format_code"],
            length_code=audio_opts["length_code"],
            language=kwargs["language"],
            focus_prompt=audio_opts["focus_prompt"],
        )

    elif artifact_type == "video":
        visual_style, style_prompt = _normalize_video_style(
            video_format=kwargs["video_format"],
            visual_style=kwargs["visual_style"],
            video_style_prompt=kwargs.get("video_style_prompt", ""),
        )
        format_code = resolve_code(constants.VIDEO_FORMATS, kwargs["video_format"], "video format")
        style_code = (
            resolve_code(constants.VIDEO_STYLES, visual_style, "visual style")
            if visual_style != "custom"
            else None
        )
        return client.create_video_overview(
            notebook_id,
            source_ids=source_ids,
            format_code=format_code,
            visual_style_code=style_code,
            visual_style_prompt=style_prompt,
            language=kwargs["language"],
            focus_prompt=kwargs["focus_prompt"],
        )

    elif artifact_type == "infographic":
        orientation_code = resolve_code(
            constants.INFOGRAPHIC_ORIENTATIONS, kwargs["orientation"], "orientation"
        )
        detail_code = resolve_code(
            constants.INFOGRAPHIC_DETAILS, kwargs["detail_level"], "detail level"
        )
        style_code = resolve_code(
            constants.INFOGRAPHIC_STYLES,
            kwargs.get("infographic_style", "auto_select"),
            "visual style",
        )
        return client.create_infographic(
            notebook_id,
            source_ids=source_ids,
            orientation_code=orientation_code,
            detail_level_code=detail_code,
            visual_style_code=style_code,
            language=kwargs["language"],
            focus_prompt=kwargs["focus_prompt"],
        )

    elif artifact_type == "slide_deck":
        format_code = resolve_code(
            constants.SLIDE_DECK_FORMATS, kwargs["slide_format"], "slide format"
        )
        length_code = resolve_code(
            constants.SLIDE_DECK_LENGTHS, kwargs["slide_length"], "slide length"
        )
        return client.create_slide_deck(
            notebook_id,
            source_ids=source_ids,
            format_code=format_code,
            length_code=length_code,
            language=kwargs["language"],
            focus_prompt=kwargs["focus_prompt"],
        )

    elif artifact_type == "comic":
        return client.create_comic(
            notebook_id,
            source_ids=source_ids,
            comic_style_code=resolve_code(
                constants.COMIC_STYLES, kwargs["comic_style"], "comic style"
            ),
            comic_length_code=resolve_code(
                constants.COMIC_LENGTHS, kwargs["comic_length"], "comic length"
            ),
            portrait=constants.COMIC_ORIENTATIONS[kwargs["orientation"]],
            language=kwargs["language"],
            focus_prompt=kwargs["focus_prompt"],
        )

    elif artifact_type == "site":
        return client.create_site(
            notebook_id,
            source_ids=source_ids,
            language=kwargs["language"],
            focus_prompt=kwargs["focus_prompt"],
        )

    elif artifact_type == "report":
        if kwargs["report_format"].strip().lower() == _INTERACTIVE_REPORT_FORMAT:
            return client.create_interactive_report(
                notebook_id,
                source_ids=source_ids,
                template=kwargs.get("report_template")
                or constants.DEFAULT_INTERACTIVE_REPORT_TEMPLATE,
                custom_prompt=kwargs["custom_prompt"],
                language=kwargs["language"],
            )
        return client.create_report(
            notebook_id,
            source_ids=source_ids,
            report_format=kwargs["report_format"],
            custom_prompt=kwargs["custom_prompt"],
            language=kwargs["language"],
        )

    elif artifact_type == "flashcards":
        difficulty_code = resolve_code(
            constants.FLASHCARD_DIFFICULTIES, kwargs["difficulty"], "difficulty"
        )
        return client.create_flashcards(
            notebook_id,
            source_ids=source_ids,
            difficulty_code=difficulty_code,
            focus_prompt=kwargs["focus_prompt"],
        )

    elif artifact_type == "quiz":
        difficulty_code = resolve_code(
            constants.FLASHCARD_DIFFICULTIES, kwargs["difficulty"], "difficulty"
        )
        return client.create_quiz(
            notebook_id,
            source_ids=source_ids,
            question_count=kwargs["question_count"],
            difficulty=difficulty_code,
            focus_prompt=kwargs["focus_prompt"],
        )

    elif artifact_type == "data_table":
        if not kwargs["description"].strip():
            raise ValidationError("description is required for data_table")
        try:
            return client.create_data_table(
                notebook_id,
                source_ids=source_ids,
                description=kwargs["description"],
                language=kwargs["language"],
            )
        except RPCError as e:
            if e.error_code != _RPC_INVALID_ARGUMENT or e.detail_type:
                raise
            logger.info(
                "Studio rejected data table creation (INVALID_ARGUMENT); "
                "falling back to the notebook chat Excel route"
            )
            return _create_data_table_via_chat(
                client,
                notebook_id,
                source_ids,
                description=kwargs["description"],
                language=kwargs["language"],
            )

    # validate_artifact_type() above raises ValidationError for unknown types,
    # so execution never reaches this point. Make the exhaustiveness explicit.
    raise ValidationError(f"Unhandled artifact type: {artifact_type}")


def _data_table_chat_prompt(description: str, language: str, filename: str) -> str:
    """Build the notebook chat request that makes Gemini Notebook write an Excel table."""
    prompt = (
        f'Create and attach an Excel file named exactly "{filename}" using the selected sources. '
        f"Table description: {description.strip()}"
    )
    if language:
        prompt += f"\nWrite the table in the language with BCP-47 code '{language}'."
    return prompt


def _create_data_table_via_chat(
    client: NotebookLMClient,
    notebook_id: str,
    source_ids: list[str],
    *,
    description: str,
    language: str,
) -> dict[str, Any]:
    """Create a data table by asking the notebook chat for an Excel file.

    Studio no longer accepts type 9 (Data table), but a chat request for an
    Excel file can produce a type 10 ``data_table_xlsx`` artifact. Use a unique
    filename so overlapping requests in the same notebook cannot claim each
    other's files.

    Raises:
        ServiceError: If the chat request fails or no new Excel file appears.
    """
    filename = f"nlm-data-table-{uuid4().hex[:12]}.xlsx"

    try:
        answer = client.query(
            notebook_id,
            _data_table_chat_prompt(description, language, filename),
            source_ids=source_ids,
            new_conversation=True,
            timeout=_DATA_TABLE_CHAT_TIMEOUT,
        )
    except (ResourceExhaustedError, RPCDriftError):
        raise
    except Exception as e:
        raise ServiceError(
            f"Data table chat request failed: {type(e).__name__}: {e}",
            user_message=(
                "Could not create data table: Studio rejected the request, and the "
                "notebook chat request for an Excel file failed."
            ),
            hint=_DATA_TABLE_CHAT_ROUTE_HINT,
        ) from e

    for attempt in range(_DATA_TABLE_CHAT_POLL_ATTEMPTS):
        new_tables = [
            a
            for a in client.poll_studio_status(notebook_id)
            if a.get("type") == "data_table_xlsx"
            and filename in (a.get("download_filename"), a.get("title"))
        ]
        if new_tables:
            table = new_tables[0]
            return {
                "artifact_id": table["artifact_id"],
                "notebook_id": notebook_id,
                "type": "data_table_xlsx",
                "status": table.get("status", "in_progress"),
                "title": table.get("title"),
                "message": (
                    f"Data table created as an Excel file ({filename}) through the notebook chat."
                ),
            }
        if attempt < _DATA_TABLE_CHAT_POLL_ATTEMPTS - 1:
            time.sleep(_DATA_TABLE_CHAT_POLL_INTERVAL)

    answer_text = (answer or {}).get("answer", "") if isinstance(answer, dict) else ""
    excerpt = " ".join(answer_text.split())[:200]
    raise ServiceError(
        f"Data table chat request finished but {filename} did not appear in Studio.",
        user_message=(
            f"Could not create data table: the notebook chat answered but the expected "
            f"Excel file ({filename}) did not appear in Studio."
            + (f' Chat answer: "{excerpt}"' if excerpt else "")
        ),
        hint=(
            "The file may still appear: check 'nlm studio status'. Otherwise try a more "
            "specific description, e.g. 'One row per ... with columns ...'."
        ),
    )


def _create_mind_map(
    client: NotebookLMClient,
    notebook_id: str,
    source_ids: list[str],
    title: str,
) -> MindMapResult:
    """Two-step mind map creation: generate → save.

    Raises:
        ServiceError: If generation or save fails
    """
    gen_result = client.generate_mind_map(
        notebook_id=notebook_id,
        source_ids=source_ids,
    )
    if not gen_result or not gen_result.get("mind_map_json"):
        raise ServiceError(
            "Failed to generate mind map — no JSON returned",
            user_message="Mind map generation failed.",
        )

    save_result = client.save_mind_map(
        notebook_id,
        gen_result["mind_map_json"],
        source_ids=source_ids,
        title=title,
    )
    if not save_result:
        raise ServiceError(
            "Failed to save mind map",
            user_message="Mind map could not be saved.",
        )

    # Parse mind map JSON for metadata
    try:
        mind_map_data = json.loads(save_result.get("mind_map_json", "{}"))
        root_name = mind_map_data.get("name", "Unknown")
        children_count = len(mind_map_data.get("children", []))
    except json.JSONDecodeError:
        root_name = "Unknown"
        children_count = 0

    return MindMapResult(
        artifact_type="mind_map",
        artifact_id=save_result["mind_map_id"],
        title=save_result.get("title", title),
        root_name=root_name,
        children_count=children_count,
        mind_map_json=save_result.get("mind_map_json", "{}"),
        message="Mind map created successfully.",
    )


# ---------- Status ----------


def _derive_error_reason(raw_artifact: dict[str, Any]) -> str | None:
    """Best-effort failure reason for a studio artifact.

    The raw NotebookLM gRPC payload does not include an error string, so:
    1. Prefer a real key if a future API version provides one.
    2. Otherwise, synthesize a reason for genuinely failed artifacts so callers
       get a non-null signal instead of silence (the bug: failed artifacts
       returned every field null, leaving agents to poll forever).
    Non-failed artifacts return None.
    """
    for key in ("error_reason", "failure_reason", "failure_code", "error"):
        value = raw_artifact.get(key)
        if isinstance(value, str) and value:
            return value

    if raw_artifact.get("status") == "failed":
        return (
            "generation_failed: NotebookLM rejected or aborted this artifact "
            "(no media produced). Common causes: expired auth, capacity/"
            "rate-limit, or an unsupported prompt. Re-check auth (nlm login) "
            "and retry."
        )
    return None


def _compute_elapsed_seconds(status: str, created_at: str | None) -> int | None:
    """Compute elapsed seconds since creation for queued/in-progress artifacts."""
    if status not in ("queued", "in_progress") or not created_at:
        return None
    try:
        parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return max(0, int((datetime.now(UTC) - parsed).total_seconds()))
    except ValueError:
        return None


def get_studio_status(
    client: NotebookLMClient,
    notebook_id: str,
    *,
    artifact_id: str | None = None,
    include_details: bool = True,
    limit: int | None = None,
    offset: int = 0,
) -> StatusResult:
    """Get status of all studio artifacts including mind maps.

    Returns:
        StatusResult with artifact list and summary counts

    Raises:
        ServiceError: If polling fails
    """
    if limit is not None and not 1 <= limit <= 100:
        raise ValidationError("limit must be between 1 and 100")
    if offset < 0:
        raise ValidationError("offset must be 0 or greater")

    try:
        raw_artifacts = client.poll_studio_status(notebook_id)
    except Exception as e:
        raise ServiceError(
            f"Failed to poll studio status: {e}",
            user_message="Could not retrieve studio status.",
        ) from e

    artifacts: list[ArtifactInfo] = []
    for raw_artifact in raw_artifacts:
        status_str = (
            raw_artifact.get("status") if isinstance(raw_artifact.get("status"), str) else "unknown"
        )
        created_at_val = (
            raw_artifact.get("created_at")
            if isinstance(raw_artifact.get("created_at"), str)
            or raw_artifact.get("created_at") is None
            else str(raw_artifact.get("created_at"))
        )
        artifact: ArtifactInfo = {
            "type": raw_artifact.get("type")
            if isinstance(raw_artifact.get("type"), str)
            else "unknown",
            "title": raw_artifact.get("title")
            if isinstance(raw_artifact.get("title"), str)
            else "",
            "status": status_str,
            "download_filename": raw_artifact.get("download_filename")
            if isinstance(raw_artifact.get("download_filename"), str)
            else None,
            "mime_type": raw_artifact.get("mime_type")
            if isinstance(raw_artifact.get("mime_type"), str)
            else None,
            # Surface a failure signal so callers stop polling and act. The raw
            # gRPC payload carries no error string, so prefer any real key if a
            # future API exposes one, else synthesize a reason for failed
            # artifacts (status 4 with no media URL = backend rejected the job).
            "error_reason": _derive_error_reason(raw_artifact),
            "created_at": created_at_val,
            "custom_instructions": raw_artifact.get("custom_instructions")
            if isinstance(raw_artifact.get("custom_instructions"), str)
            or raw_artifact.get("custom_instructions") is None
            else str(raw_artifact.get("custom_instructions")),
            "visual_style_prompt": raw_artifact.get("visual_style_prompt")
            if isinstance(raw_artifact.get("visual_style_prompt"), str)
            or raw_artifact.get("visual_style_prompt") is None
            else str(raw_artifact.get("visual_style_prompt")),
            "audio_url": raw_artifact.get("audio_url")
            if isinstance(raw_artifact.get("audio_url"), str)
            or raw_artifact.get("audio_url") is None
            else None,
            "audio_video_url": raw_artifact.get("audio_video_url")
            if isinstance(raw_artifact.get("audio_video_url"), str)
            or raw_artifact.get("audio_video_url") is None
            else None,
            "video_url": raw_artifact.get("video_url")
            if isinstance(raw_artifact.get("video_url"), str)
            or raw_artifact.get("video_url") is None
            else None,
            "infographic_url": raw_artifact.get("infographic_url")
            if isinstance(raw_artifact.get("infographic_url"), str)
            or raw_artifact.get("infographic_url") is None
            else None,
            "slide_deck_url": raw_artifact.get("slide_deck_url")
            if isinstance(raw_artifact.get("slide_deck_url"), str)
            or raw_artifact.get("slide_deck_url") is None
            else None,
            "slide_deck_page_count": raw_artifact.get("slide_deck_page_count")
            if isinstance(raw_artifact.get("slide_deck_page_count"), int)
            or raw_artifact.get("slide_deck_page_count") is None
            else None,
            "comic_url": raw_artifact.get("comic_url")
            if isinstance(raw_artifact.get("comic_url"), str)
            or raw_artifact.get("comic_url") is None
            else None,
            "comic_page_count": raw_artifact.get("comic_page_count")
            if isinstance(raw_artifact.get("comic_page_count"), int)
            or raw_artifact.get("comic_page_count") is None
            else None,
            "pages": raw_artifact.get("pages")
            if isinstance(raw_artifact.get("pages"), list) or raw_artifact.get("pages") is None
            else None,
            "report_content": raw_artifact.get("report_content")
            if isinstance(raw_artifact.get("report_content"), str)
            or raw_artifact.get("report_content") is None
            else None,
            "report_prompt": raw_artifact.get("report_prompt")
            if isinstance(raw_artifact.get("report_prompt"), str)
            or raw_artifact.get("report_prompt") is None
            else None,
            "report_language": raw_artifact.get("report_language")
            if isinstance(raw_artifact.get("report_language"), str)
            or raw_artifact.get("report_language") is None
            else None,
            "element_count": len(raw_artifact.get("report_elements"))
            if isinstance(raw_artifact.get("report_elements"), list)
            else None,
            "flashcard_count": raw_artifact.get("flashcard_count")
            if isinstance(raw_artifact.get("flashcard_count"), int)
            or raw_artifact.get("flashcard_count") is None
            else None,
            "duration_seconds": raw_artifact.get("duration_seconds")
            if isinstance(raw_artifact.get("duration_seconds"), int)
            or raw_artifact.get("duration_seconds") is None
            else None,
            "audio_format": raw_artifact.get("audio_format")
            if isinstance(raw_artifact.get("audio_format"), str)
            or raw_artifact.get("audio_format") is None
            else None,
            "target_duration_minutes": raw_artifact.get("target_duration_minutes")
            if isinstance(raw_artifact.get("target_duration_minutes"), int)
            and not isinstance(raw_artifact.get("target_duration_minutes"), bool)
            else None,
            "archetype_id": raw_artifact.get("archetype_id")
            if isinstance(raw_artifact.get("archetype_id"), str)
            or raw_artifact.get("archetype_id") is None
            else None,
            "show_description": raw_artifact.get("show_description")
            if isinstance(raw_artifact.get("show_description"), str)
            or raw_artifact.get("show_description") is None
            else None,
            "speaker_descriptions": raw_artifact.get("speaker_descriptions")
            if isinstance(raw_artifact.get("speaker_descriptions"), list)
            or raw_artifact.get("speaker_descriptions") is None
            else None,
            "sound_direction": raw_artifact.get("sound_direction")
            if isinstance(raw_artifact.get("sound_direction"), str)
            or raw_artifact.get("sound_direction") is None
            else None,
            "source_ids": [
                sid for sid in (raw_artifact.get("source_ids") or []) if isinstance(sid, str)
            ],
        }
        elapsed_seconds = _compute_elapsed_seconds(status_str, created_at_val)
        if elapsed_seconds is not None:
            artifact["elapsed_seconds"] = elapsed_seconds
        raw_artifact_id = raw_artifact.get("artifact_id")
        if isinstance(raw_artifact_id, str):
            artifact["artifact_id"] = raw_artifact_id
            from .notebooks import notebook_url as _notebook_url

            artifact["artifact_url"] = (
                f"{_notebook_url(client, notebook_id)}/artifact/{raw_artifact_id}"
            )
        artifacts.append(artifact)

    # Also fetch mind maps
    try:
        mind_maps = client.list_mind_maps(notebook_id)
        known_artifact_ids = {
            known_id
            for artifact in artifacts
            if isinstance((known_id := artifact.get("artifact_id")), str)
        }
        for mm in mind_maps:
            mind_map_id = mm.get("mind_map_id")
            if not isinstance(mind_map_id, str) or mind_map_id in known_artifact_ids:
                continue
            mind_map_title = mm.get("title")
            mind_map_created_at = mm.get("created_at")
            artifacts.append(
                {
                    "artifact_id": mind_map_id,
                    "type": "mind_map",
                    "title": mind_map_title if isinstance(mind_map_title, str) else "Mind Map",
                    "status": "completed",
                    "created_at": mind_map_created_at
                    if isinstance(mind_map_created_at, str) or mind_map_created_at is None
                    else str(mind_map_created_at),
                }
            )
            known_artifact_ids.add(mind_map_id)
    except Exception:
        pass  # Mind maps are optional

    completed = [a for a in artifacts if a.get("status") == "completed"]
    in_progress = [a for a in artifacts if a.get("status") == "in_progress"]
    queued = [a for a in artifacts if a.get("status") == "queued"]

    selected = artifacts
    if artifact_id:
        selected = [a for a in artifacts if a.get("artifact_id") == artifact_id]
        offset = 0
        limit = 1

    page = selected[offset : offset + limit if limit is not None else None]
    has_more = offset + len(page) < len(selected)

    if not include_details:
        lean_fields = {
            "artifact_id",
            "type",
            "title",
            "status",
            "created_at",
            "elapsed_seconds",
            "error_reason",
        }
        page = [
            {key: value for key, value in artifact.items() if key in lean_fields}
            for artifact in page
        ]

    return StatusResult(
        artifacts=page,
        total=len(artifacts),
        completed=len(completed),
        in_progress=len(in_progress),
        queued=len(queued),
        returned=len(page),
        offset=offset,
        limit=limit,
        has_more=has_more,
    )


# ---------- Rename ----------


def rename_artifact(
    client: NotebookLMClient,
    artifact_id: str,
    new_title: str,
) -> RenameResult:
    """Rename a studio artifact.

    Returns:
        RenameResult with artifact_id and new_title

    Raises:
        ValidationError: If parameters are missing
        ServiceError: If rename fails
    """
    if not artifact_id:
        raise ValidationError("artifact_id is required for rename")
    if not new_title:
        raise ValidationError("new_title is required for rename")

    try:
        success = client.rename_studio_artifact(artifact_id, new_title)
        if not success:
            raise ServiceError(
                f"Rename returned falsy for artifact {artifact_id}",
                user_message="Failed to rename artifact.",
            )
        return RenameResult(artifact_id=artifact_id, new_title=new_title)
    except (ValidationError, ServiceError):
        raise
    except Exception as e:
        raise ServiceError(
            f"Failed to rename artifact: {e}",
            user_message="Could not rename artifact.",
        ) from e


# ---------- Delete ----------


def delete_artifact(
    client: NotebookLMClient,
    artifact_id: str,
    notebook_id: str,
) -> None:
    """Delete a studio artifact permanently.

    Raises:
        ServiceError: If deletion fails
    """
    try:
        result = client.delete_studio_artifact(artifact_id, notebook_id=notebook_id)
        if not result:
            raise ServiceError(
                f"Delete returned falsy for artifact {artifact_id}",
                user_message="Failed to delete artifact.",
            )
    except ServiceError:
        raise
    except Exception as e:
        raise ServiceError(
            f"Failed to delete artifact: {e}",
            user_message="Could not delete artifact.",
        ) from e


# ---------- Revise ----------


def revise_artifact(
    client: NotebookLMClient,
    artifact_id: str,
    slide_instructions: Sequence[SlideInstruction] | None = None,
    *,
    notebook_id: str | None = None,
    add_pages: Sequence[NewPage] | None = None,
    delete_pages: Sequence[int] | None = None,
    page_order: Sequence[int] | None = None,
) -> ReviseResult:
    """Revise a slide deck or a comic. Creates a NEW artifact.

    Args:
        client: NotebookLM client
        artifact_id: UUID of the existing slide deck or comic
        slide_instructions: List of dicts with 'slide' (1-based) and 'instruction' keys
            e.g. [{"slide": 1, "instruction": "Make the title larger"}]
        notebook_id: Notebook UUID. Required to revise a comic. When given, the
            artifact type is checked first.
        add_pages: Comics only. Pages to insert.
        delete_pages: Comics only. Current page numbers to remove.
        page_order: Comics only. New order of the remaining current pages.

    Returns:
        ReviseResult with new artifact details

    Raises:
        ValidationError: If inputs are invalid or the artifact cannot be revised
        ServiceError: If API call fails
    """
    if not artifact_id:
        raise ValidationError("artifact_id is required")
    page_changes = bool(add_pages or delete_pages or page_order)

    match = _find_artifact(client, notebook_id, artifact_id) if notebook_id else None
    if match is not None:
        if match.get("type") == "comic":
            return _revise_comic(
                client, match, slide_instructions, add_pages, delete_pages, page_order
            )
        if match.get("type") != "slide_deck":
            raise ValidationError(
                f"Artifact {artifact_id} is a {match.get('type')}; revise supports "
                "slide decks and comics only.",
            )

    if page_changes:
        raise ValidationError("Adding, deleting and reordering pages is supported for comics only.")
    if not slide_instructions:
        raise ValidationError("slide_instructions must not be empty")

    converted = _convert_instructions(slide_instructions, "Slide")
    return _send_revision(
        lambda: client.revise_slide_deck(artifact_id=artifact_id, slide_instructions=converted),
        artifact_id,
        "slide_deck",
    )


def revise_comic(
    client: NotebookLMClient,
    notebook_id: str,
    artifact_id: str,
    *,
    page_instructions: Sequence[SlideInstruction] | None = None,
    add_pages: Sequence[NewPage] | None = None,
    delete_pages: Sequence[int] | None = None,
    page_order: Sequence[int] | None = None,
) -> ReviseResult:
    """Revise a comic: change, add, delete or reorder pages. Creates a NEW comic.

    All page numbers refer to the comic's current pages and start at 1.

    Raises:
        ValidationError: If the artifact is not a completed comic or a change is invalid
        ServiceError: If API call fails
    """
    match = _find_artifact(client, notebook_id, artifact_id)
    if match is None:
        raise ValidationError(f"Artifact {artifact_id} was not found in this notebook.")
    if match.get("type") != "comic":
        raise ValidationError(f"Artifact {artifact_id} is a {match.get('type')}, not a comic.")
    return _revise_comic(client, match, page_instructions, add_pages, delete_pages, page_order)


def _find_artifact(
    client: NotebookLMClient, notebook_id: str, artifact_id: str
) -> ArtifactInfo | None:
    matches = get_studio_status(client, notebook_id, artifact_id=artifact_id)["artifacts"]
    return next((m for m in matches if m.get("artifact_id") == artifact_id), None)


def _convert_instructions(
    instructions: Sequence[SlideInstruction], noun: str
) -> list[tuple[int, str]]:
    """Validate 1-based instructions and convert them to 0-based pairs."""
    converted: list[tuple[int, str]] = []
    for item in instructions:
        number = item.get("slide")
        instruction = item.get("instruction", "")
        if not isinstance(number, int) or number < 1:
            raise ValidationError(
                f"{noun} numbers must be integers >= 1 (got {number!r}). "
                f"{noun} numbers are 1-based ({noun.lower()} 1 = first {noun.lower()})."
            )
        if not instruction:
            raise ValidationError(f"Instruction for {noun.lower()} {number} must not be empty.")
        converted.append((number - 1, instruction))  # 0-based for API
    return converted


def _revise_comic(
    client: NotebookLMClient,
    comic: ArtifactInfo,
    page_instructions: Sequence[SlideInstruction] | None,
    add_pages: Sequence[NewPage] | None,
    delete_pages: Sequence[int] | None,
    page_order: Sequence[int] | None,
) -> ReviseResult:
    artifact_id = comic["artifact_id"]
    if comic.get("status") != "completed":
        raise ValidationError(
            f"Comic {artifact_id} is {comic.get('status')}; only a completed comic can be revised."
        )
    total = comic.get("comic_page_count")
    if not total:
        raise ServiceError(
            f"No page count for comic {artifact_id}",
            user_message="Could not read the comic's pages, so it cannot be revised.",
        )

    def check_page(number: object, what: str) -> int:
        if not isinstance(number, int) or not 1 <= number <= total:
            raise ValidationError(f"{what} {number!r} is not a page of this comic (1-{total}).")
        return number

    edits = _convert_instructions(page_instructions or [], "Page")
    deleted = [check_page(n, "Deleted page") for n in delete_pages or []]
    if len(set(deleted)) != len(deleted):
        raise ValidationError("delete_pages lists the same page more than once.")
    edited = [index + 1 for index, _ in edits]
    for number in edited:
        check_page(number, "Edited page")
        if number in deleted:
            raise ValidationError(f"Page {number} cannot be both edited and deleted.")
    if len(set(edited)) != len(edited):
        raise ValidationError("Give one instruction per page.")

    remaining = [n for n in range(1, total + 1) if n not in deleted]
    if page_order:
        if sorted(page_order) != remaining:
            raise ValidationError(
                f"page_order must list each remaining page exactly once: {remaining}."
            )
        sequence = list(page_order)
    else:
        sequence = remaining

    inserts: dict[int, list[str]] = {}
    for page in add_pages or []:
        after, instruction = page.get("after"), page.get("instruction", "")
        if after != 0 and after not in remaining:
            raise ValidationError(
                f"add_pages 'after' must be 0 (start) or a page you are keeping (got {after!r})."
            )
        if not instruction:
            raise ValidationError("Each added page needs an instruction.")
        inserts.setdefault(after, []).append(instruction)

    new_pages = list(inserts.get(0, []))
    order = [-1] * len(new_pages)
    for number in sequence:
        order.append(number - 1)
        for instruction in inserts.get(number, []):
            order.append(-1)
            new_pages.append(instruction)

    if not order:
        raise ValidationError("A comic must keep at least one page.")
    restructured = order != list(range(total))
    if not edits and not restructured:
        raise ValidationError("Nothing to change: edit, add, delete or reorder at least one page.")

    return _send_revision(
        lambda: client.revise_comic(artifact_id, edits, new_pages, order if restructured else None),
        artifact_id,
        "comic",
    )


def _send_revision(
    send: Callable[[], dict[str, Any] | None], artifact_id: str, artifact_type: str
) -> ReviseResult:
    """Run a revision call and map failures to ServiceError."""
    noun = artifact_type.replace("_", " ")
    try:
        result = send()
    except RPCError as e:
        short_detail = e.detail_type.rsplit(".", 1)[-1] if e.detail_type else ""
        formatted_error = (
            f"Google API error code {e.error_code} ({short_detail})" if short_detail else str(e)
        )
        if e.error_code == 8:
            hint = (
                "NotebookLM limits how frequently artifacts can be revised. "
                "Wait 1-2 minutes and try again."
            )
        elif e.error_code == 7:
            hint = (
                f"Verify the artifact_id points to a completed {noun} in an editable "
                "notebook you own. NotebookLM rejects revisions "
                f"for view-only/shared {noun.split()[-1]}s."
            )
        else:
            hint = (
                f"Verify the artifact_id points to a completed {noun} and retry. "
                "If it still fails, NotebookLM is rejecting the revision request."
            )
        raise ServiceError(
            f"Failed to revise {noun}: {formatted_error}",
            user_message=f"Failed to revise {noun} — {formatted_error}.",
            hint=hint,
        ) from e
    except RPCDriftError as e:
        # Let the actionable NOTEBOOKLM_RPC_OVERRIDES guidance reach the user verbatim.
        raise ServiceError(message=str(e), user_message=str(e)) from e
    except Exception as e:
        raise ServiceError(
            f"Failed to revise {noun}: {e}",
            user_message=f"Could not revise {noun}.",
        ) from e

    if not result or not result.get("artifact_id"):
        raise ServiceError(
            f"NotebookLM rejected {noun} revision — no artifact returned.",
            user_message=(
                f"NotebookLM rejected {noun} revision. "
                f"Verify the artifact_id is a valid {noun} and try again."
            ),
        )

    return ReviseResult(
        artifact_type=artifact_type,
        artifact_id=result["artifact_id"],
        original_artifact_id=artifact_id,
        status=result.get("status", "in_progress"),
        message=f"{noun.capitalize()} revision started. A new artifact will be created.",
    )


# ---------- Immersive Audio Discovery & Preview ----------


def get_audio_formats(client: NotebookLMClient) -> dict[str, Any]:
    """Return account-supported audio formats and Immersive durations from the server catalog."""
    try:
        return client.get_studio_formats()
    except (ValidationError, ServiceError):
        raise
    except RPCDriftError as e:
        raise ServiceError(message=str(e), user_message=str(e)) from e
    except Exception as e:
        raise ServiceError(
            f"Failed to fetch studio formats: {e}",
            user_message="Could not retrieve available audio formats.",
        ) from e


def list_immersive_shows(
    client: NotebookLMClient,
    notebook_id: str,
    *,
    source_ids: list[str] | None = None,
    language: str = "en",
) -> ImmersiveShowsResult:
    """List AI-suggested Immersive Audio shows for a notebook.

    Each call returns fresh suggestions grounded in the notebook's sources. Pass
    any returned show dict directly to ``create_artifact(..., audio_format="immersive",
    immersive_show=show)`` so creation does not depend on an unstable index.
    """
    resolved_ids = _resolve_source_ids(client, notebook_id, source_ids)
    effective_language = (language or "en").strip() or "en"

    try:
        raw_shows = client.suggest_immersive_shows(
            notebook_id,
            source_ids=resolved_ids,
            language=effective_language,
        )
    except (ValidationError, ServiceError):
        raise
    except ResourceExhaustedError as e:
        raise ServiceError(
            f"Rate limited fetching immersive shows: {e}",
            user_message=f"Rate limited — {e}. Wait a moment and try again.",
        ) from e
    except RPCError as e:
        raise ServiceError(
            f"Failed to fetch immersive shows: {e}",
            user_message=f"Could not fetch suggested immersive shows — {e}.",
            hint=_IMMERSIVE_AUDIO_ROLLOUT_HINT,
        ) from e
    except RPCDriftError as e:
        raise ServiceError(message=str(e), user_message=str(e)) from e
    except Exception as e:
        raise ServiceError(
            f"Failed to fetch immersive shows: {e}",
            user_message="Could not fetch suggested immersive shows.",
            hint=_IMMERSIVE_AUDIO_ROLLOUT_HINT,
        ) from e

    shows: list[ImmersiveShow] = []
    for item in raw_shows:
        show: ImmersiveShow = {
            "title": str(item.get("title") or ""),
            "premise": str(item.get("premise") or ""),
        }
        if item.get("archetype_id"):
            show["archetype_id"] = str(item["archetype_id"])
        if item.get("speaker_summary"):
            show["speaker_summary"] = str(item["speaker_summary"])
        if item.get("sound_summary"):
            show["sound_summary"] = str(item["sound_summary"])
        if item.get("preview_spec") is not None:
            show["preview_spec"] = item["preview_spec"]
        shows.append(show)

    return ImmersiveShowsResult(
        notebook_id=notebook_id,
        language=effective_language,
        durations=list(constants.IMMERSIVE_AUDIO_DURATIONS),
        shows=shows,
        count=len(shows),
    )


def create_immersive_preview(
    client: NotebookLMClient,
    notebook_id: str,
    *,
    premise: str = "",
    immersive_show: Mapping[str, Any] | str | None = None,
    output_path: str | None = None,
    source_ids: list[str] | None = None,
    archetype_id: str | None = None,
    language: str = "en",
    enforce_output_root: bool = False,
) -> ImmersivePreviewResult:
    """Generate a ~25-second MP3 preview clip and expanded production spec.

    Optionally writes the MP3 clip to ``output_path``. The returned ``show_spec``
    contains the server-expanded ``show_description``, ``speaker_descriptions``,
    and ``sound_direction`` — pass it directly into ``create_artifact(...,
    audio_format="immersive", immersive_show=preview["show_spec"])`` so the full
    episode matches the preview's voices and soundscape.
    """
    show = _coerce_immersive_show(immersive_show)
    effective_premise = premise.strip()
    effective_archetype = archetype_id.strip() if isinstance(archetype_id, str) else ""
    preview_spec: list[Any] | None = None
    show_title = ""

    if show is not None:
        if not effective_premise and isinstance(show.get("premise"), str):
            effective_premise = show["premise"].strip()
        if not effective_archetype and isinstance(show.get("archetype_id"), str):
            effective_archetype = show["archetype_id"].strip()
        if isinstance(show.get("preview_spec"), list):
            preview_spec = show["preview_spec"]
        elif show.get("speaker_summary") or show.get("sound_summary"):
            preview_spec = [
                None,
                show.get("speaker_summary") or None,
                show.get("sound_summary") or None,
            ]
        if isinstance(show.get("title"), str):
            show_title = show["title"].strip()

    if not effective_premise:
        raise ValidationError(
            "A premise (via focus_prompt / premise or immersive_show.premise) is required "
            "to generate an immersive audio preview."
        )

    validated_path: str | None = None
    if output_path:
        from .downloads import validate_output_path

        validated_path = validate_output_path(output_path, enforce_root=enforce_output_root)

    resolved_ids = _resolve_source_ids(client, notebook_id, source_ids)
    effective_language = (language or "en").strip() or "en"

    try:
        raw = client.generate_immersive_preview(
            notebook_id,
            effective_premise,
            source_ids=resolved_ids,
            archetype_id=effective_archetype or None,
            language=effective_language,
            preview_spec=preview_spec,
        )
    except (ValidationError, ServiceError):
        raise
    except ResourceExhaustedError as e:
        raise ServiceError(
            f"Rate limited generating immersive preview: {e}",
            user_message=f"Rate limited — {e}. Wait a moment and try again.",
        ) from e
    except RPCError as e:
        raise ServiceError(
            f"Failed to generate immersive preview: {e}",
            user_message=f"Could not generate immersive audio preview — {e}.",
            hint=_IMMERSIVE_AUDIO_ROLLOUT_HINT,
        ) from e
    except RPCDriftError as e:
        raise ServiceError(message=str(e), user_message=str(e)) from e
    except Exception as e:
        raise ServiceError(
            f"Failed to generate immersive preview: {e}",
            user_message="Could not generate immersive audio preview.",
            hint=_IMMERSIVE_AUDIO_ROLLOUT_HINT,
        ) from e

    audio_bytes: bytes = raw["audio_bytes"]
    written_path: str | None = None
    if validated_path is not None:
        dest = Path(validated_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.{uuid4().hex[:8]}.tmp")
        try:
            tmp.write_bytes(audio_bytes)
            tmp.replace(dest)
        except Exception as e:
            tmp.unlink(missing_ok=True)
            raise ServiceError(
                f"Failed to write preview audio to {dest}: {e}",
                user_message=f"Could not save preview audio to '{dest}'.",
            ) from e
        written_path = str(dest)

    show_spec: ImmersiveShow = {"premise": effective_premise}
    if show_title:
        show_spec["title"] = show_title
    if effective_archetype:
        show_spec["archetype_id"] = effective_archetype
    if raw.get("show_description"):
        show_spec["show_description"] = raw["show_description"]
    if raw.get("speaker_descriptions"):
        show_spec["speaker_descriptions"] = raw["speaker_descriptions"]
    if raw.get("sound_direction"):
        show_spec["sound_direction"] = raw["sound_direction"]

    return ImmersivePreviewResult(
        notebook_id=notebook_id,
        output_path=written_path,
        mime_type=raw.get("mime_type") or "audio/mpeg",
        size_bytes=len(audio_bytes),
        duration_seconds=raw.get("duration_seconds"),
        show_spec=show_spec,
    )


# Interactive report services live in their own module; re-exported for callers.
from .interactive_reports import (  # noqa: E402, F401
    REVIEW_LABEL,
    BatchResult,
    ElementListResult,
    ElementOutcome,
    ReportElementInfo,
    ReportElementResult,
    ReportInfo,
    describe_element_settings,
    generate_report_element,
    generate_report_elements,
    get_report,
    list_report_elements,
    parse_element_plan,
    prepare_element_plan,
)
