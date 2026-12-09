"""Cited-only source imports must never silently expand to all sources."""

from unittest.mock import MagicMock

import pytest

from notebooklm_tools.services.errors import ValidationError
from notebooklm_tools.services.research import import_research


@pytest.fixture(autouse=True)
def isolated_claim_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTEBOOKLM_MCP_CLI_PATH", str(tmp_path / "synthetic-storage"))


def _client(sources, report):
    client = MagicMock()
    client._profile_name = "synthetic-profile"
    client._is_env_auth = False
    client.poll_research.return_value = {
        "status": "completed",
        "task_id": "task-1",
        "sources": sources,
        "report": report,
    }
    client.import_research_sources.return_value = [{"id": "synthetic", "title": "synthetic"}]
    return client


def test_unmatched_citations_never_import_all_sources():
    sources = [
        {"title": "Source A", "url": "https://example.org/a", "result_type": 1},
        {"title": "Source B", "url": "https://example.org/b", "result_type": 1},
    ]
    client = _client(sources, "This report references [9] but has no matching source.")

    with pytest.raises(ValidationError, match="No verifiable cited sources"):
        import_research(client, "notebook-1", "task-1", cited_only=True)

    client.import_research_sources.assert_not_called()


def test_nonimportable_deep_report_is_not_silently_replaced_by_all_sources():
    sources = [
        {"title": "Deep Report", "url": "https://example.org/deep", "result_type": 5},
        {"title": "Ordinary source", "url": "https://example.org/ordinary", "result_type": 1},
    ]
    client = _client(sources, "Research cites Deep Report but not the ordinary source.")

    with pytest.raises(ValidationError, match="No verifiable cited sources"):
        import_research(client, "notebook-1", "task-1", cited_only=True)

    client.import_research_sources.assert_not_called()


def test_cited_only_imports_just_the_verified_source():
    sources = [
        {"title": "Uncited source", "url": "https://example.org/other", "result_type": 1},
        {"title": "Cited source", "url": "https://example.org/cited", "result_type": 1},
    ]
    report = (
        "See citation [1].\n\n## References\n"
        "1. Cited source, [https://example.org/cited](https://example.org/cited)"
    )
    client = _client(sources, report)

    import_research(client, "notebook-1", "task-1", cited_only=True)

    assert client.import_research_sources.call_args.kwargs["sources"] == [sources[1]]


def test_omitting_cited_only_remains_explicit_all_sources_request():
    sources = [
        {"title": "Source A", "url": "https://example.org/a", "result_type": 1},
        {"title": "Source B", "url": "https://example.org/b", "result_type": 1},
    ]
    client = _client(sources, "Report with no citation evidence")

    import_research(client, "notebook-1", "task-1", cited_only=False)

    assert client.import_research_sources.call_args.kwargs["sources"] == sources
