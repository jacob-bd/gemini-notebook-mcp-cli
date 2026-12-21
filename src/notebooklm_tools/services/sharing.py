"""Sharing service — shared business logic for notebook sharing and collaboration."""

from ..core.client import NotebookLMClient
from ..core.data_types import Collaborator, ShareStatus
from ..core.errors import RPCError
from ._compat import TypedDict
from .errors import ServiceError, ValidationError
from .notebooks import notebook_url

_ARTIFACT_ACCESS_NOTE = "Only people who can view this notebook can open the shared artifact link."


def artifact_share_url(client: NotebookLMClient, notebook_id: str, artifact_id: str) -> str:
    """Build the direct shareable URL for a studio artifact within a notebook."""
    return f"{notebook_url(client, notebook_id)}/artifact/{artifact_id}"


class CollaboratorInfo(TypedDict):
    """Collaborator details."""

    email: str
    role: str
    is_pending: bool
    display_name: str | None


class ShareStatusResult(TypedDict, total=False):
    """Result of a share status check."""

    notebook_id: str
    is_public: bool
    access_level: str
    public_link: str | None
    collaborators: list[CollaboratorInfo]
    collaborator_count: int
    artifact_id: str
    artifact_url: str | None
    artifact_access_note: str


class PublicAccessResult(TypedDict, total=False):
    """Result of a public access change."""

    notebook_id: str
    is_public: bool
    public_link: str | None
    message: str
    artifact_id: str
    artifact_url: str | None
    artifact_access_note: str


class InviteResult(TypedDict, total=False):
    """Result of a collaborator invitation."""

    notebook_id: str
    email: str
    role: str
    message: str
    artifact_id: str
    artifact_url: str
    artifact_access_note: str


class RecipientInfo(TypedDict):
    """Individual recipient in a bulk invite."""

    email: str
    role: str


class BulkInviteResult(TypedDict, total=False):
    """Result of a bulk collaborator invitation."""

    notebook_id: str
    invited_count: int
    recipients: list[RecipientInfo]
    message: str
    artifact_id: str
    artifact_url: str
    artifact_access_note: str


def _collaborator_to_dict(c: Collaborator) -> CollaboratorInfo:
    """Convert a Collaborator dataclass to a dict."""
    return {
        "email": c.email,
        "role": c.role,
        "is_pending": c.is_pending,
        "display_name": c.display_name,
    }


def _invitation_rpc_error(error: RPCError, *, bulk: bool) -> ServiceError:
    if error.error_code == 7:
        return ServiceError(
            f"Google denied {'bulk ' if bulk else ''}invitation: {error}",
            user_message="Google denied the invitation (permission denied).",
            hint=(
                "The cause may be notebook ownership, account or domain sharing restrictions, "
                "or recipient eligibility. Check the notebook's sharing settings and the "
                "recipient address; Google did not identify the specific restriction."
            ),
            category="permission_denied",
            provider_code=7,
            retryable=False,
            suggested_action="review_sharing_settings",
        )
    return ServiceError(f"Failed to invite {'collaborators' if bulk else 'collaborator'}: {error}")


def get_share_status(
    client: NotebookLMClient,
    notebook_id: str,
    *,
    artifact_id: str | None = None,
) -> ShareStatusResult:
    """Get sharing status and collaborators for a notebook (and optional artifact link).

    Args:
        client: Authenticated NotebookLM client
        notebook_id: Notebook UUID
        artifact_id: Optional studio artifact UUID to include its direct share URL

    Returns:
        ShareStatusResult with collaborators and access info

    Raises:
        ServiceError: If the API call fails
    """
    try:
        status: ShareStatus = client.get_share_status(notebook_id)
        collaborators = [_collaborator_to_dict(c) for c in status.collaborators]
        result: ShareStatusResult = {
            "notebook_id": notebook_id,
            "is_public": status.is_public,
            "access_level": status.access_level,
            "public_link": status.public_link,
            "collaborators": collaborators,
            "collaborator_count": len(collaborators),
        }
        clean_aid = artifact_id.strip() if isinstance(artifact_id, str) else ""
        if clean_aid:
            result["artifact_id"] = clean_aid
            result["artifact_url"] = artifact_share_url(client, notebook_id, clean_aid)
            result["artifact_access_note"] = _ARTIFACT_ACCESS_NOTE
        return result
    except Exception as e:
        raise ServiceError(f"Failed to get share status: {e}") from e


