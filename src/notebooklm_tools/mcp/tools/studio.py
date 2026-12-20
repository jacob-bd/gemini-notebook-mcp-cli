"""Studio tools - Artifact creation with consolidated studio_create."""

import json
import time as _time
from typing import Any

from ...services import ServiceError, ValidationError
from ...services import notebooks as notebooks_service
from ...services import studio as studio_service
from ...utils.config import get_default_language
from ._utils import ResultDict, coerce_list, error_result, get_client, logged_tool

# Auth guard: avoid a live HTTP check on every studio_create call. We check
# at most once per _AUTH_GUARD_TTL seconds; within that window the previous
# valid check is reused. Callers that need an immediate re-check (tests,
# refresh_auth) can reset this to 0.
#
# `_auth_guard_mtime` records the latest mtime of the active auth storage
# (modern multi-profile cookies.json OR the legacy auth.json, whichever is
# newer) at the moment the guard was populated. If a login flow rewrites
# either file while the server is running, the next call sees a different
# mtime and invalidates the guard even if the TTL has not elapsed. This
# closes the remaining stale-TTL window where auth could flip from valid
# to invalid during the cached window and the guard would otherwise skip
# the re-check.
_auth_guard_expires: float = 0.0
_auth_guard_mtime: Any = 0.0
_AUTH_GUARD_TTL: float = 60.0


def _get_auth_file_mtime() -> Any:
    """Return the auth guard invalidation token (revision in protected mode, mtime in file mode).

    Kept as a module-level function so the existing tests in
    `tests/test_mcp_auth_studio_failures.py` that monkeypatch
    `studio_tools._get_auth_file_mtime` continue to work without
    having to also patch the shim.
    """
    from ...services.auth import get_active_auth_state

    return get_active_auth_state()


def _studio_auth_is_valid() -> tuple[bool, str | None, str | None]:
    """Validate NotebookLM auth for studio_create pre-flight checks.

    Uses ``AuthHealthChecker`` (homepage + API fallback) and, when probes
    are inconclusive or falsely negative, confirms with the same live API
    path as ``nlm login --check``.
    """
    from ...services.auth import credentials_are_usable

    usable, status, detail = credentials_are_usable()
    if usable:
        return True, None, None
    return False, status, detail


def _normalize_studio_validation_error(message: str) -> str:
    """Preserve historical MCP wire wording for invalid artifact_type."""
    if message.startswith("Unknown artifact type "):
        return message.replace("Unknown artifact type", "Unknown artifact_type", 1)
    return message


