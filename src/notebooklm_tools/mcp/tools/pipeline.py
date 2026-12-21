"""Pipeline tools — consolidated tool for multi-step notebook workflows."""

from ...services import pipeline as pipeline_service
from ...services.errors import ServiceError
from ._utils import ResultDict, error_result, get_client, logged_tool


@logged_tool()
def pipeline(
    action: str,
    notebook_id: str | None = None,
    pipeline_name: str | None = None,
    input_url: str = "",
    description: str = "",
    steps: list[dict] | None = None,
    confirm: bool = False,
    overwrite: bool = False,
) -> ResultDict:
    """Manage and execute multi-step notebook pipelines.

    Actions:
    - run: Execute a pipeline on a notebook (requires confirm=True if the pipeline
      includes any studio_create step)
    - list: List all available pipelines (builtin and user-defined)
    - create: Save a user-defined pipeline (pipeline_name + steps; each step is
      {"action": <tool name>, "params": {...}}). Destructive actions
      (notebook_delete) and guided-only Studio types (comic, site,
      interactive_report, Interactive reports, immersive audio) are not supported.

    Args:
        action: Operation to perform (run, list, create)
        notebook_id: Target notebook UUID (required for action=run)
        pipeline_name: Pipeline name (required for action=run, e.g. "ingest-and-podcast")
        input_url: URL variable for pipelines that need it (replaces $INPUT_URL)
        description: Pipeline description (for action=create)
        steps: Step definitions (required for action=create)
        confirm: Must be True to run pipelines that include Studio generation steps
        overwrite: Must be True to replace an existing user-defined pipeline (for action=create)
    """
    try:
        if action == "run":
            if not notebook_id:
                return {"status": "error", "error": "notebook_id is required for action=run"}
            if not pipeline_name:
                return error_result("pipeline_name is required for action=run")
            variables: dict[str, str] = {}
            if input_url:
                variables["INPUT_URL"] = input_url
            preview = pipeline_service.inspect_pipeline_confirmation(pipeline_name, variables)
            if preview["requires_confirmation"] and not confirm:
                return {
                    "status": "confirmation_required",
                    "pipeline_name": pipeline_name,
                    "notebook_id": notebook_id,
                    "studio_steps": preview["studio_steps"],
                    "message": (
                        f"Pipeline '{pipeline_name}' includes Studio generation steps. "
                        "Ask the user to confirm before setting confirm=True."
                    ),
                }
            client = get_client()
            result = pipeline_service.pipeline_run(
                client, notebook_id, pipeline_name, variables, confirm=confirm
            )
            return {"status": "success", **result}

        elif action == "list":
            pipelines = pipeline_service.pipeline_list()
            return {
                "status": "success",
                "pipelines": pipelines,
                "count": len(pipelines),
            }

        elif action == "create":
            if not pipeline_name:
                return error_result("pipeline_name is required for action=create")
            if not steps:
                return error_result("steps is required for action=create")
            result = pipeline_service.pipeline_create(
                pipeline_name, description, steps, overwrite=overwrite
            )
            return {"status": "success", **result}

        else:
            return error_result(f"Unknown action: {action}. Use: run, list, create")

    except ServiceError as e:
        return error_result(e.user_message, hint=e.hint)
    except Exception as e:
        return error_result(str(e))
