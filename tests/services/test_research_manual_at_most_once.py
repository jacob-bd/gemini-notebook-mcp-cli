"""Manual source-import writes are single-attempt per notebook/task and storage root.

Only synthetic clients and isolated temporary profile storage are used.
"""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import MagicMock

import pytest

from notebooklm_tools.services import _research_import_guard as guard
from notebooklm_tools.services import research
from notebooklm_tools.services.errors import ConflictError, ServiceError


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTEBOOKLM_MCP_CLI_PATH", str(tmp_path / "journal"))


def _client(profile="synthetic-profile", *, task="task-original"):
    client = MagicMock()
    client._profile_name = profile
    client._is_env_auth = False
    client.poll_research.return_value = {
        "status": "completed",
        "task_id": task,
        "sources": [
            {"title": "First", "url": "https://example.org/first", "result_type": 1},
            {"title": "Second", "url": "https://example.org/second", "result_type": 1},
        ],
        "report": "",
    }
    client.import_research_sources.return_value = [{"id": "source-one"}]
    return client


def test_first_import_succeeds_but_second_never_sends():
    client = _client()
    result = research.import_research(client, "notebook", "task-original")
    assert result["imported_count"] == 1
    with pytest.raises(ConflictError) as duplicate:
        research.import_research(client, "notebook", "task-original")
    assert duplicate.value.debug_code == "import_already_confirmed"
    assert duplicate.value.retryable is False
    client.import_research_sources.assert_called_once()


def test_unknown_provider_response_is_durable_hold_and_not_a_retry():
    client = _client()
    client.import_research_sources.side_effect = TimeoutError("private provider payload")
    with pytest.raises(ServiceError) as first:
        research.import_research(client, "notebook", "task-original")
    assert first.value.debug_code == "import_unconfirmed"
    assert first.value.retryable is False
    assert "private provider payload" not in str(first.value)
    with pytest.raises(ServiceError) as second:
        research.import_research(client, "notebook", "task-original")
    assert second.value.debug_code == "import_unconfirmed"
    client.import_research_sources.assert_called_once()


def test_empty_provider_confirmation_is_unknown_not_confirmed():
    client = _client()
    client.import_research_sources.return_value = []
    with pytest.raises(ServiceError) as first:
        research.import_research(client, "notebook", "task-original")
    assert first.value.debug_code == "import_unconfirmed"
    with pytest.raises(ServiceError) as second:
        research.import_research(client, "notebook", "task-original")
    assert second.value.debug_code == "import_unconfirmed"
    client.import_research_sources.assert_called_once()


def test_cross_profile_aliases_conservatively_share_a_claim():
    first = _client("profile-one")
    second = _client("renamed-profile")
    assert research.import_research(first, "notebook", "task-original")["imported_count"] == 1
    with pytest.raises(ConflictError):
        research.import_research(second, "notebook", "task-original")
    first.import_research_sources.assert_called_once()
    second.import_research_sources.assert_not_called()


def test_second_subset_of_same_task_requires_reconciliation():
    client = _client()
    assert (
        research.import_research(client, "notebook", "task-original", source_indices=[0])[
            "imported_count"
        ]
        == 1
    )
    with pytest.raises(ConflictError):
        research.import_research(client, "notebook", "task-original", source_indices=[1])
    client.import_research_sources.assert_called_once()
    assert client.import_research_sources.call_args.kwargs["sources"][0]["title"] == "First"


def test_manual_then_auto_does_not_send_again():
    client = _client()
    research.import_research(client, "notebook", "task-original")
    result = research.poll_research(client, "notebook", task_id="task-original", auto_import=True)
    assert result["import_state"] == "confirmed"
    client.import_research_sources.assert_called_once()


def test_auto_then_manual_does_not_send_again():
    client = _client()
    result = research.poll_research(client, "notebook", task_id="task-original", auto_import=True)
    assert result["import_state"] == "confirmed"
    with pytest.raises(ConflictError):
        research.import_research(client, "notebook", "task-original")
    client.import_research_sources.assert_called_once()


@pytest.mark.parametrize("profile,env_auth", [(None, True), (None, False), ("", False)])
def test_unbound_or_env_only_credentials_fail_before_any_import(profile, env_auth):
    client = _client()
    client._profile_name = profile
    client._is_env_auth = env_auth
    with pytest.raises(ServiceError) as error:
        research.import_research(client, "notebook", "task-original")
    assert error.value.debug_code == "import_guard_unavailable"
    client.import_research_sources.assert_not_called()


def test_legacy_confirmed_receipt_prevents_new_manual_send():
    client = _client()
    path = guard._claim_path(client, "notebook", "task-original")
    legacy_key = json.dumps(
        [client._profile_name, "notebook", "task-original"], separators=(",", ":")
    )
    legacy_path = path.parent / (hashlib.sha256(legacy_key.encode()).hexdigest() + ".json")
    legacy_path.write_text('{"state": "confirmed"}', encoding="utf-8")
    legacy_path.chmod(0o600)
    with pytest.raises(ConflictError):
        research.import_research(client, "notebook", "task-original")
    client.import_research_sources.assert_not_called()


def test_legacy_unconfirmed_receipt_prevents_new_manual_send():
    client = _client()
    path = guard._claim_path(client, "notebook", "task-original")
    legacy_key = json.dumps(
        [client._profile_name, "notebook", "task-original"], separators=(",", ":")
    )
    legacy_path = path.parent / (hashlib.sha256(legacy_key.encode()).hexdigest() + ".json")
    legacy_path.write_text('{"state": "pending"}', encoding="utf-8")
    with pytest.raises(ServiceError) as error:
        research.import_research(client, "notebook", "task-original")
    assert error.value.debug_code == "import_unconfirmed"
    client.import_research_sources.assert_not_called()


def test_legacy_claim_under_other_registered_profile_blocks_import():
    client = _client("current-profile")
    path = guard._claim_path(client, "notebook", "task-original")
    registered = path.parent.parent / "profiles" / "old-profile"
    registered.mkdir(parents=True, exist_ok=True)
    legacy_key = json.dumps(["old-profile", "notebook", "task-original"], separators=(",", ":"))
    legacy_path = path.parent / (hashlib.sha256(legacy_key.encode()).hexdigest() + ".json")
    legacy_path.write_text('{"state": "confirmed"}', encoding="utf-8")
    legacy_path.chmod(0o600)

    with pytest.raises(ConflictError):
        research.import_research(client, "notebook", "task-original")
    client.import_research_sources.assert_not_called()


def test_concurrent_manual_requests_cannot_send_twice():
    client = _client()
    started = Event()
    release = Event()
    sends = []

    def send(**kwargs):
        sends.append(kwargs["task_id"])
        started.set()
        assert release.wait(timeout=3)
        return [{"id": "source-one"}]

    client.import_research_sources.side_effect = send

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(research.import_research, client, "notebook", "task-original")
        assert started.wait(timeout=3)
        other = pool.submit(research.import_research, client, "notebook", "task-original")
        with pytest.raises(ServiceError) as blocked:
            other.result(timeout=3)
        assert blocked.value.debug_code == "import_unconfirmed"
        release.set()
        assert first.result(timeout=3)["imported_count"] == 1
    assert sends == ["task-original"]
