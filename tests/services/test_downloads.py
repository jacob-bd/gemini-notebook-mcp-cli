"""Tests for services.downloads module."""

import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from notebooklm_tools.core.errors import (
    ArtifactDownloadError,
    ArtifactNotReadyError,
    ClientAuthenticationError,
)
from notebooklm_tools.services.downloads import (
    STREAMING_TYPES,
    VALID_ARTIFACT_TYPES,
    VALID_OUTPUT_FORMATS,
    download_all,
    download_all_notebooks,
    download_async,
    download_sync,
    get_default_extension,
    sanitize_filename,
    validate_artifact_type,
    validate_audio_extension,
    validate_output_format,
    validate_output_path,
)
from notebooklm_tools.services.errors import ServiceError, ValidationError


@pytest.fixture
def mock_client():
    client = MagicMock()
    # Set up async methods
    client.download_audio = AsyncMock(return_value="/tmp/audio.m4a")
    client.download_video = AsyncMock(return_value="/tmp/video.mp4")
    client.download_slide_deck = AsyncMock(return_value="/tmp/slides.pdf")
    client.download_infographic = AsyncMock(return_value="/tmp/infographic.png")
    client.download_quiz = AsyncMock(return_value="/tmp/quiz.json")
    client.download_flashcards = AsyncMock(return_value="/tmp/flashcards.json")
    # Sync methods
    client.download_report.return_value = "/tmp/report.md"
    client.download_mind_map.return_value = "/tmp/mindmap.json"
    client.download_data_table.return_value = "/tmp/table.csv"
    client.download_file.return_value = "/tmp/analysis.pdf"
    return client


class TestValidateArtifactType:
    """Test validate_artifact_type function."""

    @pytest.mark.parametrize("artifact_type", VALID_ARTIFACT_TYPES)
    def test_valid_types_pass(self, artifact_type):
        validate_artifact_type(artifact_type)  # should not raise

    def test_invalid_type_raises_validation_error(self):
        with pytest.raises(ValidationError, match="Unknown artifact type"):
            validate_artifact_type("podcast")


class TestValidateOutputFormat:
    """Test validate_output_format function."""

    @pytest.mark.parametrize("fmt", VALID_OUTPUT_FORMATS)
    def test_valid_formats_pass(self, fmt):
        validate_output_format(fmt)  # should not raise

    def test_invalid_format_raises_validation_error(self):
        with pytest.raises(ValidationError, match="Invalid output format"):
            validate_output_format("pdf")


class TestValidateOutputPath:
    def test_download_directory_unset_preserves_existing_behavior(self, monkeypatch, tmp_path):
        monkeypatch.delenv("NOTEBOOKLM_DOWNLOAD_DIR", raising=False)

        validate_output_path(str(tmp_path / ".cache" / "artifact.md"))

    def test_configured_download_directory_rejects_outside_path(self, monkeypatch, tmp_path):
        download_dir = tmp_path / "downloads"
        download_dir.mkdir()
        monkeypatch.setenv("NOTEBOOKLM_DOWNLOAD_DIR", str(download_dir))

        with pytest.raises(ValidationError, match="outside download directory"):
            validate_output_path(str(tmp_path / "outside" / "artifact.md"))

    def test_configured_download_directory_allows_contained_path(self, monkeypatch, tmp_path):
        download_dir = tmp_path / "downloads"
        download_dir.mkdir()
        monkeypatch.setenv("NOTEBOOKLM_DOWNLOAD_DIR", str(download_dir))

        validate_output_path(str(download_dir / "artifact.md"))

    def test_configured_download_directory_keeps_sensitive_path_checks(self, monkeypatch, tmp_path):
        download_dir = tmp_path / "downloads"
        download_dir.mkdir()
        monkeypatch.setenv("NOTEBOOKLM_DOWNLOAD_DIR", str(download_dir))

        with pytest.raises(ValidationError, match="sensitive directory"):
            validate_output_path(str(download_dir / ".ssh" / "artifact.md"))


class TestGetDefaultExtension:
    """Test get_default_extension function."""

    def test_audio_extension(self):
        assert get_default_extension("audio") == "m4a"

    def test_report_extension(self):
        assert get_default_extension("report") == "md"

    def test_quiz_default_json(self):
        assert get_default_extension("quiz") == "json"

    def test_quiz_markdown(self):
        assert get_default_extension("quiz", "markdown") == "md"

    def test_quiz_html(self):
        assert get_default_extension("quiz", "html") == "html"

    def test_flashcards_markdown(self):
        assert get_default_extension("flashcards", "markdown") == "md"


class TestDownloadSync:
    """Test download_sync for non-streaming artifacts."""

    def test_download_report(self, mock_client):
        result = download_sync(mock_client, "nb-1", "report", "/tmp/report.md")
        assert result["artifact_type"] == "report"
        assert result["path"] == "/tmp/report.md"

    def test_download_mind_map(self, mock_client):
        result = download_sync(mock_client, "nb-1", "mind_map", "/tmp/mm.json")
        assert result["path"] == "/tmp/mindmap.json"

    def test_download_data_table(self, mock_client):
        result = download_sync(mock_client, "nb-1", "data_table", "/tmp/t.csv")
        assert result["path"] == "/tmp/table.csv"

    def test_download_generic_file(self, mock_client):
        result = download_sync(mock_client, "nb-1", "file", "/tmp/analysis.md", "file-1")

        assert result == {"artifact_type": "file", "path": "/tmp/analysis.pdf"}
        mock_client.download_file.assert_called_once_with("nb-1", "/tmp/analysis.md", "file-1")

    def test_invalid_type_raises_validation_error(self, mock_client):
        with pytest.raises(ValidationError, match="Unknown"):
            download_sync(mock_client, "nb-1", "podcast", "/tmp/out")

    def test_streaming_type_raises_validation_error(self, mock_client):
        with pytest.raises(ValidationError, match="requires async"):
            download_sync(mock_client, "nb-1", "audio", "/tmp/out")

    def test_api_error_raises_service_error(self, mock_client):
        mock_client.download_report.side_effect = RuntimeError("fail")
        with pytest.raises(ServiceError, match="Failed to download"):
            download_sync(mock_client, "nb-1", "report", "/tmp/out")

    def test_auth_error_surfaces_login_hint(self, mock_client):
        mock_client.download_file.side_effect = ClientAuthenticationError(
            "Download failed: Redirected to login page."
        )
        with pytest.raises(ServiceError) as exc_info:
            download_sync(mock_client, "nb-1", "file", "/tmp/out.bin")
        assert exc_info.value.debug_code == "auth_required"
        assert "nlm login" in exc_info.value.user_message
        assert "nlm login" in (exc_info.value.hint or "")

    def test_falsy_path_raises_service_error(self, mock_client):
        mock_client.download_report.return_value = None
        with pytest.raises(ServiceError, match="returned no path"):
            download_sync(mock_client, "nb-1", "report", "/tmp/out")