def validate_invite_params(email: str, role: str = "viewer") -> tuple[str, str]:
    """Validate and normalize single collaborator invitation parameters.

    Returns:
        Tuple of ``(clean_email, clean_role)``.

    Raises:
        ValidationError: If email is empty or role is not ``viewer``/``editor``.
    """
    clean_email = email.strip() if isinstance(email, str) else ""
    if not clean_email:
        raise ValidationError(
            "Empty email address.",
            user_message="Email address must not be empty.",
        )
    clean_role = role.strip().lower() if isinstance(role, str) else ""
    if clean_role not in ("viewer", "editor"):
        raise ValidationError(
            f"Invalid role '{role}'. Must be 'viewer' or 'editor'.",
            user_message=f"Role must be 'viewer' or 'editor' (got '{role}')",
        )
    return clean_email, clean_role


def validate_bulk_recipients(recipients: list[dict]) -> list[RecipientInfo]:
    """Validate and normalize bulk collaborator recipient entries.

    Raises:
        ValidationError: If recipients list is empty, an entry is invalid,
            an email is empty, or a role is not ``viewer``/``editor``.
    """
    if not recipients:
        raise ValidationError(
            "Recipients list is empty.",
            user_message="You must provide at least one email address.",
        )

    cleaned_recipients: list[RecipientInfo] = []
    for recipient in recipients:
        if not isinstance(recipient, dict):
            raise ValidationError(
                "Invalid recipient entry; expected a dict with 'email'.",
                user_message="Each recipient must be an object with an 'email' field.",
            )
        raw_email = recipient.get("email", "")
        email = raw_email.strip() if isinstance(raw_email, str) else ""
        if not email:
            raise ValidationError(
                "Empty email in recipients list.",
                user_message="Each recipient must have a non-empty email address.",
            )
        raw_role = recipient.get("role", "viewer")
        role = raw_role.strip().lower() if isinstance(raw_role, str) else ""
        if role not in ("viewer", "editor"):
            raise ValidationError(
                f"Invalid role '{raw_role}' for {email}. Must be 'viewer' or 'editor'.",
                user_message=f"Role must be 'viewer' or 'editor' (got '{raw_role}' for {email})",
            )
        cleaned_recipients.append({"email": email, "role": role})
    return cleaned_recipients


def set_public_access(
    client: NotebookLMClient,
    notebook_id: str,
    is_public: bool,
    *,
    artifact_id: str | None = None,
    confirm: bool = False,
) -> PublicAccessResult:
    """Enable or disable public link access (optionally returning a direct artifact link).

    Args:
        client: Authenticated NotebookLM client
        notebook_id: Notebook UUID
        is_public: True to enable, False to disable
        artifact_id: Optional studio artifact UUID to return its direct share URL
        confirm: Must be True when enabling public access (is_public=True).
            Disabling public access (is_public=False) does not require confirmation.

    Returns:
        PublicAccessResult with link info

    Raises:
        ValidationError: If is_public=True and confirm is not True
        ServiceError: If the API call fails
    """
    if is_public and not confirm:
        raise ValidationError(
            "Enabling public access requires confirm=True.",
            user_message="Enabling public link access requires explicit confirmation (confirm=True).",
        )

    try:
        result = client.set_public_access(notebook_id, is_public)
        clean_aid = artifact_id.strip() if isinstance(artifact_id, str) else ""
        if is_public:
            payload: PublicAccessResult = {
                "notebook_id": notebook_id,
                "is_public": True,
                "public_link": result,
                "message": "Public link access enabled.",
            }
            if clean_aid:
                payload["artifact_id"] = clean_aid
                payload["artifact_url"] = artifact_share_url(client, notebook_id, clean_aid)
                payload["artifact_access_note"] = _ARTIFACT_ACCESS_NOTE
                payload["message"] = (
                    "Public link access enabled. Anyone with the link can view this notebook "
                    "and the shared artifact."
                )
            return payload
        else:
            payload = {
                "notebook_id": notebook_id,
                "is_public": False,
                "public_link": None,
                "message": "Public link access disabled.",
            }
            if clean_aid:
                payload["artifact_id"] = clean_aid
                payload["artifact_url"] = None
                payload["artifact_access_note"] = _ARTIFACT_ACCESS_NOTE
            return payload
    except Exception as e:
        raise ServiceError(f"Failed to set public access: {e}") from e


