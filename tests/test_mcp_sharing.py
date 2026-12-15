"""Agent-facing sharing errors preserve useful provider context."""

from unittest.mock import MagicMock, patch

from notebooklm_tools.mcp.tools import sharing
from notebooklm_tools.services.errors import ServiceError


def test_invite_permission_denied_has_actionable_hint_and_code():
    error = ServiceError(
        "raw Google error",
        user_message="Google denied the invitation (permission denied).",
        hint="The cause may be an account sharing restriction.",
        category="permission_denied",
        provider_code=7,
        retryable=False,
    )
    with (
        patch.object(sharing, "get_client", return_value=MagicMock()),
        patch.object(sharing.sharing_service, "invite_collaborator", side_effect=error),
    ):
        result = sharing.notebook_share_invite("nb-1", "person@example.com")

    assert result["status"] == "error"
    assert result["hint"] == error.hint
    assert result["error_details"]["provider_code"] == 7
    assert result["error_details"]["retryable"] is False


def test_sharing_tools_forward_artifact_id():
    mock_client = MagicMock()
    with (
        patch.object(sharing, "get_client", return_value=mock_client),
        patch.object(
            sharing.sharing_service,
            "get_share_status",
            return_value={
                "notebook_id": "nb-1",
                "is_public": True,
                "access_level": "public",
                "public_link": "https://notebook.google.com/notebook/nb-1",
                "collaborators": [],
                "collaborator_count": 0,
                "artifact_id": "art-1",
                "artifact_url": "https://notebook.google.com/notebook/nb-1/artifact/art-1",
            },
        ) as get_status,
        patch.object(
            sharing.sharing_service,
            "set_public_access",
            return_value={
                "notebook_id": "nb-1",
                "is_public": True,
                "public_link": "https://notebook.google.com/notebook/nb-1",
                "artifact_id": "art-1",
                "artifact_url": "https://notebook.google.com/notebook/nb-1/artifact/art-1",
                "message": "Public link access enabled.",
            },
        ) as set_public,
        patch.object(
            sharing.sharing_service,
            "invite_collaborator",
            return_value={
                "notebook_id": "nb-1",
                "email": "a@example.com",
                "role": "viewer",
                "artifact_id": "art-1",
                "artifact_url": "https://notebook.google.com/notebook/nb-1/artifact/art-1",
                "message": "Invited a@example.com as viewer.",
            },
        ) as invite,
        patch.object(
            sharing.sharing_service,
            "invite_collaborators_bulk",
            return_value={
                "notebook_id": "nb-1",
                "invited_count": 1,
                "recipients": [{"email": "a@example.com", "role": "viewer"}],
                "artifact_id": "art-1",
                "artifact_url": "https://notebook.google.com/notebook/nb-1/artifact/art-1",
                "message": "Invited 1 collaborators: a@example.com",
            },
        ) as batch,
    ):
        status_res = sharing.notebook_share_status("nb-1", artifact_id="art-1")
        public_res = sharing.notebook_share_public("nb-1", is_public=True, artifact_id="art-1")
        invite_res = sharing.notebook_share_invite("nb-1", "a@example.com", artifact_id="art-1")
        batch_res = sharing.notebook_share_batch(
            "nb-1", [{"email": "a@example.com"}], confirm=True, artifact_id="art-1"
        )

    assert status_res["artifact_url"].endswith("/artifact/art-1")
    assert public_res["artifact_url"].endswith("/artifact/art-1")
    assert invite_res["artifact_url"].endswith("/artifact/art-1")
    assert batch_res["artifact_url"].endswith("/artifact/art-1")
    get_status.assert_called_once_with(mock_client, "nb-1", artifact_id="art-1")
    set_public.assert_called_once_with(mock_client, "nb-1", True, artifact_id="art-1")
    invite.assert_called_once_with(
        mock_client, "nb-1", "a@example.com", "viewer", artifact_id="art-1"
    )
    batch.assert_called_once_with(
        mock_client, "nb-1", [{"email": "a@example.com"}], artifact_id="art-1"
    )