class TestDownloadAsync:
    """Test download_async for streaming artifacts."""

    @pytest.mark.asyncio
    async def test_download_audio(self, mock_client):
        result = await download_async(mock_client, "nb-1", "audio", "/tmp/a.m4a")
        assert result["artifact_type"] == "audio"
        assert result["path"] == "/tmp/audio.m4a"

    @pytest.mark.asyncio
    async def test_download_audio_as_video(self, mock_client):
        mock_client.download_audio = AsyncMock(return_value="/tmp/show.mp4")
        result = await download_async(
            mock_client, "nb-1", "audio", "/tmp/show.mp4", audio_format="video"
        )
        assert result["artifact_type"] == "audio"
        assert result["path"] == "/tmp/show.mp4"
        mock_client.download_audio.assert_awaited_once_with(
            "nb-1", "/tmp/show.mp4", None, progress_callback=None, as_video=True
        )

    @pytest.mark.asyncio
    async def test_download_audio_video_rejects_audio_extension(self, mock_client):
        with pytest.raises(ValidationError, match="MP4 video"):
            await download_async(
                mock_client, "nb-1", "audio", "/tmp/show.m4a", audio_format="video"
            )

    @pytest.mark.asyncio
    async def test_download_audio_rejects_invalid_audio_format(self, mock_client):
        with pytest.raises(ValidationError, match="Invalid audio format"):
            await download_async(mock_client, "nb-1", "audio", "/tmp/show.mp4", audio_format="wav")

    @pytest.mark.asyncio
    async def test_download_audio_video_missing_surfaces_clear_service_error(self, mock_client):
        mock_client.download_audio = AsyncMock(
            side_effect=ArtifactDownloadError(
                "audio",
                details="No visualizer video (video/mp4) available for this audio overview",
            )
        )
        with pytest.raises(ServiceError) as exc_info:
            await download_async(
                mock_client, "nb-1", "audio", "/tmp/show.mp4", audio_format="video"
            )
        assert "visualizer video" in exc_info.value.user_message.lower()
        assert "audio_format='audio'" in (exc_info.value.hint or "")

    @pytest.mark.asyncio
    async def test_download_video(self, mock_client):
        result = await download_async(mock_client, "nb-1", "video", "/tmp/v.mp4")
        assert result["path"] == "/tmp/video.mp4"

    @pytest.mark.asyncio
    async def test_download_slide_deck(self, mock_client):
        result = await download_async(mock_client, "nb-1", "slide_deck", "/tmp/s.pdf")
        assert result["path"] == "/tmp/slides.pdf"

    @pytest.mark.asyncio
    async def test_download_infographic(self, mock_client):
        result = await download_async(mock_client, "nb-1", "infographic", "/tmp/i.png")
        assert result["path"] == "/tmp/infographic.png"

    @pytest.mark.asyncio
    async def test_download_quiz_json(self, mock_client):
        result = await download_async(
            mock_client,
            "nb-1",
            "quiz",
            "/tmp/q.json",
            output_format="json",
        )
        assert result["path"] == "/tmp/quiz.json"

    @pytest.mark.asyncio
    async def test_download_flashcards_html(self, mock_client):
        result = await download_async(
            mock_client,
            "nb-1",
            "flashcards",
            "/tmp/f.html",
            output_format="html",
        )
        assert result["path"] == "/tmp/flashcards.json"

    @pytest.mark.asyncio
    async def test_invalid_type_raises_validation_error(self, mock_client):
        with pytest.raises(ValidationError, match="Unknown"):
            await download_async(mock_client, "nb-1", "podcast", "/tmp/out")

    @pytest.mark.asyncio
    async def test_invalid_format_for_quiz_raises_validation_error(self, mock_client):
        with pytest.raises(ValidationError, match="Invalid output format"):
            await download_async(
                mock_client,
                "nb-1",
                "quiz",
                "/tmp/out",
                output_format="pdf",
            )

    @pytest.mark.asyncio
    async def test_api_error_raises_service_error(self, mock_client):
        mock_client.download_audio = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(ServiceError, match="Failed to download"):
            await download_async(mock_client, "nb-1", "audio", "/tmp/out")

    @pytest.mark.asyncio
    async def test_auth_error_surfaces_login_hint_without_waiting(self, mock_client):
        mock_client.download_audio = AsyncMock(
            side_effect=ClientAuthenticationError("Download failed: Redirected to login page.")
        )
        with pytest.raises(ServiceError) as exc_info:
            await download_async(
                mock_client,
                "nb-1",
                "audio",
                "/tmp/out.m4a",
                wait=True,
                wait_timeout=10.0,
                poll_interval=0.01,
            )
        assert exc_info.value.debug_code == "auth_required"
        assert "nlm login" in exc_info.value.user_message
        assert "nlm login" in (exc_info.value.hint or "")
        mock_client.download_audio.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_audio_propagation_error_has_specific_user_message(self, mock_client):
        error = ArtifactDownloadError(
            "audio",
            details="media download URL is still propagating; retry in a few minutes",
        )
        mock_client.download_audio = AsyncMock(side_effect=error)

        with pytest.raises(ServiceError) as exc_info:
            await download_async(mock_client, "nb-1", "audio", "/tmp/out.m4a")

        assert "may still be propagating" in exc_info.value.user_message
        assert "unavailable" in exc_info.value.user_message
        assert "verify artifact access" in exc_info.value.hint

    @pytest.mark.asyncio
    async def test_falsy_path_raises_service_error(self, mock_client):
        mock_client.download_audio = AsyncMock(return_value=None)
        with pytest.raises(ServiceError, match="returned no path"):
            await download_async(mock_client, "nb-1", "audio", "/tmp/out")

    @pytest.mark.asyncio
    async def test_waits_for_propagating_artifact(self, mock_client, monkeypatch):
        propagation_error = ArtifactDownloadError(
            "audio",
            details="media download URL is still propagating; retry shortly",
        )
        mock_client.download_audio = AsyncMock(side_effect=[propagation_error, "/tmp/audio.m4a"])
        sleep = AsyncMock()
        monkeypatch.setattr("notebooklm_tools.services.downloads.asyncio.sleep", sleep)

        result = await download_async(
            mock_client,
            "nb-1",
            "audio",
            "/tmp/out.m4a",
            wait=True,
            wait_timeout=10,
            poll_interval=0.25,
        )

        assert result["path"] == "/tmp/audio.m4a"
        assert mock_client.download_audio.await_count == 2
        sleep.assert_awaited_once_with(0.25)

    @pytest.mark.asyncio
    async def test_wait_timeout_has_stable_debug_code(self, mock_client):
        mock_client.download_audio = AsyncMock(return_value=None)

        with pytest.raises(ServiceError) as exc_info:
            await download_async(
                mock_client,
                "nb-1",
                "audio",
                "/tmp/out.m4a",
                wait=True,
                wait_timeout=0,
            )

        assert exc_info.value.debug_code == "artifact_not_ready"
        assert exc_info.value.hint is not None

    @pytest.mark.asyncio
    async def test_non_transient_error_is_not_retried(self, mock_client, monkeypatch):
        mock_client.download_audio = AsyncMock(side_effect=RuntimeError("denied"))
        sleep = AsyncMock()
        monkeypatch.setattr("notebooklm_tools.services.downloads.asyncio.sleep", sleep)

        with pytest.raises(ServiceError, match="Failed to download"):
            await download_async(
                mock_client,
                "nb-1",
                "audio",
                "/tmp/out.m4a",
                wait=True,
            )

        assert mock_client.download_audio.await_count == 1
        sleep.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_progress_callback_passed_through(self, mock_client):
        cb = MagicMock()
        await download_async(
            mock_client,
            "nb-1",
            "audio",
            "/tmp/a.m4a",
            progress_callback=cb,
        )
        # Verify the callback was passed to the client method
        mock_client.download_audio.assert_called_once_with(
            "nb-1",
            "/tmp/a.m4a",
            None,
            progress_callback=cb,
        )

    @pytest.mark.asyncio
    async def test_download_report_via_async(self, mock_client):
        """Issue #107: report must be downloadable via download_async."""
        result = await download_async(mock_client, "nb-1", "report", "/tmp/r.md")
        assert result["artifact_type"] == "report"
        assert result["path"] == "/tmp/report.md"
        mock_client.download_report.assert_called_once_with("nb-1", "/tmp/r.md", None)

    @pytest.mark.asyncio
    async def test_download_mind_map_via_async(self, mock_client):
        """Issue #107: mind_map must be downloadable via download_async."""
        result = await download_async(mock_client, "nb-1", "mind_map", "/tmp/mm.json")
        assert result["artifact_type"] == "mind_map"
        assert result["path"] == "/tmp/mindmap.json"
        mock_client.download_mind_map.assert_called_once_with("nb-1", "/tmp/mm.json", None)

    @pytest.mark.asyncio
    async def test_download_data_table_via_async(self, mock_client):
        """Issue #107: data_table must be downloadable via download_async."""
        result = await download_async(mock_client, "nb-1", "data_table", "/tmp/dt.csv")
        assert result["artifact_type"] == "data_table"
        assert result["path"] == "/tmp/table.csv"
        mock_client.download_data_table.assert_called_once_with("nb-1", "/tmp/dt.csv", None)

    @pytest.mark.asyncio
    async def test_download_xlsx_data_table_via_async(self, mock_client):
        """Issue #305: type-10 XLSX exports use the data-table downloader."""
        result = await download_async(mock_client, "nb-1", "data_table_xlsx", "/tmp/dt.xlsx")
        assert result["artifact_type"] == "data_table_xlsx"
        assert result["path"] == "/tmp/table.csv"
        mock_client.download_data_table.assert_called_once_with("nb-1", "/tmp/dt.xlsx", None)

    @pytest.mark.asyncio
    async def test_download_generic_file_via_async(self, mock_client):
        result = await download_async(
            mock_client, "nb-1", "file", "/tmp/analysis.md", artifact_id="file-1"
        )

        assert result == {"artifact_type": "file", "path": "/tmp/analysis.pdf"}
        mock_client.download_file.assert_called_once_with("nb-1", "/tmp/analysis.md", "file-1")


