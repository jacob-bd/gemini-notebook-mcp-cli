"""Every command that takes a notebook accepts an alias set with `nlm alias`."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from notebooklm_tools.cli.main import app
from notebooklm_tools.services.aliases import set_alias

NOTEBOOK_ID = "11111111-2222-3333-4444-555555555555"

runner = CliRunner()


@pytest.fixture(autouse=True)
def ai_alias(monkeypatch):
    monkeypatch.setattr("notebooklm_tools.core.alias._alias_manager", None)
    set_alias("ai", NOTEBOOK_ID, "notebook")


@pytest.mark.parametrize(
    "service, command",
    [
        ("chats.list_chat_sessions", ["chats", "list", "ai"]),
        ("chats.get_chat_session", ["chats", "get", "ai"]),
        ("chats.export_chat_session", ["chats", "export", "ai"]),
        ("chats.save_chat_to_note", ["chats", "to-note", "ai", "conv-1"]),
        ("smart_select.tag_add", ["tag", "add", "ai", "--tags", "research"]),
        ("smart_select.tag_remove", ["tag", "remove", "ai", "--tags", "research"]),
        ("pipeline.pipeline_run", ["pipeline", "run", "research", "--notebook", "ai"]),
    ],
)
def test_alias_is_resolved(service, command):
    with (
        patch("notebooklm_tools.cli.utils.get_client"),
        patch(f"notebooklm_tools.services.{service}") as call,
    ):
        runner.invoke(app, command)

    assert NOTEBOOK_ID in [*call.call_args.args, *call.call_args.kwargs.values()]


def test_chats_delete_targets_the_alias_not_a_similar_title():
    client = MagicMock()
    client.__enter__.return_value = client
    client.list_notebooks.return_value = [
        SimpleNamespace(id="other-id", title="Maintenance guide"),
        SimpleNamespace(id=NOTEBOOK_ID, title="Machine learning"),
    ]
    client.get_conversation_id.return_value = "conv-1"

    with patch("notebooklm_tools.services.chats._get_client", return_value=client):
        result = runner.invoke(app, ["chats", "delete", "ai"], input="y\n")

    assert NOTEBOOK_ID in result.stdout  # The prompt names the notebook, not the alias.
    client.delete_chat_history.assert_called_once_with(NOTEBOOK_ID, "conv-1")
