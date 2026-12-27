"""Command output must not interpret API text as markup or emoji aliases."""

from unittest.mock import patch

import pytest
from rich.console import Console

from notebooklm_tools.cli.commands import batch, chats, cross, label, note, research, tag
from notebooklm_tools.cli.formatters import TableFormatter

LITERAL = "[/INST]:x:"


@pytest.fixture
def console():
    return Console(width=180, record=True)


def test_chat_list_and_transcript_show_literal_text(console, monkeypatch):
    monkeypatch.setattr(chats, "console", console)
    data = {
        "notebook_title": LITERAL,
        "conversation_id": "c1",
        "turn_count": 1,
        "sessions": [{"conversation_id": "c1", "turn_count": 1, "preview": LITERAL}],
        "transcript": [{"query": LITERAL, "answer": LITERAL}],
    }
    with patch.object(chats.chats, "list_chat_sessions", return_value=data):
        chats.chats_list("nb", 20, False, None)
    assert console.export_text().count(LITERAL) == 2
    with patch.object(chats.chats, "get_chat_session", return_value=data):
        chats.chats_get("nb", None, False, None)
    assert console.export_text().count(LITERAL) == 3


def test_cross_query_renders_answer_sources_and_errors(console, monkeypatch):
    monkeypatch.setattr(cross, "console", console)
    data = {
        "notebooks_succeeded": 1,
        "notebooks_queried": 2,
        "results": [
            {
                "notebook_title": LITERAL,
                "error": None,
                "answer": LITERAL,
                "sources_used": [{"title": LITERAL}],
            },
            {"notebook_title": LITERAL, "error": LITERAL},
        ],
    }
    with (
        patch("notebooklm_tools.cli.utils.get_client"),
        patch("notebooklm_tools.services.cross_notebook.cross_notebook_query", return_value=data),
    ):
        cross.cross_query(LITERAL, "nb", None, False)
    assert console.export_text().count(LITERAL) == 6


def test_batch_results_show_literal_text(console, monkeypatch):
    monkeypatch.setattr(batch, "console", console)
    batch._print_batch_result(
        {
            "operation": "batch_query",
            "succeeded": 1,
            "total": 1,
            "items": [{"notebook_title": LITERAL, "success": True, "result": {"answer": LITERAL}}],
        }
    )
    assert console.export_text().count(LITERAL) == 2


def test_notes_labels_and_tags_show_literal_text(console, monkeypatch):
    for command in (note, label, tag):
        monkeypatch.setattr(command, "console", console)
    with (
        patch.object(note, "get_client"),
        patch.object(
            note.notes_service,
            "list_notes",
            return_value={
                "notes": [{"id": "note-1", "title": LITERAL, "preview": LITERAL}],
                "count": 1,
            },
        ),
    ):
        note.list_notes("nb", False, False, None)
    assert console.export_text().count(LITERAL) == 2
    label._print_labels_table([{"name": LITERAL, "id": "label-1"}], "nb")
    assert LITERAL in console.export_text()
    tag.tag_add("nb", LITERAL, LITERAL)
    tag.tag_list()
    tag.tag_select(LITERAL)
    output = console.export_text()
    assert output.count(LITERAL) == 4
    assert output.count(LITERAL.lower()) == 3  # Stored tags are case-normalized.


def test_research_report_and_sources_are_literal(console, monkeypatch):
    monkeypatch.setattr(research, "console", console)
    research._display_research_status(
        {
            "status": "completed",
            "report": LITERAL,
            "sources": [{"title": LITERAL, "url": "https://example.com/" + LITERAL}],
        },
        compact=False,
    )
    assert console.export_text().count(LITERAL) == 3


def test_artifact_details_preserve_emoji_aliases_and_backslashes(console):
    text = r"\[x\] :x: [/INST]"
    TableFormatter(console).format_artifacts(
        [{"id": "a", "title": text, "custom_instructions": text, "url": text}], full=True
    )
    assert console.export_text().count(text) == 5


def test_audio_suggestions_and_report_elements_are_literal():
    from typer.testing import CliRunner

    from notebooklm_tools.cli.commands import studio

    runner = CliRunner()
    with (
        patch.object(studio, "get_client"),
        patch.object(
            studio.studio_service,
            "list_immersive_shows",
            return_value={
                "durations": [5],
                "shows": [{"title": LITERAL, "archetype_id": "demo", "premise": LITERAL}],
            },
        ),
        patch.object(
            studio.studio_service,
            "list_report_elements",
            return_value={
                "elements": [{"title": LITERAL, "description": LITERAL}],
            },
        ),
    ):
        shows = runner.invoke(studio.audio_app, ["shows", "nb"])
        elements = runner.invoke(studio.report_app, ["elements", "nb", "report"])
    assert shows.exit_code == 0 and shows.output.count(LITERAL) == 2
    assert "[demo]" in shows.output
    assert elements.exit_code == 0 and elements.output.count(LITERAL) == 2