@logged_tool()
def studio_create(
    notebook_id: str,
    artifact_type: str,
    source_ids: str | list[str] | None = None,
    confirm: bool = False,
    # Audio/Video options
    audio_format: str = "deep_dive",
    audio_length: str = "default",
    audio_minutes: int | None = None,
    immersive_show: dict[str, Any] | str | None = None,
    video_format: str = "explainer",
    visual_style: str = "auto_select",
    video_style_prompt: str = "",
    # Infographic options
    orientation: str = "landscape",
    detail_level: str = "standard",
    infographic_style: str = "auto_select",
    # Slide deck options
    slide_format: str = "detailed_deck",
    slide_length: str = "default",
    # Report options
    report_format: str = "Briefing Doc",
    report_template: str = "learning_overview",
    custom_prompt: str = "",
    # Quiz options
    question_count: int = 2,
    # Shared options
    difficulty: str = "medium",
    language: str = "",
    focus_prompt: str = "",
    # Mind map options
    title: str = "Mind Map",
    # Data table options
    description: str = "",
    # Comic options (orientation is shared with infographic)
    comic_style: str = "default",
    comic_length: str = "medium",
) -> ResultDict:
    """Create any NotebookLM studio artifact. Unified creation tool.

    Supports: audio, video, infographic, slide_deck, report, flashcards, quiz, data_table, mind_map, comic, site

    Args:
        notebook_id: Notebook UUID
        artifact_type: Type of artifact to create:
            - audio: Audio Overview (podcast)
            - video: Video Overview
            - infographic: Visual infographic
            - slide_deck: Presentation slides (PDF)
            - report: Text report (Briefing Doc, Study Guide, etc.)
            - flashcards: Study flashcards
            - quiz: Multiple choice quiz
            - data_table: Structured data table
            - mind_map: Visual mind map
            - comic: Comic (PDF). Generation takes 2-15 minutes.
            - site: Site (Gemini Notebook's native Sites Studio artifact — self-contained HTML web app). Generation takes 2-5 minutes.
        source_ids: Source IDs to use (default: all sources)
        confirm: Must be True after user approval

        Type-specific options:
        - audio: audio_format (deep_dive|brief|critique|debate|immersive), audio_length (short|default|long; classic formats only), audio_minutes (5|10|20|30|40, default 5; immersive only), immersive_show (optional show dict/JSON from studio_status(action="immersive_shows") or action="immersive_preview"; immersive only).
          For audio_format="immersive", ALWAYS guide the user before generating (do not silently default):
          (1) call studio_status(notebook_id, action="immersive_shows") first to show the 2 AI-suggested shows + Custom option;
          (2) ask the user to pick duration (5|10|20|30|40 min) and, for Custom, tailor show format (explainer, analysis, documentary, news briefing, expert interview, debate, trivia/call-in, on-location tour, investigative report), hosts/voice persona (solo, contrasting hosts, host+guest, narrator+quote reader, anchor+correspondents), music/soundscape (featured music/ambience vs no music/dry studio), speed (fast/natural/slow), tone (warm, clear, analytical, authoritative, curious, playful), and topic/language focus;
          (3) optionally offer studio_status(action="immersive_preview") for a ~25s MP3 clip + locked voice/sound show_spec before calling studio_create(confirm=True).
        - video: video_format (explainer|brief|cinematic|short), visual_style (auto_select|custom|classic|whiteboard|kawaii|anime|watercolor|retro_print|heritage|paper_craft; not for cinematic/short), video_style_prompt
        - infographic: orientation (landscape|portrait|square), detail_level (concise|standard|detailed), infographic_style (auto_select|sketch_note|professional|bento_grid|editorial|instructional|bricks|clay|anime|kawaii|scientific)
        - slide_deck: slide_format (detailed_deck|presenter_slides), slide_length (short|default)
        - report: report_format (Briefing Doc|Study Guide|Blog Post|Create Your Own|Interactive), custom_prompt
          - Interactive reports additionally take report_template (learning_overview) and embed
            studio elements (audio, video, slide deck, infographic, flashcards, quiz, mind map).
            Read the report and generate those elements with report(action=get|elements|generate).
        - flashcards: difficulty (easy|medium|hard)
        - quiz: question_count (int), difficulty (easy|medium|hard)
        - data_table: description (required)
        - mind_map: title
        - comic: comic_style (default|watercolor|kawaii|fantasy), comic_length (one_page|medium|long), orientation (landscape|portrait), language, focus_prompt. Comic is rolled out per Google account; generation takes 2-15 minutes.
        - site: focus_prompt (optional — matches native Sites Studio artifact: leave empty to let Gemini Notebook design the Site automatically from sources, or provide a standalone creative UX brief for custom apps; sites cannot be edited in place so revisions must pass a full cumulative brief), language (BCP-47). Generates a downloadable HTML app in 2-5 minutes.

        Common options:
        - language: BCP-47 code (en, es, fr, de, ja). Defaults to NOTEBOOKLM_HL env var or 'en'
        - focus_prompt: Optional focus text

    Example:
        studio_create(notebook_id="abc", artifact_type="audio", confirm=True)
        studio_create(notebook_id="abc", artifact_type="quiz", question_count=5, confirm=True)
    """
    if not language:
        language = get_default_language()

    # Coerce list params from MCP clients (may arrive as strings)
    source_ids = coerce_list(source_ids)

    # Validate type early (before confirmation check)
    try:
        studio_service.validate_artifact_type(artifact_type)
    except ValidationError as e:
        return error_result(_normalize_studio_validation_error(str(e)))

    # Confirmation check — show settings preview
    if not confirm:
        settings: dict[str, Any] = {
            "notebook_id": notebook_id,
            "artifact_type": artifact_type,
            "source_ids": source_ids or "all sources",
        }
        if artifact_type == "audio":
            if audio_format.lower() == "immersive":
                settings.update(
                    {
                        "format": "immersive",
                        "minutes": audio_minutes if audio_minutes is not None else 5,
                        "language": language,
                    }
                )
                if immersive_show:
                    try:
                        parsed_show = (
                            json.loads(immersive_show)
                            if isinstance(immersive_show, str)
                            else immersive_show
                        )
                    except json.JSONDecodeError:
                        parsed_show = None
                    if isinstance(parsed_show, dict):
                        if parsed_show.get("title"):
                            settings["show_title"] = parsed_show["title"]
                        if parsed_show.get("archetype_id"):
                            settings["archetype_id"] = parsed_show["archetype_id"]
            else:
                settings.update(
                    {"format": audio_format, "length": audio_length, "language": language}
                )
        elif artifact_type == "video":
            settings.update(
                {"format": video_format, "visual_style": visual_style, "language": language}
            )
            if video_style_prompt:
                settings["video_style_prompt"] = video_style_prompt
        elif artifact_type == "infographic":
            settings.update(
                {
                    "orientation": orientation,
                    "detail_level": detail_level,
                    "infographic_style": infographic_style,
                    "language": language,
                }
            )
        elif artifact_type == "slide_deck":
            settings.update({"format": slide_format, "length": slide_length, "language": language})
        elif artifact_type == "report":
            settings.update({"format": report_format, "language": language})
            if report_format.strip().lower() == "interactive":
                settings["report_template"] = report_template
        elif artifact_type in ("flashcards", "quiz"):
            settings.update({"difficulty": difficulty})
            if artifact_type == "quiz":
                settings["question_count"] = question_count
        elif artifact_type == "data_table":
            settings.update({"description": description, "language": language})
        elif artifact_type == "mind_map":
            settings.update({"title": title})
        elif artifact_type == "comic":
            settings.update(
                {
                    "style": comic_style,
                    "length": comic_length,
                    "orientation": orientation,
                    "language": language,
                }
            )
        elif artifact_type == "site":
            settings.update({"language": language})
            effective_site_prompt = focus_prompt.strip() or custom_prompt.strip()
            if effective_site_prompt:
                settings["focus_prompt"] = effective_site_prompt
        if focus_prompt and artifact_type != "site":
            settings["focus_prompt"] = focus_prompt

        return {
            "status": "pending_confirmation",
            "message": f"Please confirm these settings before creating {artifact_type}:",
            "settings": settings,
            "note": "Set confirm=True after user approves these settings.",
        }

    # Pre-flight auth gate: fail loudly NOW rather than returning a fake
    # success with an artifact_id that silently fails seconds later.
    # The TTL guard avoids an HTTP round-trip on every call; we check at most
    # once per minute. The mtime guard additionally invalidates the cache if
    # the auth file changed on disk (e.g. `nlm login` rewrote it externally
    # during the cached window), so a stale-TTL window can't skip the re-check
    # when the user just refreshed their tokens.
    # On a cache miss we do a live fetch AND save the result so the next
    # get_client() skips its own re-fetch (CSRF is on disk).
    # On a failed check we also clear the guard so the next call retries
    # immediately instead of waiting up to 60s for the TTL to expire.
    global _auth_guard_expires, _auth_guard_mtime
    _now = _time.monotonic()
    _current_mtime = _get_auth_file_mtime()
    if _now >= _auth_guard_expires or _current_mtime != _auth_guard_mtime:
        auth_valid, auth_reason, auth_error = _studio_auth_is_valid()
        if not auth_valid:
            _auth_guard_expires = 0.0
            _auth_guard_mtime = 0.0
            return error_result(
                f"Cannot create {artifact_type}: NotebookLM auth is not valid. "
                "Run `nlm login` in a terminal to re-authenticate, then retry. "
                "`refresh_auth()` validates cached credentials and then attempts headless recovery before requiring an interactive login.",
                hint="nlm login",
                reason=auth_reason,
                details=auth_error,
            )
        _auth_guard_expires = _now + _AUTH_GUARD_TTL
        _auth_guard_mtime = _current_mtime

    try:
        client = get_client()
        # Comics and sites take no title: the service ignores it, so it is not sent.
        title_options: dict[str, Any] = (
            {} if artifact_type in ("comic", "site") else {"title": title}
        )
        result = studio_service.create_artifact(
            client,
            notebook_id,
            artifact_type,
            source_ids=source_ids,
            audio_format=audio_format,
            audio_length=audio_length,
            audio_minutes=audio_minutes,
            immersive_show=immersive_show,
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
            **title_options,
        )
        artifact_status = result.get("status")
        result_payload = dict(result)
        if artifact_status is not None:
            result_payload["artifact_status"] = artifact_status
            result_payload.pop("status", None)
        return {
            **result_payload,
            "status": "success",
            "notebook_url": notebooks_service.notebook_url(client, notebook_id),
        }
    except ValidationError as e:
        return error_result(_normalize_studio_validation_error(str(e)))
    except ServiceError as e:
        return error_result(e.user_message, hint=e.hint)
    except Exception as e:
        return error_result(str(e))


