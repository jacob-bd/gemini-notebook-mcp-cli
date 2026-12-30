"""Pipeline automation service — define and execute multi-step notebook workflows."""

import re
import time
from pathlib import Path
from typing import Any

import yaml

from ..core.client import NotebookLMClient
from ..utils.config import get_default_language, get_storage_dir
from . import chat as chat_service
from . import notebooks as notebooks_service
from . import sources as sources_service
from . import studio as studio_service
from ._compat import TypedDict
from .errors import ValidationError

PIPELINES_DIR = "pipelines"

# Built-in pipeline templates
BUILTIN_PIPELINES = {
    "ingest-and-podcast": {
        "name": "ingest-and-podcast",
        "description": "Add a URL source, query for summary, then generate audio podcast",
        "steps": [
            {"action": "source_add", "params": {"type": "url", "url": "$INPUT_URL"}},
            {
                "action": "notebook_query",
                "params": {"query": "Summarize the content that was just added"},
            },
            {"action": "studio_create", "params": {"artifact_type": "audio"}},
        ],
    },
    "research-and-report": {
        "name": "research-and-report",
        "description": "Add a URL source and generate a briefing doc report",
        "steps": [
            {"action": "source_add", "params": {"type": "url", "url": "$INPUT_URL"}},
            {
                "action": "studio_create",
                "params": {"artifact_type": "report", "report_format": "Briefing Doc"},
            },
        ],
    },
    "multi-format": {
        "name": "multi-format",
        "description": "Generate audio, report, and flashcards from a notebook",
        "steps": [
            {"action": "studio_create", "params": {"artifact_type": "audio"}},
            {"action": "studio_create", "params": {"artifact_type": "report"}},
            {"action": "studio_create", "params": {"artifact_type": "flashcards"}},
        ],
    },
}

# Valid pipeline actions mapped to service functions
VALID_ACTIONS = {
    "source_add",
    "notebook_query",
    "studio_create",
    "notebook_create",
}

_BLOCKED_STUDIO_ARTIFACT_TYPES = frozenset({"comic", "site", "interactive_report"})


class StepResult(TypedDict):
    """Result of a single pipeline step."""

    step: int
    action: str
    success: bool
    result: Any
    error: str | None
    duration_ms: int


class PipelineResult(TypedDict):
    """Result of a complete pipeline execution."""

    pipeline_name: str
    notebook_id: str
    steps: list[StepResult]
    total_steps: int
    succeeded: int
    failed: int
    total_duration_ms: int


class PipelineInfo(TypedDict):
    """Pipeline metadata."""

    name: str
    description: str
    steps_count: int
    source: str  # "builtin" or "user"


def _get_pipelines_dir() -> Path:
    """Get pipelines storage directory."""
    d = get_storage_dir() / PIPELINES_DIR
    d.mkdir(exist_ok=True)
    return d


# Pipeline names are identifiers, not paths. Constrain them to a safe charset so
# a caller-supplied name cannot be interpolated into a filesystem path to read
# or write files outside the pipelines directory (GHSA-596g-p98x-c7hw). Both
# ``..`` sequences and absolute paths (which Path.__truediv__ resolves against
# the left operand's root) are rejected because a separator is never allowed.
_PIPELINE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _validate_pipeline_name(name: str) -> str:
    """Validate a pipeline name, rejecting anything that could escape the dir.

    Raises:
        ValidationError: If the name is not a safe identifier.
    """
    if not isinstance(name, str) or name in {".", ".."} or not _PIPELINE_NAME_RE.match(name):
        raise ValidationError(
            f"Invalid pipeline name '{name}'.",
            user_message=(
                "Pipeline names may contain letters, digits, dot, dash and "
                "underscore only (up to 64 characters)."
            ),
        )
    return name


def _substitute_vars(params: dict, variables: dict[str, str]) -> dict:
    """Replace $VARIABLE placeholders in params with actual values."""
    result = {}
    for key, value in params.items():
        if isinstance(value, str) and value.startswith("$"):
            var_name = value[1:]  # strip $
            if var_name in variables:  # noqa: SIM401
                result[key] = variables[var_name]
            else:
                result[key] = value  # keep as-is if not found
        else:
            result[key] = value
    return result


