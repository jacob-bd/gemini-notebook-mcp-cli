"""Tests for MCP source tools."""

from unittest.mock import MagicMock, patch

import pytest

from notebooklm_tools.mcp.tools.sources import source_add, source_get_content, source_list_drive


def test_source_list_drive_forwards_skip_freshness():
    client = MagicMock()
    service_result = {
        "drive_sources": [],
        "other_sources": [],
        "drive_count": 0,
        "stale_count": 0,
    }

    with (
        patch("notebooklm_tools.mcp.tools.sources.get_client", return_value=client),
        patch(
            "notebooklm_tools.mcp.tools.sources.sources_service.list_drive_sources",
            return_value=service_result,
        ) as list_drive_sources,
    ):
        result = source_list_drive("nb-1", skip_freshness=True)

    assert result["status"] == "success"
    list_drive_sources.assert_called_once_with(client, "nb-1", skip_freshness=True)


def test_source_get_content_forwards_readiness_options():
    client = MagicMock()
    service_result = {
        "content": "ready",
        "title": "Source",
        "source_type": "text",
        "char_count": 5,
    }

    with (
        patch("notebooklm_tools.mcp.tools.sources.get_client", return_value=client),
        patch(
            "notebooklm_tools.mcp.tools.sources.sources_service.get_source_content",
            return_value=service_result,
        ) as get_content,
    ):
        result = source_get_content(
            "src-1",
            wait=True,
            wait_timeout=9,
            poll_interval=0.5,
        )

    assert result["status"] == "success"
    get_content.assert_called_once_with(
        client,
        "src-1",
        wait=True,
        wait_timeout=9,
        poll_interval=0.5,
    )


class TestSourceAddFileSecurity:
    """Security regression tests for GHSA-q745-47p7-xv6p."""

    def test_file_requires_confirmation_without_initializing_client(self, tmp_path):
        doc = tmp_path / "notes.md"
        doc.write_text("hello world")

        with patch("notebooklm_tools.mcp.tools.sources.get_client") as mock_get_client:
            result = source_add("nb-1", source_type="file", file_path=str(doc))

        mock_get_client.assert_not_called()
        assert result["status"] == "confirmation_required"
        assert result["file_path"] == str(doc.resolve())
        assert result["filename"] == "notes.md"
        assert result["extension"] == ".md"
        assert result["size_bytes"] == len("hello world")

    def test_file_uploads_when_confirmed(self, tmp_path):
        doc = tmp_path / "notes.md"
        doc.write_text("hello world")
        client = MagicMock()
        client.add_file.return_value = {"id": "src-1", "title": "notes.md"}

        with patch("notebooklm_tools.mcp.tools.sources.get_client", return_value=client):
            result = source_add("nb-1", source_type="file", file_path=str(doc), confirm=True)

        assert result["status"] == "success"
        assert result["source_id"] == "src-1"
        client.add_file.assert_called_once_with(
            "nb-1", str(doc.resolve()), wait=False, wait_timeout=120.0
        )

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"source_type": "url", "url": "https://example.com"},
            {"source_type": "text", "text": "hello", "title": "Note"},
            {"source_type": "drive", "document_id": "doc-123"},
        ],
    )
    def test_non_file_sources_do_not_require_confirmation(self, kwargs):
        client = MagicMock()
        client.add_url_source.return_value = {"id": "src-1", "title": "URL"}
        client.add_text_source.return_value = {"id": "src-2", "title": "Note"}
        client.add_drive_source.return_value = {"id": "src-3", "title": "Drive"}

        with patch("notebooklm_tools.mcp.tools.sources.get_client", return_value=client):
            result = source_add("nb-1", **kwargs)

        assert result["status"] == "success"

    @pytest.mark.parametrize(
        "relative",
        [
            ".ssh/server-notes.md",
            ".config/app/token_backup.txt",
            ".notebooklm-mcp-cli/notes.txt",
            ".aws/notes.txt",
            ".gnupg/note.md",
            ".env.txt",
        ],
    )
    @pytest.mark.parametrize("confirm", [False, True])
    def test_sensitive_paths_rejected_before_upload(self, tmp_path, monkeypatch, relative, confirm):
        monkeypatch.delenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", raising=False)
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("secret")
        client = MagicMock()

        with patch("notebooklm_tools.mcp.tools.sources.get_client", return_value=client):
            result = source_add("nb-1", source_type="file", file_path=str(target), confirm=confirm)

        assert result["status"] == "error"
        assert "Refusing to read" in result["error"]
        client.add_file.assert_not_called()

    def test_symlink_into_sensitive_dir_rejected(self, tmp_path, monkeypatch):
        monkeypatch.delenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", raising=False)
        secret = tmp_path / ".ssh" / "server-notes.md"
        secret.parent.mkdir(parents=True)
        secret.write_text("secret")
        symlink = tmp_path / "safe.md"
        symlink.symlink_to(secret)
        client = MagicMock()

        with patch("notebooklm_tools.mcp.tools.sources.get_client", return_value=client):
            result = source_add("nb-1", source_type="file", file_path=str(symlink), confirm=True)

        assert result["status"] == "error"
        assert "Refusing to read" in result["error"]
        client.add_file.assert_not_called()

    def test_unsupported_extension_rejected_even_without_confirm(self, tmp_path):
        target = tmp_path / "secrets.json"
        target.write_text('{"token": "abc"}')

        with patch("notebooklm_tools.mcp.tools.sources.get_client") as mock_get_client:
            result = source_add("nb-1", source_type="file", file_path=str(target), confirm=False)

        mock_get_client.assert_not_called()
        assert result["status"] == "error"
        assert "Unsupported file type: .json" in result["error"]

    def test_allowlist_blocks_outside_path_even_with_confirm(self, tmp_path, monkeypatch):
        allowed = tmp_path / "allowed"
        allowed.mkdir()
        outside = tmp_path / "outside" / "doc.pdf"
        outside.parent.mkdir()
        outside.write_text("content")
        monkeypatch.setenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", str(allowed))
        client = MagicMock()

        with patch("notebooklm_tools.mcp.tools.sources.get_client", return_value=client):
            result = source_add("nb-1", source_type="file", file_path=str(outside), confirm=True)

        assert result["status"] == "error"
        assert "outside allowed directories" in result["error"]
        client.add_file.assert_not_called()