@logged_tool()
def studio_status(
    notebook_id: str,
    action: str = "status",
    artifact_id: str | None = None,
    new_title: str | None = None,
    include_details: bool = False,
    limit: int = 20,
    offset: int = 0,
    source_ids: str | list[str] | None = None,
    language: str = "",
    immersive_show: dict[str, Any] | str | None = None,
    focus_prompt: str = "",
    output_path: str | None = None,
) -> ResultDict:
    """Check studio content generation status and get URLs, rename an artifact, or discover Immersive Audio shows.

    Args:
        notebook_id: Notebook UUID
        action: Action to perform:
            - status (default): List all artifacts with their status and URLs
            - rename: Rename an artifact (requires artifact_id and new_title)
            - list_types: List all supported artifact types with their options
            - immersive_shows: Fetch fresh AI-suggested Immersive Audio shows (title, premise,
              archetype_id, speaker/sound summaries) grounded in the notebook's sources
            - immersive_preview: Generate a ~25-second MP3 preview clip + expanded production
              show_spec (speaker_descriptions, sound_direction) for an Immersive show or custom prompt
        artifact_id: For status, return only this artifact. Required for action="rename".
        new_title: Required for action="rename" - the new title for the artifact
        include_details: Include prompts, source IDs, report content, and media details
        limit: Maximum artifacts to return for status (1-100, default 20)
        offset: Number of artifacts to skip for status pagination
        source_ids: Optional source IDs for action="immersive_shows" / "immersive_preview"
        language: Optional BCP-47 language code for action="immersive_shows" / "immersive_preview"
        immersive_show: Show dict/JSON (from action="immersive_shows") for action="immersive_preview"
        focus_prompt: Premise/prompt text for action="immersive_preview" when not passing immersive_show
        output_path: Optional .mp3 file path (inside download dir) to save the preview clip for action="immersive_preview"

    Returns:
        Dictionary with status and results.
        For action="status":
            - status: "success"
            - artifacts: Lean page of artifacts, each containing:
                - artifact_id: UUID
                - title: Artifact title
                - type: audio, video, report, etc.
                - status: queued, in_progress, completed, failed
                - created_at: Creation timestamp
                - elapsed_seconds: Seconds since created_at (present while queued or in_progress)
                - error_reason: Failure guidance when status is failed
              With include_details=True, artifacts also include prompts (`custom_instructions`),
              source IDs (`source_ids`), direct browser/share link (`artifact_url`),
              file/site metadata (`site_language`, `download_filename`, `mime_type`), report
              content, media URLs
              (`audio_url`, `audio_video_url` visualizer MP4, `video_url`, `infographic_url`,
              `slide_deck_url`), Immersive Audio production metadata (`duration_seconds`,
              `audio_format`, `target_duration_minutes`, `archetype_id`, `show_description`,
              `speaker_descriptions`, `sound_direction`), slide_deck_page_count /
              comic_page_count, per-page `pages` metadata (caption + intended panel/slide
              script text for comics and slide decks), comic_url, and other rich fields.
            - summary: Counts of total, completed, in_progress, queued
            - pagination: returned, offset, limit, and has_more
    """
    try:
        if action == "list_types":
            from .studio_advanced import _get_studio_types

            return _get_studio_types()

        client = get_client()

        if action == "rename":
            if not artifact_id:
                return error_result("artifact_id is required for action=rename")
            if not new_title:
                return error_result("new_title is required for action=rename")
            rename_result = studio_service.rename_artifact(client, artifact_id, new_title)
            return {
                "status": "success",
                "action": "rename",
                "message": f"Artifact renamed to '{rename_result['new_title']}'",
                **rename_result,
            }

        if action == "immersive_shows":
            resolved_lang = language or get_default_language()
            shows_result = studio_service.list_immersive_shows(
                client,
                notebook_id,
                source_ids=coerce_list(source_ids),
                language=resolved_lang,
            )
            return {
                "status": "success",
                "action": "immersive_shows",
                **shows_result,
                "notebook_url": notebooks_service.notebook_url(client, notebook_id),
            }

        if action == "immersive_preview":
            resolved_lang = language or get_default_language()
            preview_result = studio_service.create_immersive_preview(
                client,
                notebook_id,
                premise=focus_prompt,
                immersive_show=immersive_show,
                output_path=output_path,
                source_ids=coerce_list(source_ids),
                language=resolved_lang,
                enforce_output_root=True,
            )
            return {
                "status": "success",
                "action": "immersive_preview",
                **preview_result,
                "notebook_url": notebooks_service.notebook_url(client, notebook_id),
            }

        status_result = studio_service.get_studio_status(
            client,
            notebook_id,
            artifact_id=artifact_id,
            include_details=include_details,
            limit=limit,
            offset=offset,
        )
        return {
            "status": "success",
            "notebook_id": notebook_id,
            "summary": {
                "total": status_result["total"],
                "completed": status_result["completed"],
                "in_progress": status_result["in_progress"],
                "queued": status_result["queued"],
            },
            "artifacts": status_result["artifacts"],
            "pagination": {
                "returned": status_result["returned"],
                "offset": status_result["offset"],
                "limit": status_result["limit"],
                "has_more": status_result["has_more"],
            },
            "notebook_url": notebooks_service.notebook_url(client, notebook_id),
        }
    except (ValidationError, ServiceError) as e:
        message = e.user_message if isinstance(e, ServiceError) else str(e)
        return error_result(message, hint=getattr(e, "hint", None))
    except Exception as e:
        return error_result(str(e))


