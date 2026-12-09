"""Malformed explicit IDs fail closed at core, service and MCP boundaries."""

from unittest.mock import MagicMock, patch

import pytest

from notebooklm_tools.core.research import ResearchMixin
from notebooklm_tools.services import research as research_service


@pytest.fixture
def mixin():
    return ResearchMixin(cookies={"synthetic": "cookie"}, csrf_token="synthetic")


@pytest.mark.parametrize("invalid", ["", " ", " leading", "trailing ", "\ttask", 0, []])
@pytest.mark.parametrize("query", [None, "query A"])
def test_core_invalid_explicit_id_never_downgrades_to_discovery(mixin, invalid, query):
    """Do not interpret an explicitly invalid identity as an omitted identity."""
    with patch.object(mixin, "_call_rpc") as rpc:
        result = mixin.poll_research(
            "synthetic-notebook", target_task_id=invalid, target_query=query
        )
    rpc.assert_not_called()
    assert result["status"] == "no_research"
    assert result["error_code"] == "invalid_research_task_id"
    assert result["task_id"] is None
    assert result["sources"] == []
    assert result["report"] == ""


@pytest.mark.parametrize("invalid", ["", " ", " leading", "trailing ", "\ttask", 0, []])
@pytest.mark.parametrize("auto_import", [False, True])
def test_service_invalid_explicit_id_never_polls_or_imports(invalid, auto_import):
    from notebooklm_tools.services.errors import ValidationError

    client = MagicMock()
    with (
        patch.object(research_service, "import_research") as importer,
        pytest.raises(ValidationError, match="Exact, unmodified"),
    ):
        research_service.poll_research(
            client,
            "synthetic-notebook",
            task_id=invalid,
            query="matching-other-task",
            auto_import=auto_import,
        )
    client.poll_research.assert_not_called()
    importer.assert_not_called()


@pytest.mark.parametrize("invalid", ["", " ", " leading", "trailing ", "\ttask", 0, []])
def test_mcp_invalid_explicit_id_never_creates_client(invalid):
    from notebooklm_tools.mcp.tools import _utils
    from notebooklm_tools.mcp.tools import research as mcp_research

    with (
        patch.object(
            _utils, "_resolve_notebook_alias", side_effect=lambda _sig, args, kwargs: (args, kwargs)
        ),
        patch.object(mcp_research, "get_client") as client,
        patch.object(mcp_research.research_service, "poll_research") as service,
    ):
        result = mcp_research.research_status(
            "synthetic-notebook", task_id=invalid, query="matching-other-task", max_wait=0
        )
    client.assert_not_called()
    service.assert_not_called()
    assert result["status"] == "error"
