"""Sharing tools - Notebook sharing and collaboration."""

from ...services import ServiceError
from ...services import sharing as sharing_service
from ._utils import ResultDict, error_result, get_client, logged_tool, service_error_result


@logged_tool()
def notebook_share_status(
    notebook_id: str,
    artifact_id: str | None = None,
) -> ResultDict:
    """Get current sharing settings, collaborators, and optional direct artifact share URL.

    Args:
        notebook_id: Notebook UUID
        artifact_id: Optional Studio artifact UUID (e.g. an Audio Overview). When provided,
            also returns the direct artifact share link (``artifact_url``). Note: only people
            who can view the notebook can view the shared artifact.

    Returns: is_public, access_level, collaborators list, public_link if public, and
        artifact_url + artifact_access_note when artifact_id is provided
    """
    try:
        client = get_client()
        result = sharing_service.get_share_status(client, notebook_id, artifact_id=artifact_id)
        return {"status": "success", **result}
    except ServiceError as e:
        return error_result(e.user_message, hint=e.hint)
    except Exception as e:
        return error_result(str(e))


@logged_tool()
def notebook_share_public(
    notebook_id: str,
    is_public: bool = True,
    artifact_id: str | None = None,
) -> ResultDict:
    """Enable or disable public link access (optionally returning a direct artifact link).

    Args:
        notebook_id: Notebook UUID
        is_public: True to enable public link, False to disable (default: True)
        artifact_id: Optional Studio artifact UUID. When provided with is_public=True,
            returns the direct share link (``artifact_url``) for that artifact alongside
            the notebook ``public_link``. Note: only people who can view the notebook
            can view the shared artifact.

    Returns: public_link if enabled, None if disabled (plus artifact_url when artifact_id is set)
    """
    try:
        client = get_client()
        result = sharing_service.set_public_access(
            client, notebook_id, is_public, artifact_id=artifact_id
        )
        return {"status": "success", **result}
    except ServiceError as e:
        return error_result(e.user_message, hint=e.hint)
    except Exception as e:
        return error_result(str(e))


@logged_tool()
def notebook_share_invite(
    notebook_id: str,
    email: str,
    role: str = "viewer",
    artifact_id: str | None = None,
) -> ResultDict:
    """Invite a collaborator by email (optionally returning a direct artifact share link).

    Args:
        notebook_id: Notebook UUID
        email: Email address to invite
        role: "viewer" or "editor" (default: viewer)
        artifact_id: Optional Studio artifact UUID to include its direct share URL
            (``artifact_url``) for sending to the invited collaborator.

    Returns: success status (plus artifact_url when artifact_id is provided)
    """
    try:
        client = get_client()
        result = sharing_service.invite_collaborator(
            client, notebook_id, email, role, artifact_id=artifact_id
        )
        return {"status": "success", **result}
    except ServiceError as e:
        return service_error_result(e)
    except Exception as e:
        return error_result(str(e))


@logged_tool()
def notebook_share_batch(
    notebook_id: str,
    recipients: list[dict[str, str]],
    confirm: bool = False,
    artifact_id: str | None = None,
) -> ResultDict:
    """Invite multiple collaborators in a single request.

    Args:
        notebook_id: Notebook UUID
        recipients: List of dicts, each with 'email' (str) and optional 'role' (str).
                    Role defaults to 'viewer'. Example: [{"email": "a@b.com", "role": "editor"}]
        confirm: Must be True after user approval
        artifact_id: Optional Studio artifact UUID to include its direct share URL
            (``artifact_url``) in the response.

    Returns: invited_count, recipients list, and message (plus artifact_url when artifact_id is set)
    """
    if not confirm:
        return {
            "status": "confirmation_required",
            "message": f"About to invite {len(recipients)} collaborators. Set confirm=True to proceed.",
            "recipients": recipients,
        }
    try:
        client = get_client()
        result = sharing_service.invite_collaborators_bulk(
            client, notebook_id, recipients, artifact_id=artifact_id
        )
        return {"status": "success", **result}
    except ServiceError as e:
        return service_error_result(e)
    except Exception as e:
        return error_result(str(e))
