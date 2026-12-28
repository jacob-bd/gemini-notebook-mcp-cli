"""Tests for services.sources module."""

import os
from pathlib import Path, PureWindowsPath
from unittest.mock import MagicMock

import pytest

from notebooklm_tools.services.errors import ServiceError, ValidationError
from notebooklm_tools.services.sources import (
    VALID_SOURCE_TYPES,
    add_source,
    add_sources,
    delete_source,
    delete_sources,
    describe_source,
    get_source_content,
    list_drive_sources,
    prepare_file_upload,
    resolve_drive_mime_type,
    sync_drive_sources,
    validate_source_type,
)


@pytest.fixture
def mock_client():
    client = MagicMock()
    # Add source methods
    client.add_url_source.return_value = {"id": "src-1", "title": "Example Page"}
    client.add_text_source.return_value = {"id": "src-2", "title": "My Text"}
    client.add_drive_source.return_value = {"id": "src-3", "title": "Drive Doc"}
    client.add_file.return_value = {"id": "src-4", "title": "doc.pdf"}
    # List/freshness methods
    client.get_notebook_sources_with_types.return_value = [
        {"id": "s1", "title": "Source 1", "source_type_name": "URL", "can_sync": False},
        {
            "id": "s2",
            "title": "Source 2",
            "source_type_name": "Drive",
            "can_sync": True,
            "drive_doc_id": "d1",
        },
    ]
    client.check_source_freshness.return_value = True
    # Sync/delete/describe/content
    client.sync_drive_source.return_value = True
    client.delete_source.return_value = True
    client.get_source_guide.return_value = {"summary": "Test summary", "keywords": ["a", "b"]}
    client.get_source_fulltext.return_value = {
        "content": "Hello world",
        "title": "Test Source",
        "type": "url",
    }
    return client


class TestValidateSourceType:
    """Test validate_source_type function."""

    @pytest.mark.parametrize("source_type", VALID_SOURCE_TYPES)
    def test_valid_types_pass(self, source_type):
        validate_source_type(source_type)  # should not raise

    def test_invalid_type_raises(self):
        with pytest.raises(ValidationError, match="Unknown source type"):
            validate_source_type("podcast")


class TestResolveDriveMimeType:
    """Test resolve_drive_mime_type function."""

    def test_doc(self):
        assert resolve_drive_mime_type("doc") == "application/vnd.google-apps.document"

    def test_slides(self):
        assert resolve_drive_mime_type("slides") == "application/vnd.google-apps.presentation"

    def test_sheets(self):
        assert resolve_drive_mime_type("sheets") == "application/vnd.google-apps.spreadsheet"

    def test_pdf(self):
        assert resolve_drive_mime_type("pdf") == "application/pdf"

    def test_unknown_defaults_to_doc(self):
        assert resolve_drive_mime_type("unknown") == "application/vnd.google-apps.document"


