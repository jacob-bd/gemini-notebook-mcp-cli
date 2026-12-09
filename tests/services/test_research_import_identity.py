"""Fail-closed manual source imports must never retarget a research task."""

from unittest.mock import MagicMock

import pytest

from notebooklm_tools.services import research
from notebooklm_tools.services.errors import ServiceError, ValidationError


@pytest.fixture(autouse=True)
def isolated_import_claim_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTEBOOKLM_MCP_CLI_PATH", str(tmp_path / "synthetic-storage"))


def _client(status="completed", returned_id="requested-task", sources=None):
    client = MagicMock()
    client._profile_name = "synthetic-profile"
    client._is_env_auth = False
    client.poll_research.return_value = {
        "status": status,
        "task_id": returned_id,
        "sources": sources
        if sources is not None
        else [{"title": "synthetic", "url": "https://example.org/synthetic", "result_type": 1}],
        "report": "",
    }
    client.import_research_sources.return_value = [{"id": "synthetic-source", "title": "synthetic"}]
    return client


def test_manual_import_dispatches_only_exact_requested_id():
    client = _client()
    result = research.import_research(client, "notebook-1", "requested-task")

    assert result["imported_count"] == 1
    assert client.poll_research.call_args.kwargs["target_task_id"] == "requested-task"
    assert client.import_research_sources.call_args.kwargs["task_id"] == "requested-task"


@pytest.mark.parametrize("status", ["in_progress", "no_research", "unknown", "failed"])
def test_incomplete_or_unknown_task_never_imports(status):
    client = _client(status=status)

    with pytest.raises(ServiceError):
        research.import_research(client, "notebook-1", "requested-task")

    client.import_research_sources.assert_not_called()


@pytest.mark.parametrize("returned_id", ["other-task", "", " requested-task", "requested-task "])
def test_mismatched_provider_identity_never_imports(returned_id):
    client = _client(returned_id=returned_id)

    with pytest.raises(ServiceError, match="identity mismatch"):
        research.import_research(client, "notebook-1", "requested-task")

    client.import_research_sources.assert_not_called()


@pytest.mark.parametrize("task_id", ["", " ", " task", "task ", "\ttask"])
def test_invalid_original_task_id_fails_before_provider_call(task_id):
    client = _client()

    with pytest.raises(ValidationError):
        research.import_research(client, "notebook-1", task_id)

    client.poll_research.assert_not_called()
    client.import_research_sources.assert_not_called()


def test_missing_returned_task_id_never_authorizes_import():
    """Missing task identity cannot establish provenance for a write."""
    client = _client(returned_id=None)

    with pytest.raises(ServiceError, match="identity mismatch"):
        research.import_research(client, "notebook-1", "requested-task")

    client.import_research_sources.assert_not_called()


def test_non_dict_poll_response_cannot_trigger_provider_mutation():
    client = _client()
    client.poll_research.return_value = ["unexpected", "data"]

    with pytest.raises(ServiceError):
        research.import_research(client, "notebook-1", "requested-task")

    client.import_research_sources.assert_not_called()
