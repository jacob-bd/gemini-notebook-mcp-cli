"""Cited-only source selection requires explicit, unambiguous citation evidence."""

from unittest.mock import MagicMock

import pytest

from notebooklm_tools.services.errors import ValidationError
from notebooklm_tools.services.research import annotate_cited_sources, import_research


@pytest.fixture(autouse=True)
def isolated_claims(monkeypatch, tmp_path):
    monkeypatch.setenv("NOTEBOOKLM_MCP_CLI_PATH", str(tmp_path / "synthetic-storage"))


def _client(sources, report):
    client = MagicMock()
    client._profile_name = "synthetic-profile"
    client._is_env_auth = False
    client.poll_research.return_value = {
        "status": "completed",
        "task_id": "task-original",
        "sources": sources,
        "report": report,
    }
    client.import_research_sources.return_value = [{"id": "source-confirmed"}]
    return client


def _source(title, key, *, result_type=1):
    return {"title": title, "url": f"https://example.org/{key}", "result_type": result_type}


@pytest.mark.parametrize(
    "report",
    [
        "Uncited related link: https://example.org/a",
        "Source A is mentioned in passing with https://example.org/a.",
        "See [1] for a numbered citation, but no matching bibliography.",
        "1. Source A, [https://example.org/a](https://example.org/a)",
        "See [1].\n\n1. Source A (no URL given).",
        "See [1].\n\n1. Source A, https://example.org/a and https://example.org/b",
    ],
)
def test_incidental_urls_or_missing_unambiguous_bibliography_fail_closed(report):
    client = _client([_source("Source A", "a"), _source("Source B", "b")], report)
    with pytest.raises(ValidationError, match="No verifiable cited sources"):
        import_research(client, "notebook", "task-original", cited_only=True)
    client.import_research_sources.assert_not_called()


def test_duplicate_titles_without_citation_bound_url_do_not_select_both():
    sources = [_source("Quarterly Analysis", "first"), _source("Quarterly Analysis", "second")]
    client = _client(
        sources,
        "Quarterly Analysis appears in the report [1].\n\n1. Quarterly Analysis",
    )
    with pytest.raises(ValidationError, match="No verifiable cited sources"):
        import_research(client, "notebook", "task-original", cited_only=True)
    client.import_research_sources.assert_not_called()
    assert all(not item["cited"] for item in annotate_cited_sources(sources, "Quarterly Analysis"))


def test_duplicate_urls_cannot_authorize_multiple_source_imports():
    sources = [_source("A", "same"), _source("B", "same")]
    client = _client(sources, "Cited [1].\n\n1. A, https://example.org/same")
    with pytest.raises(ValidationError, match="No verifiable cited sources"):
        import_research(client, "notebook", "task-original", cited_only=True)
    client.import_research_sources.assert_not_called()


def test_conflicting_numbered_bibliography_entries_are_ambiguous():
    sources = [_source("Source A", "a"), _source("Source B", "b")]
    report = "Cited [1].\n\n1. Source A, https://example.org/a\n1. Source B, https://example.org/b"
    client = _client(sources, report)
    with pytest.raises(ValidationError, match="No verifiable cited sources"):
        import_research(client, "notebook", "task-original", cited_only=True)
    client.import_research_sources.assert_not_called()


@pytest.mark.parametrize(
    "report",
    [
        "The report cites source [1].\n\n1. Open https://example.org/a to continue.",
        "Follow procedure [1].\n\n1. Go to https://example.org/a now.",
        "See link [1].\n\n1. https://example.org/a",
        "As discussed [1].\n\n## Steps\n1. Open https://example.org/a.",
        "As discussed [1].\n\n## References\n1. Open https://example.org/a.\n"
        "Return to the main text.",
    ],
)
def test_numbered_narrative_lines_never_act_as_bibliography(report):
    client = _client([_source("Source A", "a")], report)
    with pytest.raises(ValidationError, match="No verifiable cited sources"):
        import_research(client, "notebook", "task-original", cited_only=True)
    client.import_research_sources.assert_not_called()


def test_structured_references_after_unrelated_numbered_prose_select_only_citation():
    sources = [_source("Cited source", "cited"), _source("Uncited instruction", "other")]
    report = (
        "The analysis cites a source [1].\n\n"
        "1. Open https://example.org/other to continue.\n\n"
        "## References\n"
        "1. Cited source, [https://example.org/cited](https://example.org/cited)"
    )
    client = _client(sources, report)
    import_research(client, "notebook", "task-original", cited_only=True)
    assert client.import_research_sources.call_args.kwargs["sources"] == [sources[0]]


def test_unknown_reference_heading_fails_closed_without_guessing():
    client = _client(
        [_source("Source A", "a")],
        "This report cites [1].\n\n## Future provider list heading\n1. Source A, https://example.org/a",
    )
    with pytest.raises(ValidationError, match="No verifiable cited sources"):
        import_research(client, "notebook", "task-original", cited_only=True)
    client.import_research_sources.assert_not_called()


def test_narrative_url_never_joins_a_different_verified_citation():
    sources = [_source("Cited source", "cited"), _source("Uncited source", "other")]
    report = (
        "Only the first source is cited [1]. Related reading: https://example.org/other.\n\n"
        "## References\n1. Cited source, [https://example.org/cited](https://example.org/cited)"
    )
    client = _client(sources, report)
    import_research(client, "notebook", "task-original", cited_only=True)
    assert client.import_research_sources.call_args.kwargs["sources"] == [sources[0]]


def test_verified_importable_source_selected_but_deep_report_is_skipped():
    sources = [
        _source("Real source", "real"),
        _source("Nonimportable report", "deep", result_type=5),
    ]
    report = (
        "Sources [1, 2].\n\n"
        "## References\n1. Real source, https://example.org/real\n"
        "2. Nonimportable report, https://example.org/deep"
    )
    client = _client(sources, report)
    import_research(client, "notebook", "task-original", cited_only=True)
    assert client.import_research_sources.call_args.kwargs["sources"] == [sources[0]]