class TestValidateAudioExtension:
    """Test validate_audio_extension — Issue #185."""

    @pytest.mark.parametrize("ext", [".mp3", ".wav", ".ogg", ".flac", ".aiff", ".wma"])
    def test_mismatched_extensions_rejected(self, ext):
        with pytest.raises(ValidationError, match="cannot honor"):
            validate_audio_extension(f"/tmp/podcast{ext}")

    @pytest.mark.parametrize("ext", [".m4a", ".mp4", ".m4b"])
    def test_compatible_extensions_pass(self, ext):
        validate_audio_extension(f"/tmp/podcast{ext}")  # should not raise

    def test_no_extension_passes(self):
        validate_audio_extension("/tmp/podcast")  # should not raise

    def test_case_insensitive(self):
        with pytest.raises(ValidationError, match="cannot honor"):
            validate_audio_extension("/tmp/podcast.MP3")

    @pytest.mark.asyncio
    async def test_download_audio_rejects_mp3_async(self, mock_client):
        """Issue #185: download_async must reject .mp3 for audio."""
        with pytest.raises(ValidationError, match="cannot honor"):
            await download_async(mock_client, "nb-1", "audio", "/tmp/out.mp3")

    def test_download_audio_rejects_mp3_sync(self, mock_client):
        """Issue #185: download_sync must also reject .mp3 for audio."""
        with pytest.raises(ValidationError, match="cannot honor"):
            download_sync(mock_client, "nb-1", "audio", "/tmp/out.mp3")


class TestSanitizeFilename:
    """Test sanitize_filename function."""

    def test_invalid_chars_replaced(self):
        assert sanitize_filename('a<b>c:d"e/f\\g|h?i*j') == "a_b_c_d_e_f_g_h_i_j"

    def test_whitespace_collapsed(self):
        assert sanitize_filename("  My   Report\ttitle ") == "My Report title"

    def test_empty_returns_fallback(self):
        assert sanitize_filename("", fallback="report") == "report"

    def test_whitespace_only_returns_fallback(self):
        assert sanitize_filename("   ", fallback="report") == "report"

    def test_truncates_long_names(self):
        assert len(sanitize_filename("x" * 500)) == 80

    def test_trailing_dots_stripped(self):
        assert sanitize_filename("notes...") == "notes"

    def test_windows_reserved_names_prefixed(self):
        assert sanitize_filename("CON") == "_CON"


def _artifact(**overrides):
    base = {
        "artifact_id": "art-1",
        "type": "report",
        "title": "My Artifact",
        "status": "completed",
    }
    base.update(overrides)
    return base


def _echo_path_sync(notebook_id, output_path, artifact_id=None, *args, **kwargs):
    Path(output_path).write_text("downloaded", encoding="utf-8")
    return output_path


async def _echo_path_async(notebook_id, output_path, artifact_id=None, *args, **kwargs):
    Path(output_path).write_text("downloaded", encoding="utf-8")
    return output_path


@pytest.fixture
def bulk_client():
    """Client whose download methods return the requested output path."""
    client = MagicMock()
    for name in (
        "download_audio",
        "download_video",
        "download_slide_deck",
        "download_infographic",
        "download_quiz",
        "download_flashcards",
    ):
        setattr(client, name, AsyncMock(side_effect=_echo_path_async))
    for name in ("download_report", "download_mind_map", "download_data_table", "download_file"):
        getattr(client, name).side_effect = _echo_path_sync
    return client


def _patch_lookups(monkeypatch, artifacts, title="My Notebook"):
    monkeypatch.setattr(
        "notebooklm_tools.services.downloads.get_studio_status",
        lambda client, nb: {
            "artifacts": artifacts,
            "total": len(artifacts),
            "completed": sum(1 for a in artifacts if a.get("status") == "completed"),
            "in_progress": sum(1 for a in artifacts if a.get("status") == "in_progress"),
        },
    )
    monkeypatch.setattr(
        "notebooklm_tools.services.downloads.get_notebook",
        lambda client, nb: {"notebook_id": nb, "title": title},
    )


