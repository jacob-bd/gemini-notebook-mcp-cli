"""Core DEBUG logging must not expose notebook or artifact response bodies."""

import logging
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from notebooklm_tools.core.download import DownloadMixin
from notebooklm_tools.core.errors import ArtifactParseError
from notebooklm_tools.core.notebooks import NotebookMixin
from notebooklm_tools.core.usage import UsageMixin


def test_notebook_listing_debug_omits_private_title(caplog):
    fake = MagicMock()
    fake._is_enterprise.return_value = False
    fake.RPC_LIST_NOTEBOOKS = "synthetic"
    fake._call_rpc.return_value = [[["PRIVATE_NOTEBOOK_TITLE", [], "synthetic-id"]]]

    caplog.set_level(logging.DEBUG, logger="notebooklm_tools.core.notebooks")
    NotebookMixin.list_notebooks(fake, debug=True)
    assert "PRIVATE_NOTEBOOK_TITLE" not in caplog.text
    assert "Notebook list entry present" in caplog.text


def test_usage_debug_does_not_serialize_unknown_backend_data(caplog):
    fake = MagicMock()
    fake.RPC_GET_USAGE = "synthetic"
    fake._call_rpc.return_value = [{"token": "PRIVATE_USAGE_RESPONSE"}]

    caplog.set_level(logging.DEBUG, logger="notebooklm_tools.core.usage")
    assert UsageMixin.get_usage(fake) == []
    assert "PRIVATE_USAGE_RESPONSE" not in caplog.text
    assert "Unexpected usage payload type" in caplog.text


def test_artifact_json_parser_debug_never_logs_encoded_content(caplog):
    fake = MagicMock()
    private = "PRIVATE_ARTIFACT_DATA"
    html = 'data-app-data="{&quot;secret&quot;: ' + private + '}"'
    caplog.set_level(logging.DEBUG, logger="notebooklm_mcp.api")

    with pytest.raises(ArtifactParseError):
        DownloadMixin._extract_app_data(fake, html)
    assert private not in caplog.text
    assert "Failed to parse data-app-data JSON" in caplog.text


def test_core_debug_preview_regression_sources():
    """Guard sources where debug logs previously serialized private response bodies."""
    root = Path(__file__).resolve().parents[1] / "src" / "notebooklm_tools" / "core"
    forbidden = {
        "conversation.py": ["Raw query response (first", "response_text[:2000]"],
        "notebooks.py": ["str(result[0])[:500]"],
        "download.py": [
            "Response preview:",
            "JSON preview:",
            "HTML preview:",
            "result_preview = str(result)",
        ],
        "usage.py": ["Unexpected usage payload shape: %r"],
    }
    for filename, phrases in forbidden.items():
        text = (root / filename).read_text(encoding="utf-8")
        for phrase in phrases:
            assert phrase not in text, f"{filename}: disallowed raw response preview {phrase!r}"
