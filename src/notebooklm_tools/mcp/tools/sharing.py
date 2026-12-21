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
    confirm: bool = False,
) -> ResultDict:
    """Enable or disable public link access (optionally returning a direct artifact link).

    Enabling public link access (is_public=True) requires confirm=True after explicit
    user approval because anyone with the link can view the notebook and all its sources.
    Disabling public access (is_public=False) takes effect immediately without confirmation.

    Args:
        notebook_id: Notebook UUID
        is_public: True to enable public link, False to disable (default: True)
        artifact_id: Optional Studio artifact UUID. When provided with is_public=True,
            returns the direct share link (``artifact_url``) for that artifact alongside
            the notebook ``public_link``. Note: only people who can view the notebook
            can view the shared artifact.
        confirm: Must be True after user approval when enabling public access (is_public=True)

    Returns: public_link if enabled, None if disabled (plus artifact_url when artifact_id is set)
    """
    if is_public and not confirm:
        clean_aid = artifact_id.strip() if isinstance(artifact_id, str) else ""
        preview: ResultDict = {
            "status": "confirmation_required",
            "notebook_id": notebook_id,
            "is_public": True,
            "warning": "Anyone with the link will be able to view this notebook and all of its sources.",
            "message": (
                f"About to enable public link access for notebook {notebook_id}. "
                "Ask the user to confirm before setting confirm=True."
            ),
        }
        if clean_aid:
            preview["artifact_id"] = clean_aid
        return preview
    try:
        client = get_client()
        result = sharing_service.set_public_access(
            client,
            notebook_id,
            is_public,
            artifact_id=artifact_id,
            confirm=bool(confirm),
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
    confirm: bool = False,
) -> ResultDict:
    """Invite a collaborator by email (optionally returning a direct artifact share link).

    Requires confirm=True after explicit user approval because inviting a collaborator
    grants access to the notebook and its sources.

    Args:
        notebook_id: Notebook UUID
        email: Email address to invite
        role: "viewer" or "editor" (default: viewer)
        artifact_id: Optional Studio artifact UUID to include its direct share URL
            (``artifact_url``) for sending to the invited collaborator.
        confirm: Must be True after user approval

    Returns: success status (plus artifact_url when artifact_id is provided)
    """
    try:
        clean_email, clean_role = sharing_service.validate_invite_params(email, role)
        if not confirm:
            clean_aid = artifact_id.strip() if isinstance(artifact_id, str) else ""
            preview: ResultDict = {
                "status": "confirmation_required",
                "notebook_id": notebook_id,
                "email": clean_email,
                "role": clean_role,
                "warning": (
                    f"This will grant {clean_email} {clean_role} access to notebook {notebook_id}."
                ),
                "message": (
                    f"About to invite {clean_email} as {clean_role} on notebook {notebook_id}. "
                    "Ask the user to confirm before setting confirm=True."
                ),
            }
            if clean_aid:
                preview["artifact_id"] = clean_aid
            return preview
        client = get_client()
        result = sharing_service.invite_collaborator(
            client,
            notebook_id,
            clean_email,
            clean_role,
            artifact_id=artifact_id,
            confirm=True,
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

    Requires confirm=True after explicit user approval because inviting collaborators
    grants access to the notebook and its sources.

    Args:
        notebook_id: Notebook UUID
        recipients: List of dicts, each with 'email' (str) and optional 'role' (str).
                    Role defaults to 'viewer'. Example: [{"email": "a@b.com", "role": "editor"}]
        confirm: Must be True after user approval
        artifact_id: Optional Studio artifact UUID to include its direct share URL
            (``artifact_url``) in the response.

    Returns: invited_count, recipients list, and message (plus artifact_url when artifact_id is set)
    """
    try:
        cleaned_recipients = sharing_service.validate_bulk_recipients(recipients)
        if not confirm:
            clean_aid = artifact_id.strip() if isinstance(artifact_id, str) else ""
            preview: ResultDict = {
                "status": "confirmation_required",
                "notebook_id": notebook_id,
                "message": (
                    f"About to invite {len(cleaned_recipients)} collaborators to notebook "
                    f"{notebook_id}. Ask the user to confirm before setting confirm=True."
                ),
                "recipients": cleaned_recipients,
            }
            if clean_aid:
                preview["artifact_id"] = clean_aid
            return preview
        client = get_client()
        result = sharing_service.invite_collaborators_bulk(
            client,
            notebook_id,
            cleaned_recipients,
            artifact_id=artifact_id,
            confirm=True,
        )
        return {"status": "success", **result}
    except ServiceError as e:
        return service_error_result(e)
    except Exception as e:
        return error_result(str(e))