class TestDownloadAll:
    """Test download_all — bulk download into a per-notebook directory."""

    @pytest.mark.asyncio
    async def test_downloads_all_completed_artifacts(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(
            monkeypatch,
            [
                _artifact(artifact_id="a1", type="video", title="Overview Video"),
                _artifact(artifact_id="a2", type="report", title="Briefing"),
                _artifact(artifact_id="a3", type="mind_map", title="Map"),
                _artifact(artifact_id="a4", type="slide_deck", title="Deck"),
            ],
        )
        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        assert result["downloaded"] == 4
        assert result["failed"] == 0
        assert result["skipped"] == []
        assert result["notebook_title"] == "My Notebook"
        assert result["output_dir"] == str(tmp_path / "My Notebook")
        paths = {item["artifact_type"]: item["path"] for item in result["items"]}
        assert paths["video"].endswith("Overview Video.mp4")
        assert paths["report"].endswith("Briefing.md")
        assert paths["mind_map"].endswith("Map.json")
        assert paths["slide_deck"].endswith("Deck.pdf")
        assert (tmp_path / "My Notebook").is_dir()

    @pytest.mark.asyncio
    async def test_downloads_interactive_report_as_markdown(
        self, bulk_client, monkeypatch, tmp_path
    ):
        _patch_lookups(
            monkeypatch,
            [_artifact(artifact_id="ir1", type="interactive_report", title="Lesson")],
        )
        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        assert result["downloaded"] == 1
        assert result["skipped"] == []
        assert result["items"][0]["path"].endswith("Lesson.md")
        assert bulk_client.download_report.call_args.args[2] == "ir1"

    @pytest.mark.asyncio
    async def test_downloads_xlsx_data_table_with_xlsx_extension(
        self, bulk_client, monkeypatch, tmp_path
    ):
        _patch_lookups(
            monkeypatch,
            [
                _artifact(
                    artifact_id="xlsx-1",
                    type="data_table_xlsx",
                    title="Excel Table",
                    download_filename="sawn-lumber-design.xlsx",
                )
            ],
        )

        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        assert result["downloaded"] == 1
        assert result["items"][0]["artifact_type"] == "data_table_xlsx"
        assert result["items"][0]["path"].endswith("sawn-lumber-design.xlsx")

    @pytest.mark.asyncio
    async def test_downloads_generic_file_with_export_filename(
        self, bulk_client, monkeypatch, tmp_path
    ):
        _patch_lookups(
            monkeypatch,
            [
                _artifact(
                    artifact_id="file-1",
                    type="file",
                    title="Generated analysis",
                    download_filename="analysis.md",
                    mime_type="text/markdown",
                )
            ],
        )

        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        assert result["downloaded"] == 1
        assert result["items"][0]["artifact_type"] == "file"
        assert result["items"][0]["path"].endswith("analysis.md")
        bulk_client.download_file.assert_called_once_with(
            "nb-1",
            str(tmp_path / "My Notebook" / "analysis.md"),
            "file-1",
        )

    @pytest.mark.asyncio
    async def test_deduplicates_duplicate_xlsx_filenames(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(
            monkeypatch,
            [
                _artifact(
                    artifact_id="xlsx-1",
                    type="data_table_xlsx",
                    title="First",
                    download_filename="same.xlsx",
                ),
                _artifact(
                    artifact_id="xlsx-2",
                    type="data_table_xlsx",
                    title="Second",
                    download_filename="same.xlsx",
                ),
            ],
        )

        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        names = sorted(Path(item["path"]).name for item in result["items"])
        assert names == ["same.xlsx", "same_2.xlsx"]

    @pytest.mark.asyncio
    async def test_skips_non_completed_artifacts(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(
            monkeypatch,
            [
                _artifact(type="video", status="in_progress"),
                _artifact(type="audio", status="failed"),
            ],
        )
        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        assert result["downloaded"] == 0
        assert result["failed"] == 0
        assert len(result["skipped"]) == 2
        assert "not completed" in result["skipped"][0]["reason"]

    @pytest.mark.asyncio
    async def test_types_filter(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(
            monkeypatch,
            [
                _artifact(artifact_id="a1", type="video"),
                _artifact(artifact_id="a2", type="report"),
            ],
        )
        result = await download_all(bulk_client, "nb-1", str(tmp_path), artifact_types=["report"])

        assert result["downloaded"] == 1
        assert result["items"][0]["artifact_type"] == "report"
        assert result["skipped"][0]["reason"] == "type not requested"

    @pytest.mark.asyncio
    async def test_invalid_type_filter_raises(self, bulk_client, tmp_path):
        with pytest.raises(ValidationError, match="Unknown artifact type"):
            await download_all(bulk_client, "nb-1", str(tmp_path), artifact_types=["podcast"])

    @pytest.mark.asyncio
    async def test_one_failure_does_not_stop_others(self, bulk_client, monkeypatch, tmp_path):
        bulk_client.download_video = AsyncMock(side_effect=RuntimeError("boom"))
        _patch_lookups(
            monkeypatch,
            [
                _artifact(artifact_id="a1", type="video", title="Video"),
                _artifact(artifact_id="a2", type="report", title="Report"),
            ],
        )
        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        assert result["downloaded"] == 1
        assert result["failed"] == 1
        failed = [item for item in result["items"] if not item["success"]]
        assert failed[0]["artifact_type"] == "video"
        assert failed[0]["error"]

    @pytest.mark.asyncio
    async def test_filename_collision_deduped(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(
            monkeypatch,
            [
                _artifact(artifact_id="a1", type="report", title="Same"),
                _artifact(artifact_id="a2", type="report", title="Same"),
            ],
        )
        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        names = sorted(
            item["path"].replace("\\", "/").rsplit("/", 1)[1] for item in result["items"]
        )
        assert names == ["Same.md", "Same_2.md"]

    @pytest.mark.asyncio
    async def test_directory_falls_back_to_notebook_id(self, bulk_client, monkeypatch, tmp_path):
        monkeypatch.setattr(
            "notebooklm_tools.services.downloads.get_studio_status",
            lambda client, nb: {"artifacts": [], "total": 0, "completed": 0, "in_progress": 0},
        )

        def _raise(client, nb):
            raise ServiceError("nope")

        monkeypatch.setattr("notebooklm_tools.services.downloads.get_notebook", _raise)
        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        assert result["notebook_title"] == "nb-1"
        assert result["output_dir"] == str(tmp_path / "nb-1")

    @pytest.mark.asyncio
    async def test_slide_format_pptx_extension(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(monkeypatch, [_artifact(artifact_id="a1", type="slide_deck", title="Deck")])
        result = await download_all(bulk_client, "nb-1", str(tmp_path), slide_deck_format="pptx")

        assert result["items"][0]["path"].endswith("Deck.pptx")

    @pytest.mark.asyncio
    async def test_invalid_slide_format_raises(self, bulk_client, tmp_path):
        with pytest.raises(ValidationError, match="slide deck format"):
            await download_all(bulk_client, "nb-1", str(tmp_path), slide_deck_format="keynote")

    @pytest.mark.asyncio
    async def test_artifact_ids_passed_through(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(monkeypatch, [_artifact(artifact_id="mm-7", type="mind_map", title="Map")])
        await download_all(bulk_client, "nb-1", str(tmp_path))

        args = bulk_client.download_mind_map.call_args
        assert args[0][0] == "nb-1"
        assert args[0][2] == "mm-7"

    @pytest.mark.asyncio
    async def test_skip_existing_skips_present_files(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(
            monkeypatch,
            [
                _artifact(artifact_id="a1", type="report", title="Existing"),
                _artifact(artifact_id="a2", type="report", title="Fresh"),
            ],
        )
        nb_dir = tmp_path / "My Notebook"
        nb_dir.mkdir()
        (nb_dir / "Existing.md").write_text("old content", encoding="utf-8")

        result = await download_all(bulk_client, "nb-1", str(tmp_path), skip_existing=True)

        assert result["downloaded"] == 1
        assert result["items"][0]["title"] == "Fresh"
        assert result["skipped"][0]["reason"] == "already downloaded"
        assert (nb_dir / "Existing.md").read_text(encoding="utf-8") == "old content"

    @pytest.mark.asyncio
    async def test_skip_existing_preserves_concurrent_destination(
        self, bulk_client, monkeypatch, tmp_path
    ):
        _patch_lookups(monkeypatch, [_artifact(type="report", title="Report")])
        destination = tmp_path / "My Notebook" / "Report.md"

        def competing_download(notebook_id, output_path, artifact_id):
            Path(output_path).write_text("our bytes", encoding="utf-8")
            destination.write_text("other writer", encoding="utf-8")
            return output_path

        bulk_client.download_report.side_effect = competing_download
        result = await download_all(bulk_client, "nb-1", str(tmp_path), skip_existing=True)

        assert result["downloaded"] == 0
        assert result["failed"] == 0
        assert result["skipped"][0]["reason"] == "already downloaded"
        assert destination.read_text(encoding="utf-8") == "other writer"
        assert list(destination.parent.iterdir()) == [destination]

    @pytest.mark.parametrize("filename", ["analysis.md", "analysis.bin"])
    @pytest.mark.asyncio
    async def test_skip_existing_publishes_actual_viewer_pdf(
        self, bulk_client, monkeypatch, tmp_path, filename
    ):
        _patch_lookups(
            monkeypatch,
            [_artifact(artifact_id="file-1", type="file", download_filename=filename)],
        )

        def download_viewer_pdf(notebook_id, output_path, artifact_id):
            actual = Path(output_path).with_suffix(".pdf")
            actual.write_bytes(b"%PDF-synthetic")
            return str(actual)

        bulk_client.download_file.side_effect = download_viewer_pdf
        result = await download_all(bulk_client, "nb-1", str(tmp_path), skip_existing=True)

        expected = tmp_path / "My Notebook" / "analysis.pdf"
        assert result["downloaded"] == 1
        assert result["failed"] == 0
        assert result["skipped"] == []
        assert result["items"][0]["path"] == str(expected)
        assert expected.read_bytes() == b"%PDF-synthetic"
        assert list(expected.parent.iterdir()) == [expected]

    @pytest.mark.asyncio
    async def test_skip_existing_preserves_actual_pdf_name_collision(
        self, bulk_client, monkeypatch, tmp_path
    ):
        _patch_lookups(
            monkeypatch,
            [_artifact(artifact_id="file-1", type="file", download_filename="analysis.md")],
        )
        directory = tmp_path / "My Notebook"
        directory.mkdir()
        expected = directory / "analysis.pdf"
        expected.write_text("other writer", encoding="utf-8")

        def download_viewer_pdf(notebook_id, output_path, artifact_id):
            actual = Path(output_path).with_suffix(".pdf")
            actual.write_bytes(b"%PDF-synthetic")
            return str(actual)

        bulk_client.download_file.side_effect = download_viewer_pdf
        result = await download_all(bulk_client, "nb-1", str(tmp_path), skip_existing=True)
        assert result["downloaded"] == 0
        assert result["failed"] == 0
        assert len(result["skipped"]) == 1
        assert expected.read_text(encoding="utf-8") == "other writer"
        assert list(directory.iterdir()) == [expected]

    @pytest.mark.asyncio
    async def test_skip_existing_rejects_external_download_result(
        self, bulk_client, monkeypatch, tmp_path
    ):
        _patch_lookups(
            monkeypatch,
            [_artifact(artifact_id="file-1", type="file", download_filename="analysis.md")],
        )
        outside = tmp_path / "unrelated.pdf"
        outside.write_bytes(b"external bytes")
        bulk_client.download_file.side_effect = lambda nb, output_path, artifact_id: str(outside)
        result = await download_all(bulk_client, "nb-1", str(tmp_path), skip_existing=True)
        assert result["downloaded"] == 0
        assert result["failed"] == 1
        assert outside.read_bytes() == b"external bytes"
        assert list((tmp_path / "My Notebook").iterdir()) == []

    @pytest.mark.parametrize("returned_path", ["relative", "missing"])
    @pytest.mark.asyncio
    async def test_skip_existing_rejects_invalid_staged_result(
        self, bulk_client, monkeypatch, tmp_path, returned_path
    ):
        _patch_lookups(
            monkeypatch,
            [_artifact(artifact_id="file-1", type="file", download_filename="analysis.md")],
        )

        def bad_download(notebook_id, output_path, artifact_id):
            if returned_path == "relative":
                return "analysis.pdf"
            return str(Path(output_path).with_suffix(".pdf"))

        bulk_client.download_file.side_effect = bad_download
        result = await download_all(bulk_client, "nb-1", str(tmp_path), skip_existing=True)
        assert result["downloaded"] == 0
        assert result["failed"] == 1
        assert result["skipped"] == []
        assert list((tmp_path / "My Notebook").iterdir()) == []

    @pytest.mark.asyncio
    async def test_skip_existing_publication_permission_failure(
        self, bulk_client, monkeypatch, tmp_path
    ):
        _patch_lookups(
            monkeypatch,
            [_artifact(artifact_id="file-1", type="file", download_filename="analysis.md")],
        )
        bulk_client.download_file.side_effect = _echo_path_sync

        def denied(*args):
            raise PermissionError("simulated publication denied")

        monkeypatch.setattr(
            "notebooklm_tools.services.downloads.os." + ("rename" if os.name == "nt" else "link"),
            denied,
        )
        result = await download_all(bulk_client, "nb-1", str(tmp_path), skip_existing=True)
        assert result["downloaded"] == 0
        assert result["failed"] == 1
        assert result["skipped"] == []
        assert list((tmp_path / "My Notebook").iterdir()) == []

    @pytest.mark.asyncio
    async def test_skip_existing_preserves_dangling_pdf_symlink(
        self, bulk_client, monkeypatch, tmp_path
    ):
        if os.name == "nt":
            pytest.skip("POSIX symlink publication test")
        _patch_lookups(
            monkeypatch,
            [_artifact(artifact_id="file-1", type="file", download_filename="analysis.md")],
        )
        directory = tmp_path / "My Notebook"
        directory.mkdir()
        destination = directory / "analysis.pdf"
        destination.symlink_to("missing-target.pdf")

        def download_viewer_pdf(notebook_id, output_path, artifact_id):
            actual = Path(output_path).with_suffix(".pdf")
            actual.write_bytes(b"%PDF-synthetic")
            return str(actual)

        bulk_client.download_file.side_effect = download_viewer_pdf
        result = await download_all(bulk_client, "nb-1", str(tmp_path), skip_existing=True)
        assert result["downloaded"] == 0
        assert result["failed"] == 0
        assert len(result["skipped"]) == 1
        assert destination.is_symlink()
        assert not destination.exists()
        assert list(directory.iterdir()) == [destination]

    @pytest.mark.asyncio
    async def test_skip_existing_cleans_failed_staging(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(monkeypatch, [_artifact(type="report", title="Report")])

        def failed_download(notebook_id, output_path, artifact_id):
            Path(output_path).write_text("partial", encoding="utf-8")
            raise RuntimeError("transfer failed")

        bulk_client.download_report.side_effect = failed_download
        result = await download_all(bulk_client, "nb-1", str(tmp_path), skip_existing=True)
        assert result["failed"] == 1
        assert result["downloaded"] == 0
        assert not list((tmp_path / "My Notebook").iterdir())

    @pytest.mark.asyncio
    async def test_without_skip_existing_overwrites(self, bulk_client, monkeypatch, tmp_path):
        _patch_lookups(monkeypatch, [_artifact(artifact_id="a1", type="report", title="Existing")])
        nb_dir = tmp_path / "My Notebook"
        nb_dir.mkdir()
        (nb_dir / "Existing.md").write_text("old content", encoding="utf-8")

        result = await download_all(bulk_client, "nb-1", str(tmp_path))

        assert result["downloaded"] == 1
        assert result["skipped"] == []


def _patch_notebook_list(monkeypatch, notebooks):
    monkeypatch.setattr(
        "notebooklm_tools.services.downloads.list_notebooks",
        lambda client: {"notebooks": notebooks},
    )


class TestDownloadAllNotebooks:
    """Test download_all_notebooks — the account-wide sweep."""

    @pytest.mark.asyncio
    async def test_sweeps_every_notebook(self, bulk_client, monkeypatch, tmp_path):
        _patch_notebook_list(
            monkeypatch,
            [{"id": "nb-1", "title": "First"}, {"id": "nb-2", "title": "Second"}],
        )
        monkeypatch.setattr(
            "notebooklm_tools.services.downloads.get_notebook",
            lambda client, nb: {
                "notebook_id": nb,
                "title": {"nb-1": "First", "nb-2": "Second"}[nb],
            },
        )
        monkeypatch.setattr(
            "notebooklm_tools.services.downloads.get_studio_status",
            lambda client, nb: {
                "artifacts": [_artifact(artifact_id=f"{nb}-a1", type="report", title="Report")],
                "total": 1,
                "completed": 1,
                "in_progress": 0,
            },
        )

        seen: list[tuple[int, int, str]] = []
        result = await download_all_notebooks(
            bulk_client, str(tmp_path), on_notebook=lambda i, n, t: seen.append((i, n, t))
        )

        assert result["total_notebooks"] == 2
        assert result["downloaded"] == 2
        assert result["failed"] == 0
        assert result["errored_notebooks"] == 0
        assert seen == [(1, 2, "First"), (2, 2, "Second")]
        assert (tmp_path / "First" / "Report.md").name == "Report.md"
        assert [nb["notebook_title"] for nb in result["notebooks"]] == ["First", "Second"]

    @pytest.mark.asyncio
    async def test_notebook_error_does_not_stop_sweep(self, bulk_client, monkeypatch, tmp_path):
        _patch_notebook_list(
            monkeypatch,
            [{"id": "nb-bad", "title": "Broken"}, {"id": "nb-ok", "title": "Fine"}],
        )
        monkeypatch.setattr(
            "notebooklm_tools.services.downloads.get_notebook",
            lambda client, nb: {"notebook_id": nb, "title": "Fine" if nb == "nb-ok" else "Broken"},
        )

        def _status(client, nb):
            if nb == "nb-bad":
                raise ServiceError("poll failed", user_message="Could not retrieve studio status.")
            return {
                "artifacts": [_artifact(artifact_id="a1", type="report", title="Report")],
                "total": 1,
                "completed": 1,
                "in_progress": 0,
            }

        monkeypatch.setattr("notebooklm_tools.services.downloads.get_studio_status", _status)

        result = await download_all_notebooks(bulk_client, str(tmp_path))

        assert result["errored_notebooks"] == 1
        assert result["downloaded"] == 1
        bad = next(nb for nb in result["notebooks"] if nb["notebook_id"] == "nb-bad")
        assert bad["error"] == "Could not retrieve studio status."

    @pytest.mark.asyncio
    async def test_invalid_type_raises_before_listing(self, bulk_client, tmp_path):
        with pytest.raises(ValidationError, match="Unknown artifact type"):
            await download_all_notebooks(bulk_client, str(tmp_path), artifact_types=["podcast"])


class TestComicDownloadService:
    def test_comic_is_streaming_pdf_type(self):
        assert "comic" in VALID_ARTIFACT_TYPES
        assert "comic" in STREAMING_TYPES
        assert get_default_extension("comic") == "pdf"

    async def test_dispatches_to_download_comic(self, mock_client):
        mock_client.download_comic = AsyncMock(return_value="/tmp/comic.pdf")

        result = await download_async(
            mock_client, "nb-1", "comic", "/tmp/comic.pdf", artifact_id="c-1"
        )

        assert result == {"artifact_type": "comic", "path": "/tmp/comic.pdf"}
        mock_client.download_comic.assert_awaited_once()
        assert mock_client.download_comic.await_args.args == ("nb-1", "/tmp/comic.pdf", "c-1")

    async def test_wait_retries_not_ready_then_succeeds(self, mock_client, monkeypatch):
        mock_client.download_comic = AsyncMock(
            side_effect=[ArtifactNotReadyError("comic"), "/tmp/comic.pdf"]
        )
        sleep = AsyncMock()
        monkeypatch.setattr("notebooklm_tools.services.downloads.asyncio.sleep", sleep)

        result = await download_async(
            mock_client, "nb-1", "comic", "/tmp/comic.pdf", wait=True, poll_interval=0.25
        )

        assert result["path"] == "/tmp/comic.pdf"
        assert mock_client.download_comic.await_count == 2
        sleep.assert_awaited_once_with(0.25)

    async def test_generation_failed_is_terminal_even_with_wait(self, mock_client, monkeypatch):
        mock_client.download_comic = AsyncMock(
            side_effect=ArtifactDownloadError("comic", details="generation failed")
        )
        sleep = AsyncMock()
        monkeypatch.setattr("notebooklm_tools.services.downloads.asyncio.sleep", sleep)

        with pytest.raises(ServiceError) as exc_info:
            await download_async(mock_client, "nb-1", "comic", "/tmp/comic.pdf", wait=True)

        assert exc_info.value.debug_code != "artifact_not_ready"
        assert "generation failed" in exc_info.value.user_message
        assert mock_client.download_comic.await_count == 1
        sleep.assert_not_awaited()

    @pytest.mark.parametrize(
        ("artifact_type", "method"),
        [
            ("slide_deck", "download_slide_deck"),
            ("infographic", "download_infographic"),
            ("video", "download_video"),
            ("comic", "download_comic"),
            ("site", "download_site"),
        ],
    )
    async def test_core_not_ready_maps_to_artifact_not_ready(
        self, mock_client, artifact_type, method
    ):
        setattr(mock_client, method, AsyncMock(side_effect=ArtifactNotReadyError(artifact_type)))

        with pytest.raises(ServiceError) as exc_info:
            await download_async(mock_client, "nb-1", artifact_type, "/tmp/out.bin")

        assert exc_info.value.debug_code == "artifact_not_ready"

    async def test_download_site_routes_to_download_site_method(self, mock_client, tmp_path):
        dest = str(tmp_path / "app.html")
        mock_client.download_site = MagicMock(return_value=dest)

        result = await download_async(mock_client, "nb-1", "site", dest, artifact_id="site-1")

        mock_client.download_site.assert_called_once_with("nb-1", dest, "site-1")
        assert result["artifact_type"] == "site"
        assert result["path"] == dest

    def test_download_sync_maps_not_ready_and_generation_failed(self, mock_client, tmp_path):
        dest = str(tmp_path / "app.html")
        mock_client.download_site = MagicMock(side_effect=ArtifactNotReadyError("site"))

        with pytest.raises(ServiceError) as exc_not_ready:
            download_sync(mock_client, "nb-1", "site", dest)
        assert exc_not_ready.value.debug_code == "artifact_not_ready"
        assert "not ready yet" in exc_not_ready.value.user_message

        mock_client.download_site = MagicMock(
            side_effect=ArtifactDownloadError("site", details="generation failed")
        )
        with pytest.raises(ServiceError) as exc_failed:
            download_sync(mock_client, "nb-1", "site", dest)
        assert exc_failed.value.debug_code is None
        assert "generation failed" in exc_failed.value.user_message
        assert exc_failed.value.hint

    async def test_download_all_sanitizes_site_double_amp_and_html_extension(
        self, mock_client, tmp_path
    ):
        mock_client.get_notebook.return_value = ["Demo Notebook"]
        mock_client.poll_studio_status.return_value = [
            {
                "artifact_id": "site-1",
                "type": "site",
                "title": "Math & Brain Arcade",
                "status": "completed",
                "download_filename": "Math__amp__Brain_Arcade",
            }
        ]
        mock_client.download_site = MagicMock(side_effect=lambda nb, out, aid: out)

        result = await download_all(mock_client, "nb-1", output_dir=str(tmp_path))

        assert result["downloaded"] == 1
        saved = Path(result["items"][0]["path"])
        assert saved.name == "Math_and_Brain_Arcade.html"


class TestVisualPageDownloads:
    def test_parse_page_selection_accepts_list_and_ranges(self):
        from notebooklm_tools.services.downloads import parse_page_selection

        assert parse_page_selection(None) is None
        assert parse_page_selection([3, 1, 3]) == [3, 1]
        assert parse_page_selection("2") == [2]
        assert parse_page_selection("1, 3-5, 3") == [1, 3, 4, 5]

    def test_large_ranges_fail_before_expansion(self):
        from notebooklm_tools.services.downloads import (
            MAX_SELECTED_IMAGE_PAGES,
            parse_page_selection,
        )

        assert len(parse_page_selection(f"1-{MAX_SELECTED_IMAGE_PAGES}")) == 1_000
        with pytest.raises(ValidationError, match="At most 1000 image pages"):
            parse_page_selection("1-1000000000")
        with pytest.raises(ValidationError, match="At most 1000 image pages"):
            parse_page_selection(f"1-{MAX_SELECTED_IMAGE_PAGES + 1}")

    def test_large_discrete_page_lists_fail_at_same_limit(self):
        from notebooklm_tools.services.downloads import parse_page_selection

        assert parse_page_selection([3, 1, 3, 2]) == [3, 1, 2]
        with pytest.raises(ValidationError, match="At most 1000 image pages"):
            parse_page_selection(list(range(1, 1002)))
        with pytest.raises(ValidationError, match="At most 1000 image pages"):
            parse_page_selection(",".join(str(n) for n in range(1, 1002)))

    @pytest.mark.parametrize("bad", ["", "0", "-1", "5-2", "abc", "1,,2", [0], [True], []])
    def test_parse_page_selection_rejects_invalid_values(self, bad):
        from notebooklm_tools.services.downloads import parse_page_selection

        with pytest.raises(ValidationError):
            parse_page_selection(bad)

    async def test_download_comic_png_dispatches_to_images_method(self, mock_client, tmp_path):
        out_dir = str(tmp_path / "comic_pages")
        mock_client.download_comic_images = AsyncMock(
            return_value={
                "path": out_dir,
                "files": [f"{out_dir}/page_02.png"],
                "page_count": 5,
                "pages": [
                    {
                        "page": 2,
                        "path": f"{out_dir}/page_02.png",
                        "width": 2688,
                        "height": 1512,
                        "caption": "Page 2",
                    }
                ],
            }
        )

        result = await download_async(
            mock_client,
            "nb-1",
            "comic",
            out_dir,
            artifact_id="c-1",
            comic_format="png",
            pages="2",
        )

        assert result["artifact_type"] == "comic"
        assert result["path"] == out_dir
        assert result["files"] == [f"{out_dir}/page_02.png"]
        assert result["page_count"] == 5
        mock_client.download_comic_images.assert_awaited_once_with(
            "nb-1",
            out_dir,
            "c-1",
            pages=[2],
            progress_callback=None,
            image_format="png",
        )

    async def test_download_comic_jpg_dispatches_to_images_method(self, mock_client, tmp_path):
        out_dir = str(tmp_path / "comic_jpg")
        mock_client.download_comic_images = AsyncMock(
            return_value={
                "path": out_dir,
                "files": [f"{out_dir}/page_02.jpg"],
                "page_count": 5,
                "pages": [
                    {
                        "page": 2,
                        "path": f"{out_dir}/page_02.jpg",
                        "width": 2688,
                        "height": 1512,
                        "caption": "Page 2",
                        "text": "PANEL 1\nScript",
                    }
                ],
            }
        )

        result = await download_async(
            mock_client,
            "nb-1",
            "comic",
            out_dir,
            artifact_id="c-1",
            comic_format="jpg",
            pages="2",
        )

        assert result["files"] == [f"{out_dir}/page_02.jpg"]
        assert result["pages"][0]["text"] == "PANEL 1\nScript"
        mock_client.download_comic_images.assert_awaited_once_with(
            "nb-1",
            out_dir,
            "c-1",
            pages=[2],
            progress_callback=None,
            image_format="jpg",
        )

    async def test_download_slide_deck_png_dispatches_to_images_method(self, mock_client, tmp_path):
        out_dir = str(tmp_path / "slides_png")
        mock_client.download_slide_deck_images = AsyncMock(
            return_value={
                "path": out_dir,
                "files": [f"{out_dir}/slide_01.png", f"{out_dir}/slide_03.png"],
                "page_count": 10,
                "pages": [],
            }
        )

        result = await download_async(
            mock_client,
            "nb-1",
            "slide_deck",
            out_dir,
            slide_deck_format="png",
            pages=[1, 3],
        )

        assert result["files"] == [f"{out_dir}/slide_01.png", f"{out_dir}/slide_03.png"]
        mock_client.download_slide_deck_images.assert_awaited_once_with(
            "nb-1",
            out_dir,
            None,
            pages=[1, 3],
            progress_callback=None,
            image_format="png",
        )

    async def test_download_slide_deck_jpg_dispatches_to_images_method(self, mock_client, tmp_path):
        out_dir = str(tmp_path / "slides_jpg")
        mock_client.download_slide_deck_images = AsyncMock(
            return_value={
                "path": out_dir,
                "files": [f"{out_dir}/slide_01.jpg"],
                "page_count": 10,
                "pages": [],
            }
        )

        result = await download_async(
            mock_client,
            "nb-1",
            "slide_deck",
            out_dir,
            slide_deck_format="jpg",
            pages=[1],
        )

        assert result["files"] == [f"{out_dir}/slide_01.jpg"]
        mock_client.download_slide_deck_images.assert_awaited_once_with(
            "nb-1",
            out_dir,
            None,
            pages=[1],
            progress_callback=None,
            image_format="jpg",
        )

    async def test_pages_rejected_for_non_png_format(self, mock_client, tmp_path):
        with pytest.raises(ValidationError, match="format='png'"):
            await download_async(
                mock_client,
                "nb-1",
                "comic",
                str(tmp_path / "comic.pdf"),
                comic_format="pdf",
                pages=[1],
            )

    async def test_out_of_range_page_maps_to_validation_error(self, mock_client, tmp_path):
        mock_client.download_comic_images = AsyncMock(
            side_effect=ValueError("Requested page 9 is out of range (1-5).")
        )
        with pytest.raises(ValidationError, match="out of range"):
            await download_async(
                mock_client,
                "nb-1",
                "comic",
                str(tmp_path / "out"),
                comic_format="png",
                pages=[9],
            )

    async def test_download_all_supports_png_directories_and_skip_existing(
        self, mock_client, tmp_path
    ):
        mock_client.get_notebook.return_value = ["Demo Notebook"]
        mock_client.poll_studio_status.return_value = [
            {
                "artifact_id": "c-1",
                "type": "comic",
                "title": "My Comic",
                "status": "completed",
            }
        ]

        async def _fake_comic_images(
            nb, out, aid, pages=None, progress_callback=None, image_format="png"
        ):
            d = Path(out)
            d.mkdir(parents=True, exist_ok=True)
            ext = "jpg" if image_format == "jpg" else "png"
            f = d / f"page_01.{ext}"
            f.write_bytes(b"\xff\xd8\xff\xe0" if ext == "jpg" else b"\x89PNG\r\n\x1a\n")
            return {"path": str(d), "files": [str(f)], "page_count": 1, "pages": []}

        mock_client.download_comic_images = AsyncMock(side_effect=_fake_comic_images)

        first = await download_all(
            mock_client,
            "nb-1",
            output_dir=str(tmp_path),
            artifact_types=["comic"],
            comic_format="png",
            skip_existing=True,
        )
        assert first["downloaded"] == 1
        saved_dir = Path(first["items"][0]["path"])
        assert saved_dir.is_dir()
        assert (saved_dir / "page_01.png").is_file()

        second = await download_all(
            mock_client,
            "nb-1",
            output_dir=str(tmp_path),
            artifact_types=["comic"],
            comic_format="png",
            skip_existing=True,
        )
        assert second["downloaded"] == 0
        assert second["skipped"][0]["reason"] == "already downloaded"


class TestComicUniformPagesPdf:
    """Tests for mixed comic PDF page-size detection and uniform_pages normalization."""

    @staticmethod
    def _write_pdf(path: Path, page_sizes: list[tuple[float, float]]) -> None:
        from pypdf import PdfWriter

        writer = PdfWriter()
        for width, height in page_sizes:
            writer.add_blank_page(width=width, height=height)
        with open(path, "wb") as fh:
            writer.write(fh)

    async def test_comic_pdf_detects_mixed_page_sizes_without_normalizing(
        self, mock_client, tmp_path
    ):
        pdf_file = tmp_path / "comic.pdf"

        async def _fake_comic_pdf(nb, out, aid, progress_callback=None):
            self._write_pdf(Path(out), [(1512, 2688), (756, 1344), (1512, 2688)])
            return str(out)

        mock_client.download_comic = AsyncMock(side_effect=_fake_comic_pdf)

        result = await download_async(mock_client, "nb-1", "comic", str(pdf_file), artifact_id="c1")
        assert result["mixed_page_sizes"] is True
        assert result["page_count"] == 3
        assert "uniform_pages=True" in result["page_size_hint"]

    async def test_comic_pdf_uniform_pages_scales_half_res_pages_to_largest_box(
        self, mock_client, tmp_path
    ):
        from pypdf import PdfReader

        pdf_file = tmp_path / "comic.pdf"

        async def _fake_comic_pdf(nb, out, aid, progress_callback=None):
            self._write_pdf(Path(out), [(1512, 2688), (756, 1344), (756, 1344)])
            return str(out)

        mock_client.download_comic = AsyncMock(side_effect=_fake_comic_pdf)

        result = await download_async(
            mock_client,
            "nb-1",
            "comic",
            str(pdf_file),
            artifact_id="c1",
            uniform_pages=True,
        )
        assert result["mixed_page_sizes"] is False
        assert result["uniform_pages_applied"] is True
        assert result["scaled_page_count"] == 2
        assert result["page_count"] == 3

        reader = PdfReader(str(pdf_file))
        for page in reader.pages:
            assert pytest.approx(float(page.mediabox.width), abs=0.5) == 1512.0
            assert pytest.approx(float(page.mediabox.height), abs=0.5) == 2688.0

    async def test_comic_pdf_already_uniform_reports_false(self, mock_client, tmp_path):
        pdf_file = tmp_path / "comic.pdf"

        async def _fake_comic_pdf(nb, out, aid, progress_callback=None):
            self._write_pdf(Path(out), [(1512, 2688), (1512, 2688)])
            return str(out)

        mock_client.download_comic = AsyncMock(side_effect=_fake_comic_pdf)

        result = await download_async(
            mock_client,
            "nb-1",
            "comic",
            str(pdf_file),
            artifact_id="c1",
            uniform_pages=True,
        )
        assert result["mixed_page_sizes"] is False
        assert result["uniform_pages_applied"] is False

    async def test_uniform_pages_rejected_for_non_comic_pdf(self, mock_client, tmp_path):
        with pytest.raises(ValidationError, match="uniform_pages"):
            await download_async(
                mock_client,
                "nb-1",
                "comic",
                str(tmp_path / "pages"),
                comic_format="jpg",
                uniform_pages=True,
            )
        with pytest.raises(ValidationError, match="uniform_pages"):
            await download_async(
                mock_client,
                "nb-1",
                "slide_deck",
                str(tmp_path / "slides.pdf"),
                uniform_pages=True,
            )
