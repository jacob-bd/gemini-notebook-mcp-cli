import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from notebooklm_tools.cli.formatters import (
    JsonFormatter,
    OutputFormat,
    detect_output_format,
    print_json,
)


def test_detect_output_format_json_flag():
    # Flag takes precedence
    assert detect_output_format(json_flag=True) == OutputFormat.JSON


def test_detect_output_format_tty():
    # TTY = Table
    with patch("sys.stdout.isatty", return_value=True):
        assert detect_output_format() == OutputFormat.TABLE


def test_detect_output_format_no_tty():
    # No TTY = JSON (auto-detect)
    with patch("sys.stdout.isatty", return_value=False):
        assert detect_output_format() == OutputFormat.JSON


def test_detect_output_format_quiet_flag():
    # Quiet = Compact (unless JSON specified)
    assert detect_output_format(quiet_flag=True) == OutputFormat.COMPACT

    # JSON flag overrides quiet
    assert detect_output_format(json_flag=True, quiet_flag=True) == OutputFormat.JSON


def test_detect_output_format_title_flag():
    # Title flag implies compact/list mode in current implementation
    with patch("sys.stdout.isatty", return_value=True):
        assert detect_output_format(title_flag=True) == OutputFormat.COMPACT


def test_print_json_preserves_non_ascii(capsys):
    print_json({"title": "café", "greeting": "こんにちは"})

    output = capsys.readouterr().out

    assert '"title": "café"' in output
    assert '"greeting": "こんにちは"' in output
    assert "\\u00e9" not in output
    assert "\\u3053" not in output


def test_json_formatter_format_notebooks_preserves_non_ascii(capsys):
    formatter = JsonFormatter()
    notebooks = [SimpleNamespace(id="nb-1", title="Café notes", source_count=2)]

    formatter.format_notebooks(notebooks)

    output = capsys.readouterr().out

    assert '"title": "Café notes"' in output
    assert "\\u00e9" not in output


def test_json_formatter_format_sources_includes_processing_status(capsys):
    formatter = JsonFormatter()

    formatter.format_sources(
        [{"id": "source-1", "title": "failed.txt", "source_type_name": "unknown", "status": 3}]
    )

    data = json.loads(capsys.readouterr().out)
    assert data[0]["status"] == 3


def test_json_formatter_format_artifacts_full_preserves_rich_fields(capsys):
    formatter = JsonFormatter()
    artifacts = [
        {
            "artifact_id": "art-1",
            "type": "audio",
            "status": "completed",
            "title": "Audio Overview",
            "url": "https://example.com/view",
            "created_at": "2026-04-11T19:00:00Z",
            "audio_url": "https://example.com/audio.m4a",
            "duration_seconds": 321,
            "custom_instructions": "Focus on key themes",
            "visual_style_prompt": None,
        }
    ]

    formatter.format_artifacts(artifacts, full=True)

    output = capsys.readouterr().out
    data = json.loads(output)

    assert data == [
        {
            "id": "art-1",
            "artifact_id": "art-1",
            "type": "audio",
            "status": "completed",
            "custom_instructions": "Focus on key themes",
            "visual_style_prompt": None,
            "title": "Audio Overview",
            "url": "https://example.com/view",
            "created_at": "2026-04-11T19:00:00Z",
            "audio_url": "https://example.com/audio.m4a",
            "duration_seconds": 321,
        }
    ]


def test_json_formatter_format_artifacts_full_includes_file_metadata(capsys):
    """Legacy CLI JSON must identify downloadable generic Studio files."""
    formatter = JsonFormatter()
    artifacts = [
        {
            "artifact_id": "art-file-1",
            "type": "file",
            "status": "completed",
            "title": "Generated notes",
            "download_filename": "generated-notes.md",
            "mime_type": "text/markdown",
        }
    ]

    formatter.format_artifacts(artifacts, full=True)

    data = json.loads(capsys.readouterr().out)
    assert data[0]["download_filename"] == "generated-notes.md"
    assert data[0]["mime_type"] == "text/markdown"


def test_json_formatter_format_artifacts_without_full_keeps_minimal_shape(capsys):
    formatter = JsonFormatter()
    artifacts = [
        {
            "artifact_id": "art-1",
            "type": "audio",
            "status": "completed",
            "title": "Audio Overview",
            "audio_url": "https://example.com/audio.m4a",
            "custom_instructions": None,
            "visual_style_prompt": None,
        }
    ]

    formatter.format_artifacts(artifacts, full=False)

    output = capsys.readouterr().out
    data = json.loads(output)

    assert data == [
        {
            "id": "art-1",
            "artifact_id": "art-1",
            "type": "audio",
            "status": "completed",
            "custom_instructions": None,
            "visual_style_prompt": None,
        }
    ]


def test_table_formatter_renders_queued_status():
    from rich.console import Console

    from notebooklm_tools.cli.formatters import TableFormatter

    formatter = TableFormatter()
    formatter.console = Console(record=True, width=200)
    formatter.format_artifacts(
        [{"artifact_id": "c-1", "title": "Comic", "type": "comic", "status": "queued"}]
    )

    output = formatter.console.export_text()
    assert "queued" in output
    assert "●" in output