@logged_tool()
def report(
    notebook_id: str,
    artifact_id: str,
    action: str,
    wait_for: list[str] | str = "",
    timeout: int = 600,
    include_content: bool = False,
    plan: list[dict[str, Any]] | str | None = None,
    language: str = "",
    confirm: bool = False,
) -> ResultDict:
    """Work with an interactive report's embedded elements. Unified report tool.

    Create the report itself with studio_create(artifact_type="report",
    report_format="Interactive"). Then:

    Args:
        notebook_id: Notebook UUID
        artifact_id: Interactive report artifact UUID
        action: Operation to perform:
            - get: report markdown, prompt, language, source_ids, parse_status
              and every element
            - elements: list elements; each has element_id, type (audio|video|
              slide_deck|infographic|flashcards|quiz|mind_map|unsupported),
              element_status, description (card recommendation), section
              ({heading, text} it sits in, or null) and settings (allowed values
              + defaults). Optional wait_for / timeout / include_content.
            - generate: validate or run a plan of 1-20 elements (see plan)
        wait_for: (elements) element ids to wait on, list or comma-separated;
            returns when all are completed/failed/suggested/missing or timeout
        timeout: (elements) max seconds to wait (default 600); timed_out=true is
            not an error
        include_content: (elements) inline content of completed quiz/flashcards/
            mind map for review. Review is against the plan and section, not the
            original sources.
        plan: (generate) list of {"element_id", "steering_prompt"?, "settings"?}.
            Omit steering_prompt to use the element's saved prompt or card
            description. settings use names from action="elements". Sources and
            language come from the report.
        language: (generate) BCP-47 override (default: the report's language)
        confirm: (generate) without it the plan is only validated and returned
            with generations_to_start for the user's approval; with confirm=True
            every item is started. One item's failure does not stop others; a
            quota/auth failure stops the rest (stopped_reason). outcome per item:
            started | failed | unknown (kickoff response lost; NOT re-sent) |
            not_started. Never set confirm=True unless the user approved this
            exact plan or explicitly delegated choosing AND generating.

    Example:
        report(notebook_id="nb", artifact_id="rep", action="elements")
        report(notebook_id="nb", artifact_id="rep", action="generate",
               plan=[{"element_id": "el-1", "settings": {"difficulty": "hard"}}])
        report(notebook_id="nb", artifact_id="rep", action="elements",
               wait_for=["el-1"], include_content=True)
    """
    valid_actions = ("get", "elements", "generate")
    if action not in valid_actions:
        return error_result(f"Unknown action '{action}'. Valid actions: {', '.join(valid_actions)}")

    try:
        if action == "generate":
            if plan is None or plan == "":
                return error_result("action='generate' requires a plan (list of elements).")
            raw = json.loads(plan) if isinstance(plan, str) else plan
            items = studio_service.parse_element_plan(raw)

        client = get_client()

        if action == "get":
            payload = dict(studio_service.get_report(client, notebook_id, artifact_id))
            artifact_status = payload.pop("status", None)
            return {
                "status": "success",
                **payload,
                "artifact_status": artifact_status,
                "notebook_url": notebooks_service.notebook_url(client, notebook_id),
            }

        if action == "elements":
            ids = coerce_list(wait_for) if wait_for else None
            listing = studio_service.list_report_elements(
                client,
                notebook_id,
                artifact_id,
                wait_for=ids,
                timeout=float(timeout),
                include_content=include_content,
            )
            return {
                "status": "success",
                **listing,
                "total": len(listing["elements"]),
                "notebook_url": notebooks_service.notebook_url(client, notebook_id),
            }

        if not confirm:
            prepared = studio_service.prepare_element_plan(
                client, notebook_id, artifact_id, items, language or None
            )
            return {
                "status": "pending_confirmation",
                "message": "Show this plan to the user and get approval before confirm=True.",
                "generations_to_start": len(prepared.elements),
                "language": prepared.language,
                "source_ids": prepared.source_ids,
                "plan": [
                    {
                        "element_id": el.element_id,
                        "type": el.type,
                        "title": el.title,
                        "steering_prompt": el.prompt,
                        "settings": el.settings_named,
                    }
                    for el in prepared.elements
                ],
            }
        batch = studio_service.generate_report_elements(
            client, notebook_id, artifact_id, items, language=language or None
        )
        return {
            "status": "success",
            **batch,
            "notebook_url": notebooks_service.notebook_url(client, notebook_id),
        }
    except json.JSONDecodeError as e:
        return error_result(f"plan is not valid JSON: {e}")
    except (ValidationError, ServiceError) as e:
        message = e.user_message if isinstance(e, ServiceError) else str(e)
        return error_result(message, hint=getattr(e, "hint", None))
    except Exception as e:
        return error_result(str(e))