def _validate_studio_params(params: dict[str, Any], *, step_prefix: str = "") -> None:
    """Reject Studio configurations that require guided confirmation."""
    artifact_type = params.get("artifact_type", "audio")
    normalized_type = artifact_type.strip().lower() if isinstance(artifact_type, str) else ""
    if normalized_type in _BLOCKED_STUDIO_ARTIFACT_TYPES:
        raise ValidationError(
            f"{step_prefix}{artifact_type} creation is not supported in batch/pipeline; "
            "use studio_create with confirm.",
        )

    report_format = params.get("report_format")
    if (
        normalized_type == "report"
        and isinstance(report_format, str)
        and report_format.strip().lower() == "interactive"
    ):
        raise ValidationError(
            f"{step_prefix}Interactive report creation is not supported in batch/pipeline; "
            "use studio_create with confirm.",
        )

    audio_format = params.get("audio_format")
    if (
        normalized_type == "audio"
        and isinstance(audio_format, str)
        and audio_format.strip().lower() == "immersive"
    ):
        raise ValidationError(
            f"{step_prefix}Immersive audio creation is not supported in batch/pipeline; "
            "use studio_create with confirm.",
        )


def _validate_step(step: Any, step_index: int) -> tuple[str, dict[str, Any]]:
    """Validate a single pipeline step definition and return (action, params)."""
    prefix = f"Step {step_index + 1}: "
    if not isinstance(step, dict):
        raise ValidationError(f"{prefix}Pipeline step must be a mapping with an 'action' field.")

    action = step.get("action", "")
    if not isinstance(action, str):
        raise ValidationError(f"{prefix}Pipeline step action must be a string.")

    if action == "notebook_delete":
        raise ValidationError(
            f"{prefix}notebook_delete is not supported in pipelines because deletion is "
            "irreversible. Use notebook_delete(confirm=True) or "
            "batch(action='delete', confirm=True).",
        )

    if action not in VALID_ACTIONS:
        raise ValidationError(
            f"{prefix}Unknown action '{action}'. Valid: {', '.join(sorted(VALID_ACTIONS))}",
        )

    params = step.get("params")
    if params is None:
        params = {}
    elif not isinstance(params, dict):
        raise ValidationError(f"{prefix}Pipeline step 'params' must be a mapping.")

    if action == "studio_create":
        _validate_studio_params(params, step_prefix=prefix)

    return action, params


def _validate_pipeline_steps(steps: Any) -> list[tuple[str, dict[str, Any]]]:
    """Validate a pipeline's full step list before persisting or executing."""
    if not isinstance(steps, list) or not steps:
        raise ValidationError(
            "At least one step is required.",
            user_message="Pipeline must have at least one step.",
        )
    return [_validate_step(step, i) for i, step in enumerate(steps)]


