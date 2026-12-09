"""Research status CLI bounds elapsed time and prevents zero-interval polling."""

import re
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from notebooklm_tools.cli.commands import research


@pytest.mark.parametrize(
    "arguments,expected",
    [
        (["--poll-interval", "0"], "--poll-interval"),
        (["--poll-interval", "-3"], "--poll-interval"),
        (["--max-wait", "-1"], "--max-wait"),
    ],
)
def test_invalid_status_poll_options_rejected_before_client(arguments, expected):
    with (
        patch.object(research, "get_alias_manager") as aliases,
        patch.object(research, "get_client") as client,
    ):
        result = CliRunner().invoke(research.app, ["status", "book", *arguments], color=True)
    assert result.exit_code != 0
    message = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    assert "Invalid value" in message
    assert expected in message
    aliases.assert_not_called()
    client.assert_not_called()


def test_wait_clamped_to_remaining_deadline():
    clock = {"elapsed": 0.0}
    sleeps = []

    def monotonic():
        return 100.0 + clock["elapsed"]

    def sleep(seconds):
        sleeps.append(seconds)
        clock["elapsed"] += seconds

    aliases = MagicMock()
    aliases.resolve.return_value = "notebook-uuid"
    client = MagicMock()
    client.__enter__.return_value = client
    status = {
        "status": "in_progress",
        "task_id": "task-1",
        "sources": [],
        "sources_found": 0,
        "report": "",
    }
    with (
        patch.object(research, "get_alias_manager", return_value=aliases),
        patch.object(research, "get_client", return_value=client),
        patch.object(research.research_service, "poll_research", return_value=status) as poll,
        patch("time.monotonic", side_effect=monotonic),
        patch("time.sleep", side_effect=sleep),
    ):
        result = CliRunner().invoke(
            research.app,
            ["status", "book", "--poll-interval", "30", "--max-wait", "1"],
        )

    assert result.exit_code == 0, result.output
    assert poll.call_count == 2
    assert sleeps == [pytest.approx(1.0)]
    assert clock["elapsed"] <= 1.0


def test_zero_max_wait_remains_a_single_check():
    aliases = MagicMock()
    aliases.resolve.return_value = "notebook-uuid"
    client = MagicMock()
    client.__enter__.return_value = client
    status = {"status": "in_progress", "task_id": "task-1", "sources": [], "report": ""}

    with (
        patch.object(research, "get_alias_manager", return_value=aliases),
        patch.object(research, "get_client", return_value=client),
        patch.object(research.research_service, "poll_research", return_value=status) as poll,
        patch("time.sleep") as sleep,
    ):
        result = CliRunner().invoke(research.app, ["status", "book", "--max-wait", "0"])

    assert result.exit_code == 0, result.output
    poll.assert_called_once()
    sleep.assert_not_called()
