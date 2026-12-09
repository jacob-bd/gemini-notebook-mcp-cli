"""CLI must not recommend a blind import retry after an uncertain import."""

from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console
from typer.testing import CliRunner

from notebooklm_tools.cli.commands import research as research_cli


@pytest.mark.parametrize(
    ("import_state", "expected", "prohibited"),
    [
        ("confirmed", "already confirmed", "nlm research import"),
        ("unconfirmed", "Reconcile existing notebook sources", "nlm research import"),
        ("guard_unavailable", "Reconcile existing notebook sources", "nlm research import"),
        ("not_requested", "nlm research import", "already confirmed"),
    ],
)
def test_cli_research_status_import_guidance(monkeypatch, import_state, expected, prohibited):
    console = Console(record=True, width=140)
    monkeypatch.setattr(research_cli, "console", console)
    status = {
        "status": "completed",
        "notebook_id": "synthetic-nb",
        "task_id": "synthetic-task",
        "sources_found": 0,
        "sources": [],
        "report": "",
        "import_state": import_state,
    }
    research_cli._display_research_status(status, compact=True)
    output = console.export_text()
    assert expected in output
    assert prohibited not in output


@pytest.mark.parametrize(
    ("import_state", "expected_exit"),
    [("confirmed", 0), ("unconfirmed", 1), ("guard_unavailable", 1)],
)
def test_start_auto_import_uses_one_shot_status_not_manual_import(import_state, expected_exit):
    """Starting research must never bypass the guarded service import path."""
    alias = MagicMock()
    alias.resolve.return_value = "synthetic-nb"
    client = MagicMock()
    client.__enter__.return_value = client
    client.poll_research.return_value = None
    state = {
        "status": "completed",
        "notebook_id": "synthetic-nb",
        "task_id": "provider-renamed-task",
        "sources_found": 0,
        "sources": [],
        "report": "",
        "import_state": import_state,
    }
    with (
        patch.object(research_cli, "get_alias_manager", return_value=alias),
        patch.object(research_cli, "get_client", return_value=client),
        patch.object(
            research_cli.research_service,
            "start_research",
            return_value={"task_id": "original-task-id"},
        ),
        patch.object(research_cli.research_service, "poll_research", return_value=state) as poll,
        patch.object(research_cli.research_service, "import_research") as manual_import,
    ):
        result = CliRunner().invoke(
            research_cli.app,
            [
                "start",
                "synthetic query",
                "--notebook-id",
                "synthetic-nb",
                "--force",
                "--auto-import",
            ],
        )
    assert result.exit_code == expected_exit, result.output
    manual_import.assert_not_called()
    poll.assert_called_once()
    assert poll.call_args.kwargs["task_id"] == "original-task-id"
    assert poll.call_args.kwargs["auto_import"] is True


def test_research_status_enforces_monotonic_deadline_and_clamps_sleep(monkeypatch):
    """Polling must not sleep past --max-wait and must account for RPC latency."""
    clock = {"now": 100.0}
    sleeps: list[float] = []

    def fake_monotonic():
        return clock["now"]

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock["now"] += seconds

    alias = MagicMock()
    alias.resolve.side_effect = lambda v: "resolved-nb" if v == "my-nb" else v
    client = MagicMock()
    client.__enter__.return_value = client

    def fake_poll(*args, **kwargs):
        clock["now"] += 2.0  # Simulate 2s RPC call
        return {
            "status": "in_progress",
            "notebook_id": "resolved-nb",
            "task_id": "literal-task",
            "sources_found": 0,
            "sources": [],
            "report": "",
        }

    monkeypatch.setattr("time.monotonic", fake_monotonic)
    monkeypatch.setattr("time.sleep", fake_sleep)

    with (
        patch.object(research_cli, "get_alias_manager", return_value=alias),
        patch.object(research_cli, "get_client", return_value=client),
        patch.object(research_cli.research_service, "poll_research", side_effect=fake_poll) as poll,
    ):
        result = CliRunner().invoke(
            research_cli.app,
            [
                "status",
                "my-nb",
                "--task-id",
                "literal-task",
                "--max-wait",
                "5",
                "--poll-interval",
                "10",
            ],
        )

    assert result.exit_code == 0, result.output
    # Poll 1 at t=100 -> finishes at t=102, remaining=3 -> clamped sleep(3) -> t=105
    # Poll 2 at t=105 -> finishes at t=107, remaining=-2 -> exits without sleeping again
    assert sleeps == [3.0]
    assert poll.call_count == 2
    # Only notebook_id is alias-resolved, not task_id
    alias.resolve.assert_called_once_with("my-nb")


@pytest.mark.parametrize("terminal_status", ["no_research", "failed", "completed"])
def test_research_status_exits_immediately_on_non_in_progress_status(monkeypatch, terminal_status):
    """Non-in_progress status must exit the loop immediately without sleeping."""
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))

    alias = MagicMock()
    alias.resolve.return_value = "nb-1"
    client = MagicMock()
    client.__enter__.return_value = client

    with (
        patch.object(research_cli, "get_alias_manager", return_value=alias),
        patch.object(research_cli, "get_client", return_value=client),
        patch.object(
            research_cli.research_service,
            "poll_research",
            return_value={
                "status": terminal_status,
                "notebook_id": "nb-1",
                "task_id": None,
                "sources_found": 0,
                "sources": [],
                "report": "",
            },
        ) as poll,
    ):
        result = CliRunner().invoke(
            research_cli.app,
            ["status", "nb-1", "--max-wait", "300", "--poll-interval", "30"],
        )

    assert result.exit_code == 0, result.output
    assert poll.call_count == 1
    assert sleeps == []


@pytest.mark.parametrize(
    "args",
    [
        ["research", "status", "nb-1", "--poll-interval", "0"],
        ["research", "status", "nb-1", "--max-wait", "-1"],
        ["status", "research", "nb-1", "--poll-interval", "0"],
        ["status", "research", "nb-1", "--max-wait", "-1"],
        ["research", "status", "nb-1", "--task-id", "   "],
    ],
)
def test_research_status_rejects_invalid_bounds_and_blank_task_id(args):
    from notebooklm_tools.cli.main import app as main_app

    result = CliRunner().invoke(main_app, args)
    assert result.exit_code != 0
