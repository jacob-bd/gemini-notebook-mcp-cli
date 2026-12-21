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
        result = sharing.notebook_share_invite("nb-1", "person@example.com", confirm=True)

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
        public_res = sharing.notebook_share_public(
            "nb-1", is_public=True, artifact_id="art-1", confirm=True
        )
        invite_res = sharing.notebook_share_invite(
            "nb-1", "a@example.com", artifact_id="art-1", confirm=True
        )
        batch_res = sharing.notebook_share_batch(
            "nb-1", [{"email": "a@example.com"}], confirm=True, artifact_id="art-1"
        )

    assert status_res["artifact_url"].endswith("/artifact/art-1")
    assert public_res["artifact_url"].endswith("/artifact/art-1")
    assert invite_res["artifact_url"].endswith("/artifact/art-1")
    assert batch_res["artifact_url"].endswith("/artifact/art-1")
    get_status.assert_called_once_with(mock_client, "nb-1", artifact_id="art-1")
    set_public.assert_called_once_with(mock_client, "nb-1", True, artifact_id="art-1", confirm=True)
    invite.assert_called_once_with(
        mock_client, "nb-1", "a@example.com", "viewer", artifact_id="art-1", confirm=True
    )
    batch.assert_called_once_with(
        mock_client,
        "nb-1",
        [{"email": "a@example.com", "role": "viewer"}],
        artifact_id="art-1",
        confirm=True,
    )


def test_notebook_share_public_requires_confirm_by_default():
    with (
        patch.object(sharing, "get_client") as mock_get_client,
        patch.object(sharing.sharing_service, "set_public_access") as mock_set_public,
    ):
        default_res = sharing.notebook_share_public("nb-1")
        explicit_res = sharing.notebook_share_public(
            "nb-1", is_public=True, artifact_id=" art-1 ", confirm=False
        )

    assert default_res["status"] == "confirmation_required"
    assert default_res["notebook_id"] == "nb-1"
    assert default_res["is_public"] is True
    assert "artifact_id" not in default_res
    assert "confirm=True" in default_res["message"]
    assert "warning" in default_res

    assert explicit_res["status"] == "confirmation_required"
    assert explicit_res["notebook_id"] == "nb-1"
    assert explicit_res["is_public"] is True
    assert explicit_res["artifact_id"] == "art-1"

    mock_get_client.assert_not_called()
    mock_set_public.assert_not_called()


def test_notebook_share_public_disable_skips_confirm():
    mock_client = MagicMock()
    with (
        patch.object(sharing, "get_client", return_value=mock_client),
        patch.object(
            sharing.sharing_service,
            "set_public_access",
            return_value={
                "notebook_id": "nb-1",
                "is_public": False,
                "public_link": None,
                "message": "Public link access disabled.",
            },
        ) as mock_set_public,
    ):
        res = sharing.notebook_share_public("nb-1", is_public=False)

    assert res["status"] == "success"
    assert res["is_public"] is False
    mock_set_public.assert_called_once_with(
        mock_client, "nb-1", False, artifact_id=None, confirm=False
    )


def test_notebook_share_invite_requires_confirm_and_validates_first():
    with (
        patch.object(sharing, "get_client") as mock_get_client,
        patch.object(sharing.sharing_service, "invite_collaborator") as mock_invite,
    ):
        preview = sharing.notebook_share_invite(
            "nb-1", "  alice@example.com  ", role="EDITOR", artifact_id="art-9"
        )
        bad_role = sharing.notebook_share_invite(
            "nb-1", "alice@example.com", role="owner", confirm=False
        )
        blank_email = sharing.notebook_share_invite("nb-1", "   ", role="viewer", confirm=False)

    assert preview["status"] == "confirmation_required"
    assert preview["notebook_id"] == "nb-1"
    assert preview["email"] == "alice@example.com"
    assert preview["role"] == "editor"
    assert preview["artifact_id"] == "art-9"
    assert "warning" in preview
    assert "confirm=True" in preview["message"]

    assert bad_role["status"] == "error"
    assert "viewer" in bad_role["error"].lower()
    assert blank_email["status"] == "error"

    mock_get_client.assert_not_called()
    mock_invite.assert_not_called()


def test_notebook_share_batch_requires_confirm_and_validates_first():
    with (
        patch.object(sharing, "get_client") as mock_get_client,
        patch.object(sharing.sharing_service, "invite_collaborators_bulk") as mock_bulk,
    ):
        preview = sharing.notebook_share_batch(
            "nb-1",
            [{"email": " alice@example.com "}, {"email": "bob@example.com", "role": "EDITOR"}],
            confirm=False,
            artifact_id=" art-2 ",
        )
        empty = sharing.notebook_share_batch("nb-1", [], confirm=False)
        bad_role = sharing.notebook_share_batch(
            "nb-1", [{"email": "alice@example.com", "role": "admin"}], confirm=False
        )
        bad_entry = sharing.notebook_share_batch("nb-1", ["alice@example.com"], confirm=False)

    assert preview["status"] == "confirmation_required"
    assert preview["notebook_id"] == "nb-1"
    assert preview["artifact_id"] == "art-2"
    assert preview["recipients"] == [
        {"email": "alice@example.com", "role": "viewer"},
        {"email": "bob@example.com", "role": "editor"},
    ]
    assert "confirm=True" in preview["message"]

    assert empty["status"] == "error"
    assert bad_role["status"] == "error"
    assert bad_entry["status"] == "error"

    mock_get_client.assert_not_called()
    mock_bulk.assert_not_called()