def test_table_formatter_full_falls_back_to_artifact_url_and_shows_site_details():
    from rich.console import Console

    from notebooklm_tools.cli.formatters import TableFormatter

    formatter = TableFormatter()
    formatter.console = Console(record=True, width=200)
    formatter.format_artifacts(
        [
            {
                "artifact_id": "site-1",
                "title": "Study [Arcade]",
                "type": "site",
                "status": "completed",
                "artifact_url": "https://notebook.google.com/notebook/nb-1/artifact/site-1",
                "custom_instructions": "Build a playful [quiz] arcade",
                "source_ids": ["src-1", "src-2"],
                "site_language": "es-419",
                "download_filename": "Study_Arcade.html",
            }
        ],
        full=True,
    )

    output = formatter.console.export_text()
    assert "https://notebook.google.com/notebook/nb-1/artifact/site-1" in output
    assert "Study [Arcade]" in output
    assert "Prompt: Build a playful [quiz] arcade" in output
    assert "Sources: src-1, src-2" in output
    assert "Language: es-419" in output
    assert "Filename: Study_Arcade.html" in output


def test_table_formatter_full_object_input_falls_back_to_artifact_url():
    from rich.console import Console

    from notebooklm_tools.cli.formatters import TableFormatter

    formatter = TableFormatter()
    formatter.console = Console(record=True, width=200)
    formatter.format_artifacts(
        [
            SimpleNamespace(
                id="site-2",
                title="Auto Site",
                type="site",
                status="completed",
                url=None,
                artifact_url="https://notebook.google.com/notebook/nb-1/artifact/site-2",
                custom_instructions="",
                source_ids=[],
                site_language="en",
                download_filename=None,
            )
        ],
        full=True,
    )

    output = formatter.console.export_text()
    assert "https://notebook.google.com/notebook/nb-1/artifact/site-2" in output
    assert "Language: en" in output
    assert "Prompt:" not in output
    assert "Sources:" not in output
    assert "Filename:" not in output


def test_table_formatter_without_full_omits_details_block():
    from rich.console import Console

    from notebooklm_tools.cli.formatters import TableFormatter

    formatter = TableFormatter()
    formatter.console = Console(record=True, width=200)
    formatter.format_artifacts(
        [
            {
                "artifact_id": "site-1",
                "title": "Study Arcade",
                "type": "site",
                "status": "completed",
                "artifact_url": "https://notebook.google.com/notebook/nb-1/artifact/site-1",
                "custom_instructions": "Build an arcade",
                "source_ids": ["src-1"],
                "site_language": "en",
                "download_filename": "Study_Arcade.html",
            }
        ],
        full=False,
    )

    output = formatter.console.export_text()
    assert "Details" not in output
    assert "Prompt:" not in output
    assert "Study_Arcade.html" not in output


def test_json_formatter_full_includes_site_language(capsys):
    formatter = JsonFormatter()
    formatter.format_artifacts(
        [
            {
                "artifact_id": "site-1",
                "type": "site",
                "status": "completed",
                "title": "Study Arcade",
                "site_language": "fr",
                "artifact_url": "https://notebook.google.com/notebook/nb-1/artifact/site-1",
                "download_filename": "Study_Arcade.html",
                "mime_type": "text/html",
                "source_ids": ["src-1"],
            }
        ],
        full=True,
    )

    data = json.loads(capsys.readouterr().out)
    assert data[0]["site_language"] == "fr"
    assert data[0]["artifact_url"] == "https://notebook.google.com/notebook/nb-1/artifact/site-1"
    assert data[0]["download_filename"] == "Study_Arcade.html"
    assert data[0]["source_ids"] == ["src-1"]


def test_table_formatter_escapes_markup_and_handles_none_fields():
    from rich.console import Console

    from notebooklm_tools.cli.formatters import TableFormatter

    formatter = TableFormatter()
    formatter.console = Console(record=True, width=200)
    formatter.format_artifacts(
        [
            {
                "artifact_id": None,
                "id": "site-1",
                "title": "[/]Bad [bold]Title",
                "type": "site",
                "status": "completed",
                "artifact_url": "https://notebook.google.com/notebook/nb-1/artifact/site-1",
                "custom_instructions": "Use [/] literal brackets",
                "source_ids": ["src-1"],
                "site_language": "en",
            },
            {
                "artifact_id": None,
                "id": "site-2",
                "title": None,
                "type": "site",
                "status": "completed",
                "site_language": "he",
            },
        ],
        full=True,
    )

    output = formatter.console.export_text()
    assert "[/]Bad [bold]Title" in output
    assert "URL: https://notebook.google.com/notebook/nb-1/artifact/site-1" in output
    assert "Use [/] literal brackets" in output
    assert "site-2" in output
    assert "Language: he" in output


@pytest.mark.parametrize(
    "text",
    ["add [tool.ruff]", "[docs](https://x.io)", "ends with [/INST]", "root:x:0:0", r"\[ x^2 \]"],
)
def test_table_formatter_prints_text_literally(text):
    """Answers, source text and titles are data, not Rich markup or emoji codes."""
    from rich.console import Console

    from notebooklm_tools.cli.formatters import TableFormatter

    formatter = TableFormatter(Console(record=True, width=200))
    formatter.format_item(
        {"answer": text, "sources": [{"id": "src-1", "title": text}, text]}, title="Query Response"
    )

    assert formatter.console.export_text().splitlines() == [
        "Query Response",
        f"  answer: {text}",
        "  sources:",
        f"    • {text} (src-1)",
        f"    • {text}",
    ]

    formatter.format_notebooks([SimpleNamespace(id="nb-1", title=text)])
    formatter.format_sources(
        [{"id": "src-1", "title": text, "url": text}, {"id": "src-2", "title": None}], full=True
    )

    assert formatter.console.export_text().count(text) == 3