def invite_collaborator(
    client: NotebookLMClient,
    notebook_id: str,
    email: str,
    role: str = "viewer",
    *,
    artifact_id: str | None = None,
    confirm: bool = False,
) -> InviteResult:
    """Invite a collaborator by email.

    Args:
        client: Authenticated NotebookLM client
        notebook_id: Notebook UUID
        email: Email address to invite
        role: "viewer" or "editor"
        artifact_id: Optional studio artifact UUID to include its direct share URL
        confirm: Must be True after user approval

    Returns:
        InviteResult with invitation details

    Raises:
        ValidationError: If email/role is invalid or confirm is not True
        ServiceError: If invitation fails
    """
    clean_email, clean_role = validate_invite_params(email, role)

    if not confirm:
        raise ValidationError(
            "Inviting a collaborator requires confirm=True.",
            user_message="Inviting a collaborator requires explicit confirmation (confirm=True).",
        )

    try:
        result = client.add_collaborator(notebook_id, clean_email, clean_role)
        if result:
            payload: InviteResult = {
                "notebook_id": notebook_id,
                "email": clean_email,
                "role": clean_role,
                "message": f"Invited {clean_email} as {clean_role}.",
            }
            clean_aid = artifact_id.strip() if isinstance(artifact_id, str) else ""
            if clean_aid:
                payload["artifact_id"] = clean_aid
                payload["artifact_url"] = artifact_share_url(client, notebook_id, clean_aid)
                payload["artifact_access_note"] = _ARTIFACT_ACCESS_NOTE
            return payload
        raise ServiceError(
            "Invitation returned falsy result",
            user_message="Invitation may have failed — no confirmation from API.",
        )
    except ServiceError:
        raise
    except RPCError as e:
        raise _invitation_rpc_error(e, bulk=False) from e
    except Exception as e:
        raise ServiceError(f"Failed to invite collaborator: {e}") from e


def invite_collaborators_bulk(
    client: NotebookLMClient,
    notebook_id: str,
    recipients: list[dict],
    *,
    artifact_id: str | None = None,
    confirm: bool = False,
) -> BulkInviteResult:
    """Invite multiple collaborators in a single API call.

    Args:
        client: Authenticated NotebookLM client
        notebook_id: Notebook UUID
        recipients: List of dicts, each with 'email' (str) and optional 'role' (str).
                    Role defaults to 'viewer' if not specified.
        artifact_id: Optional studio artifact UUID to include its direct share URL
        confirm: Must be True after user approval

    Returns:
        BulkInviteResult with invitation summary

    Raises:
        ValidationError: If recipients list is empty, any role is invalid, or confirm is not True
        ServiceError: If the API call fails
    """
    cleaned_recipients = validate_bulk_recipients(recipients)

    if not confirm:
        raise ValidationError(
            "Bulk collaborator invitation requires confirm=True.",
            user_message="Inviting multiple collaborators requires explicit confirmation (confirm=True).",
        )

    try:
        result = client.add_collaborators_bulk(notebook_id, cleaned_recipients)
        if result:
            emails_str = ", ".join(r["email"] for r in cleaned_recipients)
            payload: BulkInviteResult = {
                "notebook_id": notebook_id,
                "invited_count": len(cleaned_recipients),
                "recipients": cleaned_recipients,
                "message": f"Invited {len(cleaned_recipients)} collaborators: {emails_str}",
            }
            clean_aid = artifact_id.strip() if isinstance(artifact_id, str) else ""
            if clean_aid:
                payload["artifact_id"] = clean_aid
                payload["artifact_url"] = artifact_share_url(client, notebook_id, clean_aid)
                payload["artifact_access_note"] = _ARTIFACT_ACCESS_NOTE
            return payload
        raise ServiceError(
            "Bulk invitation returned falsy result",
            user_message="Bulk invitation may have failed — no confirmation from API.",
        )
    except ServiceError:
        raise
    except RPCError as e:
        raise _invitation_rpc_error(e, bulk=True) from e
    except Exception as e:
        raise ServiceError(f"Failed to invite collaborators: {e}") from e
