"""Explicit research-task identities must not be replaced by other tasks."""

from unittest.mock import MagicMock, patch

import pytest

from notebooklm_tools.core.research import ResearchMixin
from notebooklm_tools.services import research as research_service


def task(task_id, query, *, status_code=2, mode=1):
    return [task_id, [None, [query, 1], mode, [[], "summary"], status_code]]


@pytest.fixture
def mixin():
    return ResearchMixin(cookies={"synthetic": "cookie"}, csrf_token="synthetic")


@pytest.mark.parametrize(
    "available,target_query",
    [
        ([task("other-task", "query A")], None),
        ([task("other-task", "query A")], "query A"),
        ([task("older", "query B"), task("active", "query A", status_code=1)], None),
        ([task("newer", "query B"), task("older", "query A")], "query A"),
        ([task("mutated-deep", "deep query", mode=5)], "deep query"),
    ],
)
def test_missing_explicit_task_never_selects_other_sources(mixin, available, target_query):
    with patch.object(mixin, "_call_rpc", return_value=available):
        result = mixin.poll_research(
            "synthetic-notebook", target_task_id="original-task", target_query=target_query
        )
    assert result["status"] == "no_research"
    assert result["task_id"] == "original-task"
    assert result["error_code"] == "research_task_not_found"
    assert result["sources"] == []
    assert result["report"] == ""


def test_explicit_task_match_ignores_order_and_query(mixin):
    with patch.object(
        mixin,
        "_call_rpc",
        return_value=[
            task("other-task", "same query"),
            task("chosen-task", "different query", status_code=1),
        ],
    ):
        result = mixin.poll_research(
            "synthetic-notebook", target_task_id="chosen-task", target_query="same query"
        )
    assert result["task_id"] == "chosen-task"
    assert result["status"] == "in_progress"


@pytest.mark.parametrize("target_query,expected", [("query A", "task-A"), (None, "task-B")])
def test_query_only_and_unfiltered_convenience_still_works(mixin, target_query, expected):
    with patch.object(
        mixin,
        "_call_rpc",
        return_value=[task("task-B", "query B"), task("task-A", "query A")],
    ):
        result = mixin.poll_research("synthetic-notebook", target_query=target_query)
    assert result["task_id"] == expected


@pytest.mark.parametrize("auto_import", [False, True])
def test_service_never_imports_other_task_on_identity_mismatch(auto_import):
    client = MagicMock()
    client.poll_research.return_value = {
        "status": "no_research",
        "task_id": "original-task",
        "error_code": "research_task_not_found",
        "message": "Requested task was not found",
        "sources": [],
        "report": "",
    }
    with patch.object(research_service, "import_research") as importer:
        result = research_service.poll_research(
            client, "synthetic-notebook", task_id="original-task", auto_import=auto_import
        )
    importer.assert_not_called()
    client.poll_research.assert_called_once()
    assert client.poll_research.call_args.kwargs["target_task_id"] == "original-task"
    assert result["status"] == "no_research"
    assert result["task_id"] == "original-task"
    assert result["error_code"] == "research_task_not_found"
    assert result["sources_found"] == 0
    assert result["sources"] == []
    assert result["report"] == ""
