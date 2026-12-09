"""Manual research task IDs must never be resolved through notebook aliases."""

from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from notebooklm_tools.cli.commands import research as research_cli
from notebooklm_tools.cli.commands import verbs


@pytest.mark.parametrize(
    "app", [research_cli.app, verbs.research_app], ids=["noun-first", "verb-first"]
)
def test_explicit_task_id_bypasses_notebook_alias_registry(app):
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
            "import_research",
            return_value={"message": "imported", "imported_sources": []},
        ) as importer,
    ):
        result = CliRunner().invoke(app, ["import", "book-alias", "chosen-task"])

    assert result.exit_code == 0, result.output
    alias.resolve.assert_called_once_with("book-alias")
    importer.assert_called_once()
    assert importer.call_args.args[:3] == (client, "notebook-uuid", "chosen-task")
    client.poll_research.assert_not_called()


@pytest.mark.parametrize(
    "app", [research_cli.app, verbs.research_app], ids=["noun-first", "verb-first"]
)
@pytest.mark.parametrize("invalid_id", ["", " ", "  ", " leading", "trailing ", "\talpha"])
def test_bad_explicit_task_id_rejected_before_client_access(app, invalid_id):
    with (
        patch.object(research_cli, "get_alias_manager") as alias,
        patch.object(research_cli, "get_client") as client,
        patch.object(research_cli.research_service, "import_research") as importer,
    ):
        result = CliRunner().invoke(app, ["import", "book-alias", invalid_id])
    assert result.exit_code != 0, result.output
    assert "Exact, unmodified research task ID" in result.output
    alias.assert_not_called()
    client.assert_not_called()
    importer.assert_not_called()


@pytest.mark.parametrize(
    "app", [research_cli.app, verbs.research_app], ids=["noun-first", "verb-first"]
)
def test_omitted_task_id_keeps_existing_auto_detect_behavior(app):
    alias = MagicMock()
    alias.resolve.return_value = "notebook-uuid"
    client = MagicMock()
    client.__enter__.return_value = client
    client.poll_research.return_value = {"status": "completed", "task_id": "detected-task"}

    with (
        patch.object(research_cli, "get_alias_manager", return_value=alias),
        patch.object(research_cli, "get_client", return_value=client),
        patch.object(
            research_cli.research_service,
            "import_research",
            return_value={"message": "imported", "imported_sources": []},
        ) as importer,
    ):
        result = CliRunner().invoke(app, ["import", "book-alias"])

    assert result.exit_code == 0, result.output
    alias.resolve.assert_called_once_with("book-alias")
    client.poll_research.assert_called_once_with("notebook-uuid")
    assert importer.call_args.args[:3] == (client, "notebook-uuid", "detected-task")