class TestAddSource:
    """Test add_source function."""

    def test_add_url_source(self, mock_client):
        result = add_source(mock_client, "nb-1", "url", url="https://example.com")
        assert result["source_type"] == "url"
        assert result["source_id"] == "src-1"
        assert result["title"] == "Example Page"

    def test_add_text_source(self, mock_client):
        result = add_source(mock_client, "nb-1", "text", text="some content")
        assert result["source_type"] == "text"
        assert result["source_id"] == "src-2"

    def test_add_text_source_default_title(self, mock_client):
        add_source(mock_client, "nb-1", "text", text="content")
        mock_client.add_text_source.assert_called_once_with(
            "nb-1",
            "content",
            "Pasted Text",
            wait=False,
            wait_timeout=120.0,
        )

    def test_add_drive_source(self, mock_client):
        result = add_source(mock_client, "nb-1", "drive", document_id="doc-123")
        assert result["source_type"] == "drive"
        assert result["source_id"] == "src-3"

    def test_add_drive_source_mime_type(self, mock_client):
        add_source(mock_client, "nb-1", "drive", document_id="d1", doc_type="slides")
        call_args = mock_client.add_drive_source.call_args
        assert call_args[0][3] == "application/vnd.google-apps.presentation"

    def test_add_file_source(self, mock_client):
        result = add_source(mock_client, "nb-1", "file", file_path="/tmp/doc.pdf")
        assert result["source_type"] == "file"
        assert result["source_id"] == "src-4"

    def test_add_file_source_is_unrestricted_without_allowlist(self, mock_client, monkeypatch):
        monkeypatch.delenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", raising=False)

        add_source(mock_client, "nb-1", "file", file_path="/outside/doc.pdf")

        mock_client.add_file.assert_called_once_with(
            "nb-1", str(Path("/outside/doc.pdf").resolve()), wait=False, wait_timeout=120.0
        )

    def test_add_file_source_passes_canonical_resolved_path(self, mock_client, tmp_path):
        target = tmp_path / "doc.pdf"
        target.write_text("hello")
        link = tmp_path / "alias.pdf"
        link.symlink_to(target)

        add_source(mock_client, "nb-1", "file", file_path=str(link))

        mock_client.add_file.assert_called_once_with(
            "nb-1", str(target.resolve()), wait=False, wait_timeout=120.0
        )

    def test_add_file_source_ignores_whitespace_only_allowlist(
        self, mock_client, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", f"   {os.pathsep}  ")
        target = tmp_path / "doc.pdf"
        target.write_text("hello")

        add_source(mock_client, "nb-1", "file", file_path=str(target))

        mock_client.add_file.assert_called_once_with(
            "nb-1", str(target.resolve()), wait=False, wait_timeout=120.0
        )

    def test_add_file_source_rejects_path_outside_configured_allowlist(
        self, mock_client, monkeypatch, tmp_path
    ):
        allowed_dir = tmp_path / "allowed"
        allowed_dir.mkdir()
        monkeypatch.setenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", str(allowed_dir))

        with pytest.raises(ValidationError, match="outside allowed directories"):
            add_source(
                mock_client,
                "nb-1",
                "file",
                file_path=str(tmp_path / "outside" / "doc.pdf"),
            )

        mock_client.add_file.assert_not_called()

    def test_add_file_source_accepts_path_in_any_configured_root(
        self, mock_client, monkeypatch, tmp_path
    ):
        first_dir = tmp_path / "first"
        second_dir = tmp_path / "second"
        first_dir.mkdir()
        second_dir.mkdir()
        monkeypatch.setenv(
            "NOTEBOOKLM_ALLOWED_FILE_DIRS",
            os.pathsep.join((str(first_dir), str(second_dir))),
        )

        file_path = second_dir / "doc.pdf"
        add_source(mock_client, "nb-1", "file", file_path=str(file_path))

        mock_client.add_file.assert_called_once_with(
            "nb-1", str(file_path), wait=False, wait_timeout=120.0
        )

    @pytest.mark.parametrize(
        "relative",
        [
            ".ssh/server-notes.md",
            ".config/app/token_backup.txt",
            ".notebooklm-mcp-cli/notes.txt",
            ".aws/notes.txt",
            ".gnupg/note.md",
            ".gcloud/notes.txt",
            ".azure/notes.txt",
            ".pki/note.md",
            ".password-store/note.txt",
            ".env",
            ".env.local",
            ".env.txt",
            "id_rsa",
        ],
    )
    def test_add_file_source_rejects_sensitive_paths(
        self, mock_client, monkeypatch, tmp_path, relative
    ):
        monkeypatch.delenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", raising=False)
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("secret")

        with pytest.raises(ValidationError, match="Refusing to read"):
            add_source(mock_client, "nb-1", "file", file_path=str(target))

        mock_client.add_file.assert_not_called()

    @pytest.mark.skipif(os.name == "nt", reason="POSIX system directories")
    @pytest.mark.parametrize("directory", ["/etc", "/proc", "/sys", "/dev"])
    def test_add_file_source_rejects_sensitive_system_path(
        self, mock_client, monkeypatch, directory
    ):
        monkeypatch.delenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", raising=False)

        with pytest.raises(ValidationError, match="Refusing to read"):
            add_source(mock_client, "nb-1", "file", file_path=f"{directory}/notes.txt")

        mock_client.add_file.assert_not_called()

    @pytest.mark.skipif(os.name != "nt", reason="Windows paths")
    @pytest.mark.parametrize("directory", ["/etc", "/proc", "/sys", "/dev"])
    def test_add_file_source_allows_posix_system_names_on_windows(
        self, mock_client, monkeypatch, directory
    ):
        monkeypatch.delenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", raising=False)
        path = Path(directory, "notes.txt").resolve()

        add_source(mock_client, "nb-1", "file", file_path=str(path))

        assert mock_client.add_file.call_args.args[1] == str(path)

    @pytest.mark.skipif(os.name != "nt", reason="Windows paths")
    def test_add_file_source_rejects_system32_on_windows(self, mock_client, monkeypatch):
        monkeypatch.delenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", raising=False)
        path = Path(os.environ["SYSTEMROOT"], "System32", "notes.txt")

        with pytest.raises(ValidationError, match="sensitive system directory"):
            add_source(mock_client, "nb-1", "file", file_path=str(path))

        mock_client.add_file.assert_not_called()

    @pytest.mark.parametrize("device_path", [r"\\?\C:\docs\notes.txt", "//./C:/docs/notes.txt"])
    def test_windows_device_paths_rejected_before_preview_or_upload(
        self, mock_client, monkeypatch, device_path
    ):
        monkeypatch.delenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", raising=False)
        if os.name != "nt":
            # Exercise Windows path parsing on non-Windows CI without any file access.
            path = MagicMock()
            path.return_value.expanduser.return_value = PureWindowsPath(device_path)
            monkeypatch.setattr("notebooklm_tools.services.sources.Path", path)

        with pytest.raises(ValidationError, match="Windows device paths"):
            prepare_file_upload(device_path)
        with pytest.raises(ValidationError, match="Windows device paths"):
            add_source(mock_client, "nb-1", "file", file_path=device_path)
        mock_client.add_file.assert_not_called()

    def test_windows_device_path_rejected_after_resolution(self, mock_client, monkeypatch):
        resolved = PureWindowsPath(r"\\?\C:\docs\notes.txt")
        path = MagicMock()
        path.return_value.expanduser.return_value.resolve.return_value = resolved
        monkeypatch.setattr("notebooklm_tools.services.sources.Path", path)
        with pytest.raises(ValidationError, match="Windows device paths"):
            add_source(mock_client, "nb-1", "file", file_path="notes.txt")
        mock_client.add_file.assert_not_called()

    def test_add_file_source_rejects_symlink_into_sensitive_dir(
        self, mock_client, monkeypatch, tmp_path
    ):
        monkeypatch.delenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", raising=False)
        secret = tmp_path / ".ssh" / "server-notes.md"
        secret.parent.mkdir(parents=True)
        secret.write_text("secret")
        symlink = tmp_path / "safe.md"
        symlink.symlink_to(secret)

        with pytest.raises(ValidationError, match="Refusing to read"):
            add_source(mock_client, "nb-1", "file", file_path=str(symlink))

        mock_client.add_file.assert_not_called()

    def test_add_file_source_rejects_sensitive_path_even_inside_allowlist(
        self, mock_client, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("NOTEBOOKLM_ALLOWED_FILE_DIRS", str(tmp_path))
        secret = tmp_path / ".ssh" / "server-notes.md"
        secret.parent.mkdir(parents=True)
        secret.write_text("secret")

        with pytest.raises(ValidationError, match="Refusing to read"):
            add_source(mock_client, "nb-1", "file", file_path=str(secret))

        mock_client.add_file.assert_not_called()

    def test_add_file_source_without_title_does_not_rename(self, mock_client):
        """When no title is supplied, we must not call rename_source."""
        add_source(mock_client, "nb-1", "file", file_path="/tmp/doc.pdf")
        mock_client.rename_source.assert_not_called()

    def test_add_file_source_with_title_renames_after_upload(self, mock_client):
        """A --title supplied with --file must survive upload via rename_source."""
        mock_client.rename_source.return_value = {
            "id": "src-4",
            "title": "My Custom Title",
        }
        result = add_source(
            mock_client,
            "nb-1",
            "file",
            file_path="/tmp/doc.pdf",
            title="My Custom Title",
        )
        mock_client.rename_source.assert_called_once_with("nb-1", "src-4", "My Custom Title")
        assert result["title"] == "My Custom Title"

    def test_add_file_source_with_title_forces_wait_for_readiness(self, mock_client):
        """A supplied title must force wait=True on add_file.

        The NotebookLM rename RPC races against source registration: if it
        fires before the source is ready, the RPC returns success-shaped data
        but the rename silently doesn't apply. Forcing wait on add_file avoids
        this race.
        """
        mock_client.rename_source.return_value = {"id": "src-4", "title": "My Title"}
        add_source(
            mock_client,
            "nb-1",
            "file",
            file_path="/tmp/doc.pdf",
            title="My Title",
            wait=False,  # caller didn't ask for wait
        )
        # add_file must still have been invoked with wait=True because title
        # was supplied and we need the source to be ready before rename.
        mock_client.add_file.assert_called_once()
        assert mock_client.add_file.call_args.kwargs["wait"] is True

    def test_add_file_source_without_title_preserves_caller_wait(self, mock_client):
        """No title → we don't override the caller's wait preference."""
        add_source(
            mock_client,
            "nb-1",
            "file",
            file_path="/tmp/doc.pdf",
            wait=False,
        )
        assert mock_client.add_file.call_args.kwargs["wait"] is False

    def test_add_file_source_rename_failure_does_not_mask_upload(self, mock_client):
        """If rename fails post-upload, the upload still counts as succeeded.

        The returned title reflects what's actually stored in NotebookLM (the
        filename), not the caller's intended title, because a failed rename
        means the notebook-side title was never updated. Reporting the
        intended title here would be misleading.
        """
        mock_client.rename_source.side_effect = RuntimeError("rename boom")
        result = add_source(
            mock_client,
            "nb-1",
            "file",
            file_path="/tmp/doc.pdf",
            title="My Custom Title",
        )
        # Upload succeeded despite rename failure.
        assert result["source_id"] == "src-4"
        # Title matches what's actually in NotebookLM — the filename, not the
        # caller's intended title.
        assert result["title"] == "doc.pdf"

    def test_add_file_source_preserves_path_failure_details(self, mock_client, tmp_path):
        requested_path = tmp_path / "missing.pdf"
        resolved_path = requested_path.resolve()
        mock_client.add_file.side_effect = FileNotFoundError(f"File not found: {resolved_path}")

        with pytest.raises(ServiceError) as exc_info:
            add_source(
                mock_client,
                "nb-1",
                "file",
                file_path=str(requested_path),
            )

        error = exc_info.value
        assert error.user_message == f"Could not add file source: File not found: {resolved_path}"
        assert error.hint is not None
        assert "machine running nlm or the MCP server" in error.hint
        assert str(requested_path) in error.hint

    def test_add_file_source_error_does_not_resolve_path_again(self, mock_client, monkeypatch):
        from pathlib import Path

        requested_path = "~missing-user/document.pdf"
        monkeypatch.setattr(
            "notebooklm_tools.services.sources.validate_file_upload_path",
            lambda _path: Path("/tmp/document.pdf"),
        )
        mock_client.add_file.side_effect = RuntimeError("upload failed")

        with pytest.raises(ServiceError) as exc_info:
            add_source(mock_client, "nb-1", "file", file_path=requested_path)

        assert exc_info.value.user_message == "Could not add file source: upload failed"
        assert requested_path in (exc_info.value.hint or "")

    def test_add_file_source_unresolvable_home_raises_validation_error(self, mock_client):
        with pytest.raises(ValidationError, match="Could not resolve file path"):
            add_source(mock_client, "nb-1", "file", file_path="~missing-user/document.pdf")

        mock_client.add_file.assert_not_called()

    def test_invalid_source_type(self, mock_client):
        with pytest.raises(ValidationError, match="Unknown source type"):
            add_source(mock_client, "nb-1", "podcast")

    def test_url_missing_raises(self, mock_client):
        with pytest.raises(ValidationError, match="url is required"):
            add_source(mock_client, "nb-1", "url")

    def test_text_missing_raises(self, mock_client):
        with pytest.raises(ValidationError, match="text is required"):
            add_source(mock_client, "nb-1", "text")

    def test_drive_missing_document_id_raises(self, mock_client):
        with pytest.raises(ValidationError, match="document_id is required"):
            add_source(mock_client, "nb-1", "drive")

    def test_file_missing_path_raises(self, mock_client):
        with pytest.raises(ValidationError, match="file_path is required"):
            add_source(mock_client, "nb-1", "file")

    def test_api_error_wraps_in_service_error(self, mock_client):
        mock_client.add_url_source.side_effect = RuntimeError("boom")
        with pytest.raises(ServiceError, match="Failed to add"):
            add_source(mock_client, "nb-1", "url", url="https://example.com")

    def test_no_id_returned_raises_service_error(self, mock_client):
        mock_client.add_url_source.return_value = {}
        with pytest.raises(ServiceError, match="no ID returned"):
            add_source(mock_client, "nb-1", "url", url="https://example.com")

    def test_wait_forwarded(self, mock_client):
        add_source(mock_client, "nb-1", "url", url="http://ex.com", wait=True, wait_timeout=60)
        mock_client.add_url_source.assert_called_once_with(
            "nb-1",
            "http://ex.com",
            wait=True,
            wait_timeout=60,
        )

    def test_file_processing_failure_preserves_actionable_hint(self, mock_client):
        from notebooklm_tools.core.exceptions import SourceProcessingError

        mock_client.add_file.side_effect = SourceProcessingError("source-failed")

        with pytest.raises(ServiceError) as exc_info:
            add_source(mock_client, "nb-1", "file", file_path="/tmp/failed.txt", wait=True)

        assert "source-failed" in exc_info.value.user_message
        assert "retained" in exc_info.value.hint


class TestListDriveSources:
    """Test list_drive_sources function."""

    def test_returns_categorized_sources(self, mock_client):
        result = list_drive_sources(mock_client, "nb-1")
        assert result["drive_count"] == 1
        assert len(result["other_sources"]) == 1
        assert result["drive_sources"][0]["id"] == "s2"

    def test_drive_file_metadata_marks_type_14_source_syncable(self, mock_client):
        mock_client.get_notebook_sources_with_types.return_value = [
            {
                "id": "type14-file",
                "title": "drive.pdf",
                "source_type_name": "pdf",
                "drive_doc_id": "drive-file-id",
                "can_sync": True,
                "status": 2,
            }
        ]
        mock_client.check_source_freshness.return_value = False

        result = list_drive_sources(mock_client, "nb-1")

        assert result["drive_count"] == 1
        assert result["other_sources"] == []
        assert result["drive_sources"][0]["stale"] is True
        assert result["drive_sources"][0]["can_sync"] is True
        mock_client.check_source_freshness.assert_called_once_with("type14-file")

    def test_preserves_processing_status(self, mock_client):
        mock_client.get_notebook_sources_with_types.return_value = [
            {
                "id": "s1",
                "title": "failed.txt",
                "source_type_name": "unknown",
                "can_sync": False,
                "status": 3,
            }
        ]

        result = list_drive_sources(mock_client, "nb-1", skip_freshness=True)

        assert result["other_sources"][0]["status"] == 3

    def test_stale_count(self, mock_client):
        mock_client.check_source_freshness.return_value = False
        result = list_drive_sources(mock_client, "nb-1")
        assert result["stale_count"] == 1
        assert result["drive_sources"][0]["stale"] is True

    def test_fresh_sources(self, mock_client):
        result = list_drive_sources(mock_client, "nb-1")
        assert result["stale_count"] == 0
        assert result["drive_sources"][0]["stale"] is False

    def test_skip_freshness_does_not_check_sources(self, mock_client):
        result = list_drive_sources(mock_client, "nb-1", skip_freshness=True)
        assert result["drive_count"] == 1
        assert result["drive_sources"][0]["stale"] is None
        assert result["stale_count"] == 0
        mock_client.check_source_freshness.assert_not_called()

    def test_api_error(self, mock_client):
        mock_client.get_notebook_sources_with_types.side_effect = RuntimeError("fail")
        with pytest.raises(ServiceError, match="Failed to list"):
            list_drive_sources(mock_client, "nb-1")

    def test_50_drive_sources_complete_under_2s(self, mock_client):
        """50 Drive sources should complete well under 2s thanks to parallel
        freshness checks. The mock simulates 100ms of RPC latency per call
        (faster than the real ~660ms median from the probe) so a sequential
        implementation would take ~5s, well over the 2s budget. A parallel-8
        implementation takes ~700ms.
        """
        import time
        from unittest.mock import patch

        sources = [
            {
                "id": f"s{i}",
                "title": f"Drive {i}",
                "source_type_name": "Drive",
                "can_sync": True,
                "drive_doc_id": f"d{i}",
            }
            for i in range(50)
        ]
        mock_client.get_notebook_sources_with_types.return_value = sources

        def fake_check(_source_id):
            import time as _t

            _t.sleep(0.1)  # 100ms simulated RPC
            return True

        patched = patch.object(mock_client, "check_source_freshness", side_effect=fake_check)
        with patched as mock_check:
            start = time.perf_counter()
            result = list_drive_sources(mock_client, "nb-1")
            elapsed = time.perf_counter() - start

        assert result["drive_count"] == 50
        assert mock_check.call_count == 50
        assert elapsed < 2.0, f"took {elapsed:.2f}s, expected <2s (sequential would be ~5s)"

    def test_per_source_error_does_not_fail_others(self, mock_client):
        """If check_source_freshness raises for one source, that source gets
        stale=None and the rest still resolve normally.
        """
        sources = [
            {
                "id": "good1",
                "title": "Good 1",
                "source_type_name": "Drive",
                "can_sync": True,
                "drive_doc_id": "d1",
            },
            {
                "id": "bad1",
                "title": "Bad",
                "source_type_name": "Drive",
                "can_sync": True,
                "drive_doc_id": "d2",
            },
            {
                "id": "good2",
                "title": "Good 2",
                "source_type_name": "Drive",
                "can_sync": True,
                "drive_doc_id": "d3",
            },
        ]
        mock_client.get_notebook_sources_with_types.return_value = sources

        def _fake_freshness(source_id):
            if source_id == "bad1":
                raise RuntimeError("rpc fail")
            return {"good1": True, "good2": False}[source_id]

        mock_client.check_source_freshness.side_effect = _fake_freshness

        result = list_drive_sources(mock_client, "nb-1")

        assert result["drive_count"] == 3
        by_id = {s["id"]: s for s in result["drive_sources"]}
        assert by_id["good1"]["stale"] is False
        assert by_id["bad1"]["stale"] is None  # errored → unknown
        assert by_id["good2"]["stale"] is True
        # stale_count only counts definitive stale=True/False, not None
        assert result["stale_count"] == 1


class TestSyncDriveSources:
    """Test sync_drive_sources function."""

    def test_sync_success(self, mock_client):
        results = sync_drive_sources(mock_client, ["s1", "s2"])
        assert len(results) == 2
        assert all(r["synced"] for r in results)

    def test_sync_partial_failure(self, mock_client):
        mock_client.sync_drive_source.side_effect = [True, RuntimeError("fail")]
        results = sync_drive_sources(mock_client, ["s1", "s2"])
        assert results[0]["synced"] is True
        assert results[1]["synced"] is False
        assert results[1]["error"] == "fail"

    def test_empty_list_raises(self, mock_client):
        with pytest.raises(ValidationError, match="No source IDs"):
            sync_drive_sources(mock_client, [])


class TestDeleteSource:
    """Test delete_source function."""

    def test_success(self, mock_client):
        delete_source(mock_client, "src-1")
        mock_client.delete_source.assert_called_once_with("src-1")

    def test_falsy_result_raises(self, mock_client):
        mock_client.delete_source.return_value = False
        with pytest.raises(ServiceError, match="Delete returned falsy"):
            delete_source(mock_client, "src-1")

    def test_api_error(self, mock_client):
        mock_client.delete_source.side_effect = RuntimeError("fail")
        with pytest.raises(ServiceError, match="Failed to delete"):
            delete_source(mock_client, "src-1")


class TestDescribeSource:
    """Test describe_source function."""

    def test_success(self, mock_client):
        result = describe_source(mock_client, "src-1")
        assert result["summary"] == "Test summary"
        assert result["keywords"] == ["a", "b"]

    def test_empty_result_raises(self, mock_client):
        mock_client.get_source_guide.return_value = None
        with pytest.raises(ServiceError, match="No description returned"):
            describe_source(mock_client, "src-1")


class TestGetSourceContent:
    """Test get_source_content function."""

    def test_success(self, mock_client):
        result = get_source_content(mock_client, "src-1")
        assert result["content"] == "Hello world"
        assert result["title"] == "Test Source"
        assert result["source_type"] == "url"
        assert result["char_count"] == 11

    def test_empty_result_raises(self, mock_client):
        mock_client.get_source_fulltext.return_value = None
        with pytest.raises(ServiceError, match="No content returned"):
            get_source_content(mock_client, "src-1")

    def test_waits_until_indexed_content_is_available(self, mock_client, monkeypatch):
        mock_client.get_source_fulltext.side_effect = [
            {"content": "", "title": "Pending", "type": "text"},
            {"content": "Ready", "title": "Indexed", "type": "text"},
        ]
        sleeps = []
        monkeypatch.setattr(
            "notebooklm_tools.services.sources.time.sleep",
            sleeps.append,
        )

        result = get_source_content(
            mock_client,
            "src-1",
            wait=True,
            wait_timeout=10,
            poll_interval=0.25,
        )

        assert result["content"] == "Ready"
        assert mock_client.get_source_fulltext.call_count == 2
        assert sleeps == [0.25]

    def test_wait_timeout_has_stable_debug_code(self, mock_client):
        mock_client.get_source_fulltext.return_value = None

        with pytest.raises(ServiceError) as exc_info:
            get_source_content(mock_client, "src-1", wait=True, wait_timeout=0)

        assert exc_info.value.debug_code == "source_not_ready"
        assert exc_info.value.hint is not None

    def test_rejects_invalid_poll_interval(self, mock_client):
        with pytest.raises(ValidationError, match="poll_interval"):
            get_source_content(mock_client, "src-1", wait=True, poll_interval=0)


class TestAddSources:
    """Test add_sources (bulk) function."""

    def test_batch_url_sources(self, mock_client):
        mock_client.add_url_sources.return_value = [
            {"id": "s1", "title": "Example"},
            {"id": "s2", "title": "Example Org"},
        ]
        result = add_sources(
            mock_client,
            "nb-1",
            [
                {"source_type": "url", "url": "https://example.com"},
                {"source_type": "url", "url": "https://example.org"},
            ],
        )
        assert result["added_count"] == 2
        assert len(result["results"]) == 2
        assert result["results"][0]["source_id"] == "s1"
        assert result["results"][1]["source_id"] == "s2"
        # Should call batch method once, not individual add_url_source
        mock_client.add_url_sources.assert_called_once()
        mock_client.add_url_source.assert_not_called()

    def test_mixed_types_batches_urls(self, mock_client):
        """URL sources are batched; text sources fall back to individual calls."""
        mock_client.add_url_sources.return_value = [
            {"id": "s1", "title": "Example"},
        ]
        result = add_sources(
            mock_client,
            "nb-1",
            [
                {"source_type": "url", "url": "https://example.com"},
                {"source_type": "text", "text": "hello world"},
            ],
        )
        assert result["added_count"] == 2
        mock_client.add_url_sources.assert_called_once()
        mock_client.add_text_source.assert_called_once()

    def test_empty_list_raises(self, mock_client):
        with pytest.raises(ValidationError, match="No sources provided"):
            add_sources(mock_client, "nb-1", [])

    def test_invalid_source_type_raises(self, mock_client):
        with pytest.raises(ValidationError, match="Unknown source type"):
            add_sources(
                mock_client,
                "nb-1",
                [
                    {"source_type": "podcast", "url": "https://example.com"},
                ],
            )

    def test_url_missing_raises(self, mock_client):
        with pytest.raises(ValidationError, match="url is required"):
            add_sources(
                mock_client,
                "nb-1",
                [
                    {"source_type": "url"},
                ],
            )

    def test_batch_no_id_raises_service_error(self, mock_client):
        mock_client.add_url_sources.return_value = [{}]
        with pytest.raises(ServiceError, match="no ID returned"):
            add_sources(
                mock_client,
                "nb-1",
                [
                    {"source_type": "url", "url": "https://example.com"},
                ],
            )

    def test_batch_api_error_wraps(self, mock_client):
        mock_client.add_url_sources.side_effect = RuntimeError("boom")
        with pytest.raises(ServiceError, match="Failed to batch-add"):
            add_sources(
                mock_client,
                "nb-1",
                [
                    {"source_type": "url", "url": "https://example.com"},
                ],
            )

    def test_wait_forwarded(self, mock_client):
        mock_client.add_url_sources.return_value = [
            {"id": "s1", "title": "Example"},
        ]
        add_sources(
            mock_client,
            "nb-1",
            [
                {"source_type": "url", "url": "https://example.com"},
            ],
            wait=True,
            wait_timeout=60,
        )
        mock_client.add_url_sources.assert_called_once_with(
            "nb-1",
            ["https://example.com"],
            wait=True,
            wait_timeout=60,
        )


class TestDeleteSources:
    """Test delete_sources (bulk) function."""

    def test_batch_delete(self, mock_client):
        mock_client.delete_sources.return_value = True
        delete_sources(mock_client, ["s1", "s2", "s3"])
        mock_client.delete_sources.assert_called_once_with(["s1", "s2", "s3"])

    def test_empty_list_raises(self, mock_client):
        with pytest.raises(ValidationError, match="No source IDs"):
            delete_sources(mock_client, [])

    def test_falsy_result_raises(self, mock_client):
        mock_client.delete_sources.return_value = False
        with pytest.raises(ServiceError, match="Bulk delete returned falsy"):
            delete_sources(mock_client, ["s1"])

    def test_api_error(self, mock_client):
        mock_client.delete_sources.side_effect = RuntimeError("fail")
        with pytest.raises(ServiceError, match="Failed to delete"):
            delete_sources(mock_client, ["s1"])