@logged_tool()
def studio_delete(
    notebook_id: str,
    artifact_id: str,
    confirm: bool = False,
) -> ResultDict:
    """Delete studio artifact. IRREVERSIBLE. Requires confirm=True.

    Args:
        notebook_id: Notebook UUID
        artifact_id: Artifact UUID (from studio_status)
        confirm: Must be True after user approval
    """
    if not confirm:
        return error_result(
            "Deletion not confirmed. Set confirm=True after user approval.",
            warning="This action is IRREVERSIBLE.",
            hint="Call studio_status first to list artifacts with their IDs.",
        )

    try:
        if not artifact_id:
            return error_result("artifact_id is required.")
        client = get_client()
        studio_service.delete_artifact(client, artifact_id, notebook_id)
        return {
            "status": "success",
            "message": f"Artifact {artifact_id} has been permanently deleted.",
            "notebook_id": notebook_id,
        }
    except ServiceError as e:
        return error_result(e.user_message, hint=e.hint)
    except Exception as e:
        return error_result(str(e))


@logged_tool()
def studio_revise(
    notebook_id: str,
    artifact_id: str,
    slide_instructions: list[studio_service.SlideInstruction] | None = None,
    confirm: bool = False,
    add_pages: list[studio_service.NewPage] | None = None,
    delete_pages: list[int] | None = None,
    page_order: list[int] | None = None,
) -> ResultDict:
    """Revise a slide deck or a comic. Creates a NEW artifact.

    The original is not modified. Poll studio_status after calling to check when
    the new artifact is ready. All numbers are 1-based and refer to the current
    slides/pages.

    Args:
        notebook_id: Notebook UUID
        artifact_id: UUID of the slide deck or comic to revise (from studio_status)
        slide_instructions: Changes to existing slides or comic pages, each with:
            - slide: slide or page number
            - instruction: the desired change
            Example: [{"slide": 1, "instruction": "Make the title larger"}]
        confirm: Must be True after user approval
        add_pages: Comics only. [{"after": 2, "instruction": "what the new page shows"}];
            after=0 inserts at the start
        delete_pages: Comics only. Page numbers to remove, e.g. [4]
        page_order: Comics only. New order of the kept pages, e.g. [3, 1, 2]

    Example:
        studio_revise(
            notebook_id="abc",
            artifact_id="comic-id",
            slide_instructions=[{"slide": 2, "instruction": "Make it night time"}],
            delete_pages=[4],
            confirm=True
        )
    """
    if not confirm:
        settings: dict[str, Any] = {
            "notebook_id": notebook_id,
            "artifact_id": artifact_id,
            "slides_to_revise": [
                f"Slide {s.get('slide', '?')}: {s.get('instruction', '')}"
                for s in slide_instructions or []
            ],
        }
        if add_pages:
            settings["add_pages"] = add_pages
        if delete_pages:
            settings["delete_pages"] = delete_pages
        if page_order:
            settings["page_order"] = page_order
        return {
            "status": "pending_confirmation",
            "message": "Please confirm before revising:",
            "settings": settings,
            "note": "This creates a NEW artifact with the changes applied. The original is not modified. Set confirm=True after user approves.",
        }

    try:
        if not artifact_id:
            return error_result("artifact_id is required.")
        if not (slide_instructions or add_pages or delete_pages or page_order):
            return error_result("slide_instructions must not be empty.")
        client = get_client()
        result = studio_service.revise_artifact(
            client,
            artifact_id,
            slide_instructions,
            notebook_id=notebook_id,
            add_pages=add_pages,
            delete_pages=delete_pages,
            page_order=page_order,
        )
        return {
            "status": "success",
            "notebook_url": notebooks_service.notebook_url(client, notebook_id),
            **result,
        }
    except (ValidationError, ServiceError) as e:
        message = e.user_message if isinstance(e, ServiceError) else str(e)
        return error_result(message, hint=getattr(e, "hint", None))
    except Exception as e:
        return error_result(str(e))