def inspect_pipeline_confirmation(
    pipeline_name: str,
    variables: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Load and validate a pipeline without executing it, reporting Studio steps.

    Allows callers (such as the MCP layer) to reject forbidden actions or
    prompt for confirmation before initializing a client or running step 1.
    """
    pipeline_def = _load_pipeline(pipeline_name)
    if not pipeline_def:
        raise ValidationError(
            f"Pipeline '{pipeline_name}' not found.",
            user_message=f"Pipeline '{pipeline_name}' not found. Use pipeline_list to see available pipelines.",
        )

    steps = pipeline_def.get("steps", [])
    if not isinstance(steps, list) or not steps:
        raise ValidationError(
            f"Pipeline '{pipeline_name}' has no steps.",
            user_message=f"Pipeline '{pipeline_name}' is empty.",
        )

    validated_steps = _validate_pipeline_steps(steps)
    resolved_vars = variables or {}
    studio_steps = []
    for i, (action, params) in enumerate(validated_steps):
        substituted = _substitute_vars(params, resolved_vars)
        if action == "studio_create":
            _validate_studio_params(substituted, step_prefix=f"Step {i + 1}: ")
            studio_steps.append(
                {
                    "step": i + 1,
                    "artifact_type": substituted.get("artifact_type", "audio"),
                    **{
                        k: substituted[k]
                        for k in ("audio_format", "audio_length", "report_format", "language")
                        if k in substituted
                    },
                }
            )

    return {
        "pipeline_name": pipeline_name,
        "total_steps": len(validated_steps),
        "requires_confirmation": bool(studio_steps),
        "studio_steps": studio_steps,
    }


def _execute_step(
    client: NotebookLMClient,
    notebook_id: str,
    action: str,
    params: dict,
) -> Any:
    """Execute a single pipeline step."""
    if action == "source_add":
        source_type = params.get("type", "url")
        url = params.get("url", "")
        text = params.get("text", "")
        return sources_service.add_source(
            client,
            notebook_id,
            source_type=source_type,
            url=url if source_type == "url" else None,
            text=text if source_type == "text" else None,
        )

    elif action == "notebook_query":
        query_text = params.get("query", "")
        return chat_service.query(client, notebook_id, query_text)

    elif action == "studio_create":
        _validate_studio_params(params)
        artifact_type = params.get("artifact_type", "audio")
        return studio_service.create_artifact(
            client,
            notebook_id,
            artifact_type,
            focus_prompt=params.get("focus_prompt", ""),
            audio_format=params.get("audio_format", "deep_dive"),
            audio_length=params.get("audio_length", "default"),
            report_format=params.get("report_format", "Briefing Doc"),
            custom_prompt=params.get("custom_prompt", ""),
            language=params.get("language") or get_default_language(),
        )

    elif action == "notebook_create":
        title = params.get("title", "")
        return notebooks_service.create_notebook(client, title)

    elif action == "notebook_delete":
        raise ValidationError(
            "notebook_delete is not supported in pipelines because deletion is "
            "irreversible. Use notebook_delete(confirm=True) or "
            "batch(action='delete', confirm=True).",
        )

    else:
        raise ValidationError(
            f"Unknown action '{action}'. Valid: {', '.join(sorted(VALID_ACTIONS))}",
        )


def pipeline_run(
    client: NotebookLMClient,
    notebook_id: str,
    pipeline_name: str,
    variables: dict[str, str] | None = None,
    *,
    confirm: bool = False,
) -> PipelineResult:
    """Execute a pipeline by name.

    Args:
        client: Authenticated client
        notebook_id: Target notebook UUID
        pipeline_name: Pipeline name (builtin or user-defined)
        variables: Variable substitutions (e.g. {"INPUT_URL": "https://..."})
        confirm: Must be True when the pipeline includes any studio_create step

    Returns:
        PipelineResult with per-step results

    Raises:
        ValidationError: If pipeline not found, contains forbidden/invalid steps,
            or requires confirmation for Studio generation
    """
    variables = variables or {}

    # Look up pipeline definition
    pipeline_def = _load_pipeline(pipeline_name)
    if not pipeline_def:
        raise ValidationError(
            f"Pipeline '{pipeline_name}' not found.",
            user_message=f"Pipeline '{pipeline_name}' not found. Use pipeline_list to see available pipelines.",
        )

    steps = pipeline_def.get("steps", [])
    if not isinstance(steps, list) or not steps:
        raise ValidationError(
            f"Pipeline '{pipeline_name}' has no steps.",
            user_message=f"Pipeline '{pipeline_name}' is empty.",
        )

    # Validate all steps upfront (including after variable substitution) before
    # executing step 1 so forbidden actions or blocked Studio types never cause
    # partial side effects.
    validated_steps = _validate_pipeline_steps(steps)
    resolved_steps: list[tuple[str, dict[str, Any]]] = []
    for i, (action, raw_params) in enumerate(validated_steps):
        params = _substitute_vars(raw_params, variables)
        if action == "studio_create":
            _validate_studio_params(params, step_prefix=f"Step {i + 1}: ")
        resolved_steps.append((action, params))

    if any(action == "studio_create" for action, _ in resolved_steps) and not confirm:
        raise ValidationError(
            f"Pipeline '{pipeline_name}' includes Studio generation steps and requires confirm=True.",
            user_message=(
                f"Pipeline '{pipeline_name}' includes Studio generation steps. "
                "Ask the user to confirm before setting confirm=True."
            ),
        )

    step_results: list[StepResult] = []
    total_start = time.monotonic()

    for i, (action, params) in enumerate(resolved_steps):
        step_start = time.monotonic()
        try:
            result = _execute_step(client, notebook_id, action, params)
            duration = int((time.monotonic() - step_start) * 1000)
            step_results.append(
                {
                    "step": i + 1,
                    "action": action,
                    "success": True,
                    "result": result,
                    "error": None,
                    "duration_ms": duration,
                }
            )
        except Exception as e:
            duration = int((time.monotonic() - step_start) * 1000)
            step_results.append(
                {
                    "step": i + 1,
                    "action": action,
                    "success": False,
                    "result": None,
                    "error": str(e),
                    "duration_ms": duration,
                }
            )
            # Stop on failure (sequential pipeline)
            break

    total_duration = int((time.monotonic() - total_start) * 1000)
    succeeded = sum(1 for s in step_results if s["success"])

    return {
        "pipeline_name": pipeline_name,
        "notebook_id": notebook_id,
        "steps": step_results,
        "total_steps": len(steps),
        "succeeded": succeeded,
        "failed": len(step_results) - succeeded,
        "total_duration_ms": total_duration,
    }


def _load_pipeline(name: str) -> dict | None:
    """Load a pipeline by name. Checks builtin first, then user-defined."""
    _validate_pipeline_name(name)

    # Check builtin
    if name in BUILTIN_PIPELINES:
        return BUILTIN_PIPELINES[name]

    # Check user-defined
    user_file = _get_pipelines_dir() / f"{name}.yaml"
    if user_file.exists():
        try:
            data = yaml.safe_load(user_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except yaml.YAMLError:
            return None

    return None


def pipeline_list() -> list[PipelineInfo]:
    """List all available pipelines (builtin + user-defined).

    Returns:
        List of PipelineInfo
    """
    pipelines: list[PipelineInfo] = []

    # Builtin
    for name, defn in BUILTIN_PIPELINES.items():
        pipelines.append(
            {
                "name": name,
                "description": defn.get("description", ""),
                "steps_count": len(defn.get("steps", [])),
                "source": "builtin",
            }
        )

    # User-defined
    pipelines_dir = _get_pipelines_dir()
    for f in sorted(pipelines_dir.glob("*.yaml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                pipelines.append(
                    {
                        "name": f.stem,
                        "description": data.get("description", ""),
                        "steps_count": len(data.get("steps", [])),
                        "source": "user",
                    }
                )
        except yaml.YAMLError:
            continue

    return pipelines


def pipeline_create(
    name: str,
    description: str,
    steps: list[dict],
    *,
    overwrite: bool = False,
) -> PipelineInfo:
    """Create a user-defined pipeline.

    Args:
        name: Pipeline name (used as filename)
        description: Human-readable description
        steps: List of step definitions
        overwrite: Allow replacing an existing user-defined pipeline

    Returns:
        PipelineInfo for the created pipeline

    Raises:
        ValidationError: If name conflicts with builtin, already exists without
            overwrite=True, or steps invalid
    """
    if not name or not name.strip():
        raise ValidationError(
            "Pipeline name is required.", user_message="Please provide a pipeline name."
        )

    _validate_pipeline_name(name)

    if name in BUILTIN_PIPELINES:
        raise ValidationError(
            f"Cannot overwrite builtin pipeline '{name}'.",
            user_message=f"'{name}' is a builtin pipeline. Choose a different name.",
        )

    _validate_pipeline_steps(steps)

    filepath = _get_pipelines_dir() / f"{name}.yaml"
    if filepath.exists() and not overwrite:
        raise ValidationError(
            f"Pipeline '{name}' already exists.",
            user_message=(
                f"Pipeline '{name}' already exists. Pass overwrite=True (or --overwrite) "
                "to replace it."
            ),
        )

    pipeline_def = {
        "name": name,
        "description": description,
        "steps": steps,
    }

    filepath.write_text(yaml.dump(pipeline_def, default_flow_style=False), encoding="utf-8")

    return {
        "name": name,
        "description": description,
        "steps_count": len(steps),
        "source": "user",
    }
