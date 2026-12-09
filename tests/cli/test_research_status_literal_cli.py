"""Research status must preserve the caller's literal provider task ID."""

from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from notebooklm_tools.cli.commands import research as research_cli


def test_status_task_id_never_resolves_through_notebook_alias():
    alias = MagicMock()
    alias.resolve.side_effect = lambda value: {
        "book-alias": "notebook-uuid",
        "chosen-task": "wrong-colliding-task",
    }.get(value, value)
    client = MagicMock()
    client.__enter__.return_value = client

    with (
        patch.object(research_cli, "get_alias_manager", return_value=alias),
        patch.object(research_cli, "get_client", return_value=client),
        patch.object(
            research_cli.research_service,
            "poll_research",
            return_value={
                "status": "completed",
                "task_id": "chosen-task",
                "sources": [],
                "sources_found": 0,
                "report": "",
            },
        ) as polling,
    ):
        result = CliRunner().invoke(
            research_cli.app,
            ["status", "book-alias", "--task-id", "chosen-task", "--max-wait", "0"],
        )

    assert result.exit_code == 0, result.output
    alias.resolve.assert_called_once_with("book-alias")
    polling.assert_called_once()
    assert polling.call_args.kwargs["task_id"] == "chosen-task"


@pytest.mark.parametrize("task_id", ["", "  ", " leading", "trailing ", "\ttask"])
def test_status_invalid_task_id_rejected_without_provider_access(task_id):
    with (
        patch.object(research_cli, "get_alias_manager") as alias,
        patch.object(research_cli, "get_client") as client,
        patch.object(research_cli.research_service, "poll_research") as polling,
    ):
        result = CliRunner().invoke(
            research_cli.app, ["status", "book-alias", "--task-id", task_id, "--max-wait", "0"]
        )

    assert result.exit_code != 0, result.output
    assert "Exact, unmodified research task ID" in result.output
    alias.assert_not_called()
    client.assert_not_called()
    polling.assert_not_called()
