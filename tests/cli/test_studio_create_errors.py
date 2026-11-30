"""Tests for how studio create commands print service results and errors."""

from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from notebooklm_tools.cli.commands import studio
from notebooklm_tools.services.errors import ServiceError


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def mock_client():
    client = MagicMock()
    client.__enter__ = lambda s: s
    client.__exit__ = MagicMock(return_value=False)
    return client


def _identity_alias():
    manager = MagicMock()
    manager.resolve.side_effect = lambda value: value
    return manager


def _invoke_data_table_create(runner, mock_client, error):
    with (
        patch(
            "notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=_identity_alias()
        ),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=mock_client),
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.create_artifact",
            side_effect=error,
        ),
    ):
        return runner.invoke(
            studio.data_table_app,
            ["nb-1", "one row per item", "--confirm"],
        )


def test_create_prints_service_error_hint(runner, mock_client):
    error = ServiceError(
        "Failed to create data_table: Google API error code 3",
        user_message="Could not create data table.",
        hint="Ask for an Excel file in the notebook chat instead.",
    )
    result = _invoke_data_table_create(runner, mock_client, error)

    assert result.exit_code == 1
    assert "Could not create data table." in result.output
    assert "Hint:" in result.output
    assert "Excel file in the notebook chat" in result.output


def test_create_without_hint_keeps_rejected_fallback(runner, mock_client):
    error = ServiceError(
        "data_table creation rejected by API",
        user_message="Data table creation was rejected.",
    )
    result = _invoke_data_table_create(runner, mock_client, error)

    assert result.exit_code == 1
    assert "Hint:" not in result.output
    assert "Try again later" in result.output


def test_completed_create_prints_service_message(runner, mock_client):
    service_result = {
        "artifact_type": "data_table",
        "artifact_id": "xlsx-1",
        "status": "completed",
        "message": "Data table created as an Excel file (Topics.xlsx) through the notebook chat.",
    }
    with (
        patch(
            "notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=_identity_alias()
        ),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=mock_client),
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.create_artifact",
            return_value=service_result,
        ),
    ):
        result = runner.invoke(
            studio.data_table_app,
            ["nb-1", "one row per item", "--confirm"],
        )

    assert result.exit_code == 0, result.output
    assert "Excel file (Topics.xlsx)" in result.output
    assert "generation started" not in result.output
    assert "xlsx-1" in result.output
