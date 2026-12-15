#!/usr/bin/env python3
"""Tests for DownloadMixin."""

import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import httpx
import pytest

from notebooklm_tools.core.base import BaseClient
from notebooklm_tools.core.download import DownloadMixin, _create_download_temp_path, flashcard_text
from notebooklm_tools.core.errors import (
    ArtifactDownloadError,
    ArtifactNotReadyError,
    ArtifactParseError,
    ClientAuthenticationError,
)


def test_download_temp_paths_are_unique_and_same_directory(tmp_path):
    output = tmp_path / "artifact.bin"
    first = _create_download_temp_path(output)
    second = _create_download_temp_path(output)
    try:
        assert first != second
        assert first.parent == tmp_path
        assert second.parent == tmp_path
        assert first.name.startswith(".nlm-download-")
        assert second.name.startswith(".nlm-download-")
        assert first.exists()
        assert second.exists()
    finally:
        first.unlink(missing_ok=True)
        second.unlink(missing_ok=True)


def test_failed_download_cleans_only_its_own_temp_file(tmp_path):
    mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
    output = tmp_path / "artifact.bin"
    unrelated = _create_download_temp_path(output)
    unrelated.write_bytes(b"keep")

    request = httpx.Request("GET", "https://example.com/file")
    response = httpx.Response(500, request=request)

    class FailingResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def raise_for_status(self):
            raise httpx.HTTPStatusError("boom", request=request, response=response)

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def stream(self, method, url):
            return FailingResponse()

    try:
        with (
            patch("notebooklm_tools.core.download.httpx.Client", FakeClient),
            pytest.raises(ArtifactDownloadError),
        ):
            mixin._download_url_sync("https://example.com/file", str(output))

        assert unrelated.read_bytes() == b"keep"
        assert list(tmp_path.glob(".nlm-download-*.tmp")) == [unrelated]
        assert not output.exists()
    finally:
        unrelated.unlink(missing_ok=True)


class TestDownloadMixinImport:
    """Test that DownloadMixin can be imported correctly."""

    def test_download_mixin_import(self):
        """Test that DownloadMixin can be imported."""
        assert DownloadMixin is not None

    def test_download_mixin_inherits_base(self):
        """Test that DownloadMixin inherits from BaseClient."""
        assert issubclass(DownloadMixin, BaseClient)

    def test_download_mixin_has_binary_download_methods(self):
        """Test that DownloadMixin has binary download methods."""
        expected_methods = [
            "download_audio",
            "download_video",
            "download_infographic",
            "download_slide_deck",
        ]
        for method in expected_methods:
            assert hasattr(DownloadMixin, method), f"Missing method: {method}"

    def test_download_mixin_has_text_download_methods(self):
        """Test that DownloadMixin has text download methods."""
        expected_methods = [
            "download_report",
            "download_mind_map",
            "download_data_table",
        ]
        for method in expected_methods:
            assert hasattr(DownloadMixin, method), f"Missing method: {method}"

    def test_download_mixin_has_interactive_download_methods(self):
        """Test that DownloadMixin has interactive download methods."""
        expected_methods = [
            "download_quiz",
            "download_flashcards",
        ]
        for method in expected_methods:
            assert hasattr(DownloadMixin, method), f"Missing method: {method}"

    def test_download_mixin_has_helper_methods(self):
        """Test that DownloadMixin has helper methods."""
        expected_methods = [
            "_download_url",
            "_list_raw",
            "_extract_cell_text",
            "_parse_data_table",
            "_get_artifact_content",
            "_extract_app_data",
        ]
        for method in expected_methods:
            assert hasattr(DownloadMixin, method), f"Missing method: {method}"


class TestDownloadMixinMethods:
    """Test DownloadMixin method behavior."""

    def _video_artifact(self, url: str) -> list:
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        artifact = ["video-1", None, mixin.STUDIO_TYPE_VIDEO, None, 3]
        artifact.extend([None] * 3)
        artifact.append([[[url, 4, "video/mp4"]]])
        return artifact

    def _audio_artifact(self, url: str) -> list:
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        return [
            "art-1",
            "Audio",
            mixin.STUDIO_TYPE_AUDIO,
            [],
            2,
            None,
            [
                None,
                ["", 2, None, [["src-1"]], "en", True, 1],
                "https://example.com/thumb",
                "https://example.com/thumb-dv",
                None,
                [[url, 4, "audio/mp4"]],
                [],
            ],
        ]

    @staticmethod
    def _xlsx_artifact() -> list:
        artifact = [
            "xlsx-1",
            "sawn-lumber-design.xlsx",
            10,
            None,
            3,
        ]
        artifact.extend([None] * 20)
        artifact[24] = [
            "sawn-lumber-design.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "https://drive.google.com/viewer/upload?ds=viewer-token",
            "https://contribution.usercontent.google/download?c=download-token",
        ]
        return artifact

    def test_download_data_table_streams_xlsx_artifact(self, tmp_path):
        """Type-10 data tables are downloaded as binary XLSX, not parsed as CSV."""
        mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
        mixin._list_raw = Mock(return_value=[self._xlsx_artifact()])
        captured: dict[str, str] = {}

        class FakeResponse:
            headers = {
                "content-length": "7",
                "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            }

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return None

            def raise_for_status(self):
                return None

            def iter_bytes(self, chunk_size=65536):
                yield b"PK\x03\x04"
                yield b"xlsx"

        class FakeClient:
            def __init__(self, **kwargs):
                captured["url"] = ""

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return None

            def stream(self, method, url):
                captured["method"] = method
                captured["url"] = url
                return FakeResponse()

        output = tmp_path / "table.xlsx"
        output.write_bytes(b"old")
        with patch("notebooklm_tools.core.download.httpx.Client", FakeClient):
            result = mixin.download_data_table("nb-1", str(output), "xlsx-1")

        assert result == str(output)
        assert output.read_bytes() == b"PK\x03\x04xlsx"
        assert not list(tmp_path.glob(".nlm-download-*.tmp"))
        assert captured == {
            "method": "GET",
            "url": "https://contribution.usercontent.google/download?c=download-token",
        }

    @staticmethod
    def _generic_file_artifact(metadata: list[str]) -> list:
        artifact = ["file-1", "analysis.md", 10, None, 3]
        artifact.extend([None] * 20)
        artifact[24] = metadata
        return artifact

    def test_download_file_streams_direct_export_url(self, tmp_path):
        mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
        direct_url = "https://contribution.usercontent.google/download?c=file-token"
        mixin._list_raw = Mock(
            return_value=[
                self._generic_file_artifact(
                    [
                        "analysis.md",
                        "text/markdown",
                        "https://drive.google.com/viewer/upload?ds=viewer-token",
                        direct_url,
                    ]
                )
            ]
        )
        requested_urls: list[str] = []

        class FakeResponse:
            headers = {"content-length": "8", "content-type": "text/markdown"}

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return None

            def raise_for_status(self):
                return None

            def iter_bytes(self, chunk_size=65536):
                yield b"# Answer"

        class FakeClient:
            def __init__(self, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return None

            def stream(self, method, url):
                requested_urls.append(url)
                return FakeResponse()

        output = tmp_path / "analysis.md"
        with patch("notebooklm_tools.core.download.httpx.Client", FakeClient):
            result = mixin.download_file("nb-1", str(output), "file-1")

        assert result == str(output)
        assert output.read_text(encoding="utf-8") == "# Answer"
        assert requested_urls == [direct_url]

    @pytest.mark.parametrize(
        ("output_name", "resolved_name"),
        [("analysis.md", "analysis.pdf"), ("nb_file.bin", "nb_file.pdf")],
    )
    def test_download_file_resolves_trusted_viewer_envelope(
        self, tmp_path, output_name, resolved_name
    ):
        mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
        viewer_url = "https://drive.google.com/viewer/upload?ds=viewer-token"
        pdf_url = "https://doc-1-apps-viewer.googleusercontent.com/file.pdf"
        mixin._list_raw = Mock(
            return_value=[self._generic_file_artifact(["analysis.md", "text/markdown", viewer_url])]
        )
        requested_urls: list[str] = []

        class ViewerResponse:
            status_code = 200
            headers = {}

            def raise_for_status(self):
                return None

            def json(self):
                return {"pdf": pdf_url, "meta": "redacted"}

        class DownloadResponse:
            headers = {"content-length": "8", "content-type": "application/pdf"}

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return None

            def raise_for_status(self):
                return None

            def iter_bytes(self, chunk_size=65536):
                yield b"%PDF-1.7"

        class FakeClient:
            def __init__(self, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return None

            def get(self, url):
                requested_urls.append(url)
                return ViewerResponse()

            def stream(self, method, url):
                requested_urls.append(url)
                return DownloadResponse()

        output = tmp_path / output_name
        resolved_output = tmp_path / resolved_name
        with patch("notebooklm_tools.core.download.httpx.Client", FakeClient):
            result = mixin.download_file("nb-1", str(output), "file-1")

        assert result == str(resolved_output)
        assert resolved_output.read_bytes() == b"%PDF-1.7"
        assert not output.exists()
        assert requested_urls == [viewer_url, pdf_url]

    def test_download_file_rejects_untrusted_viewer_target(self, tmp_path):
        mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
        viewer_url = "https://drive.google.com/viewer/upload?ds=viewer-token"
        mixin._list_raw = Mock(
            return_value=[self._generic_file_artifact(["analysis.md", "text/markdown", viewer_url])]
        )

        class ViewerResponse:
            status_code = 200
            headers = {}

            def raise_for_status(self):
                return None

            def json(self):
                return {"pdf": "https://evil.example/file.pdf"}

        class FakeClient:
            def __init__(self, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return None

            def get(self, url):
                return ViewerResponse()

            def stream(self, method, url):
                raise AssertionError("untrusted target must not be downloaded")

        output = tmp_path / "analysis.pdf"
        with (
            patch("notebooklm_tools.core.download.httpx.Client", FakeClient),
            pytest.raises(ArtifactParseError, match="trusted Google host"),
        ):
            mixin.download_file("nb-1", str(output), "file-1")

        assert not output.exists()

    def _download_error(self, status_code: int, final_url: str) -> ArtifactDownloadError:
        request = httpx.Request("GET", final_url)
        response = httpx.Response(status_code, request=request)
        cause = httpx.HTTPStatusError("download failed", request=request, response=response)
        error = ArtifactDownloadError("file", details="HTTP error")
        error.__cause__ = cause
        return error

    def test_extract_cell_text_handles_none(self):
        """Test that _extract_cell_text handles None input."""
        result = DownloadMixin._extract_cell_text(None)
        assert result == ""

    def test_extract_cell_text_handles_string(self):
        """Test that _extract_cell_text handles string input."""
        result = DownloadMixin._extract_cell_text("  test value  ")
        assert result == "test value"

    def test_extract_cell_text_handles_integer(self):
        """Test that _extract_cell_text handles integer input (position marker)."""
        result = DownloadMixin._extract_cell_text(42)
        assert result == ""

    def test_extract_cell_text_handles_nested_list(self):
        """Test that _extract_cell_text handles nested list input."""
        result = DownloadMixin._extract_cell_text([1, "hello", [2, "world"]])
        assert "hello" in result
        assert "world" in result

    def test_format_quiz_markdown(self):
        """Test quiz markdown formatting."""
        questions = [
            {
                "question": "What is 2+2?",
                "answerOptions": [
                    {"text": "3", "isCorrect": False},
                    {"text": "4", "isCorrect": True},
                ],
                "hint": "Think simple",
            }
        ]
        result = DownloadMixin._format_quiz_markdown("Test Quiz", questions)
        assert "# Test Quiz" in result
        assert "## Question 1" in result
        assert "What is 2+2?" in result
        assert "[x] 4" in result
        assert "[ ] 3" in result
        assert "**Hint:** Think simple" in result

    def test_format_flashcards_markdown(self):
        """Test flashcard markdown formatting."""
        cards = [{"f": "Front text", "b": "Back text"}]
        result = DownloadMixin._format_flashcards_markdown("Test Deck", cards)
        assert "# Test Deck" in result
        assert "## Card 1" in result
        assert "**Front:** Front text" in result
        assert "**Back:** Back text" in result

    def test_is_audio_artifact_ready_accepts_verified_status_2_payload(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        artifact = [
            "art-1",
            "Audio",
            mixin.STUDIO_TYPE_AUDIO,
            [],
            2,
            None,
            [
                None,
                ["", 2, None, [["src-1"]], "en", True, 1],
                "https://example.com/thumb",
                "https://example.com/thumb-dv",
                None,
                [["https://example.com/audio.m4a", 1, "audio/mp4"]],
                [],
            ],
        ]

        assert mixin._is_audio_artifact_ready(artifact) is True

    @pytest.mark.asyncio
    async def test_download_audio_accepts_verified_status_2_payload(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        artifact = [
            "art-1",
            "Audio",
            mixin.STUDIO_TYPE_AUDIO,
            [],
            2,
            None,
            [
                None,
                ["", 2, None, [["src-1"]], "en", True, 1],
                "https://example.com/thumb",
                "https://example.com/thumb-dv",
                None,
                [["https://example.com/audio.m4a", 1, "audio/mp4"]],
                [],
            ],
        ]

        mixin._list_raw = lambda notebook_id: [artifact]
        mixin._download_url = AsyncMock(return_value="/tmp/audio.m4a")

        result = await mixin.download_audio("nb-1", "/tmp/audio.m4a")

        assert result == "/tmp/audio.m4a"
        mixin._download_url.assert_awaited_once_with(
            "https://example.com/audio.m4a",
            "/tmp/audio.m4a",
            None,
        )

    @pytest.mark.asyncio
    async def test_download_audio_retries_transient_google_media_404(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        first_url = "https://lh3.googleusercontent.com/notebooklm/audio=m140-dv"
        second_url = "https://lh3.googleusercontent.com/notebooklm/audio2=m140-dv"
        retryable_error = self._download_error(
            404,
            "https://lh3.googleusercontent.com/rd-notebooklm/audio=s512-m140-dv",
        )

        mixin._list_raw = Mock(
            side_effect=[
                [self._audio_artifact(first_url)],
                [self._audio_artifact(second_url)],
            ]
        )
        mixin._download_url = AsyncMock(side_effect=[retryable_error, "/tmp/audio.m4a"])
        mixin._AUDIO_DOWNLOAD_RETRY_DELAYS = (0,)

        result = await mixin.download_audio("nb-1", "/tmp/audio.m4a", artifact_id="art-1")

        assert result == "/tmp/audio.m4a"
        assert mixin._list_raw.call_count == 2
        mixin._download_url.assert_any_await(first_url, "/tmp/audio.m4a", None)
        mixin._download_url.assert_any_await(second_url, "/tmp/audio.m4a", None)

    @pytest.mark.asyncio
    async def test_download_audio_retries_transient_drum_media_404(self):
        """The current drum.usercontent.google.com redirect is retryable."""
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        first_url = "https://drum.usercontent.google.com/notebooklm/audio=m140-dv"
        second_url = "https://drum.usercontent.google.com/notebooklm/audio2=m140-dv"
        retryable_error = self._download_error(
            404,
            "https://drum.usercontent.google.com/rd-notebooklm/audio=s512-m140-dv",
        )

        mixin._list_raw = Mock(
            side_effect=[
                [self._audio_artifact(first_url)],
                [self._audio_artifact(second_url)],
            ]
        )
        mixin._download_url = AsyncMock(side_effect=[retryable_error, "/tmp/audio.m4a"])
        mixin._AUDIO_DOWNLOAD_RETRY_DELAYS = (0,)

        result = await mixin.download_audio("nb-1", "/tmp/audio.m4a", artifact_id="art-1")

        assert result == "/tmp/audio.m4a"
        assert mixin._list_raw.call_count == 2
        mixin._download_url.assert_any_await(first_url, "/tmp/audio.m4a", None)
        mixin._download_url.assert_any_await(second_url, "/tmp/audio.m4a", None)

    @pytest.mark.asyncio
    async def test_download_audio_does_not_retry_unrelated_404(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        url = "https://lh3.googleusercontent.com/notebooklm/audio=m140-dv"
        non_retryable_error = self._download_error(
            404,
            "https://example.com/not-found",
        )

        mixin._list_raw = Mock(return_value=[self._audio_artifact(url)])
        mixin._download_url = AsyncMock(side_effect=non_retryable_error)
        mixin._AUDIO_DOWNLOAD_RETRY_DELAYS = (0,)

        with pytest.raises(ArtifactDownloadError) as exc_info:
            await mixin.download_audio("nb-1", "/tmp/audio.m4a", artifact_id="art-1")

        assert exc_info.value is non_retryable_error
        assert mixin._list_raw.call_count == 1
        mixin._download_url.assert_awaited_once_with(url, "/tmp/audio.m4a", None)

    @pytest.mark.asyncio
    async def test_download_audio_reports_propagation_after_retry_exhaustion(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        url = "https://lh3.googleusercontent.com/notebooklm/audio=m140-dv"
        retryable_error = self._download_error(
            404,
            "https://lh3.googleusercontent.com/rd-notebooklm/audio=s512-m140-dv",
        )

        mixin._list_raw = Mock(return_value=[self._audio_artifact(url)])
        mixin._download_url = AsyncMock(side_effect=retryable_error)
        mixin._AUDIO_DOWNLOAD_RETRY_DELAYS = (0,)

        with pytest.raises(ArtifactDownloadError) as exc_info:
            await mixin.download_audio("nb-1", "/tmp/audio.m4a", artifact_id="art-1")

        assert "still propagating" in exc_info.value.details
        assert mixin._list_raw.call_count == 2
        assert mixin._download_url.await_count == 2

    @pytest.mark.asyncio
    async def test_download_audio_as_video_selects_visualizer_mp4(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        audio_url = "https://contribution.usercontent.google.com/download?c=audio"
        video_url = "https://contribution.usercontent.google.com/download?c=visualizer"
        artifact = [
            "imm-1",
            "Immersive Show",
            mixin.STUDIO_TYPE_AUDIO,
            [],
            3,
            None,
            [
                None,
                ["Prompt", None, None, [["src-1"]], "en", None, 6, "field_tape", 5],
                None,
                None,
                None,
                [
                    [audio_url, 4, "audio/mp4"],
                    [video_url, 4, "video/mp4"],
                ],
                [299, 0],
            ],
        ]
        mixin._list_raw = Mock(return_value=[artifact])
        mixin._download_url = AsyncMock(return_value="/tmp/show.mp4")

        result = await mixin.download_audio(
            "nb-1", "/tmp/show.mp4", artifact_id="imm-1", as_video=True
        )

        assert result == "/tmp/show.mp4"
        mixin._download_url.assert_awaited_once_with(video_url, "/tmp/show.mp4", None)

    @pytest.mark.asyncio
    async def test_download_audio_as_video_raises_when_visualizer_missing(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._list_raw = Mock(return_value=[self._audio_artifact("https://example.com/audio.m4a")])
        mixin._download_url = AsyncMock()

        with pytest.raises(ArtifactDownloadError, match="No visualizer video"):
            await mixin.download_audio("nb-1", "/tmp/show.mp4", artifact_id="art-1", as_video=True)

        mixin._download_url.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_download_video_retries_transient_google_media_404(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        first_url = "https://lh3.googleusercontent.com/notebooklm/video-1"
        second_url = "https://lh3.googleusercontent.com/notebooklm/video-2"
        retryable_error = self._download_error(404, first_url)
        mixin._list_raw = Mock(
            side_effect=[
                [self._video_artifact(first_url)],
                [self._video_artifact(second_url)],
            ]
        )
        mixin._download_url = AsyncMock(side_effect=[retryable_error, "/tmp/video.mp4"])
        mixin._VIDEO_DOWNLOAD_RETRY_DELAYS = (0,)

        result = await mixin.download_video("nb-1", "/tmp/video.mp4", artifact_id="video-1")

        assert result == "/tmp/video.mp4"
        assert mixin._list_raw.call_count == 2
        mixin._download_url.assert_any_await(first_url, "/tmp/video.mp4", None)
        mixin._download_url.assert_any_await(second_url, "/tmp/video.mp4", None)

    @pytest.mark.asyncio
    async def test_download_video_ignores_malformed_secondary_media_entries(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        url = "https://lh3.googleusercontent.com/notebooklm/video-1"
        artifact = self._video_artifact(url)
        artifact[8][0].append(42)
        mixin._list_raw = Mock(return_value=[artifact])
        mixin._download_url = AsyncMock(return_value="/tmp/video.mp4")

        result = await mixin.download_video("nb-1", "/tmp/video.mp4")

        assert result == "/tmp/video.mp4"
        mixin._download_url.assert_awaited_once_with(url, "/tmp/video.mp4", None)

    @pytest.mark.asyncio
    async def test_download_video_does_not_retry_unrelated_404(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        url = "https://lh3.googleusercontent.com/notebooklm/video-1"
        unrelated_error = self._download_error(404, "https://example.com/not-found")
        mixin._list_raw = Mock(return_value=[self._video_artifact(url)])
        mixin._download_url = AsyncMock(side_effect=unrelated_error)
        mixin._VIDEO_DOWNLOAD_RETRY_DELAYS = (0,)

        with pytest.raises(ArtifactDownloadError) as exc_info:
            await mixin.download_video("nb-1", "/tmp/video.mp4", artifact_id="video-1")

        assert exc_info.value is unrelated_error
        mixin._download_url.assert_awaited_once_with(url, "/tmp/video.mp4", None)

    @pytest.mark.asyncio
    async def test_download_video_reports_propagation_after_retry_exhaustion(self):
        mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        url = "https://lh3.googleusercontent.com/notebooklm/video-1"
        retryable_error = self._download_error(404, url)
        mixin._list_raw = Mock(return_value=[self._video_artifact(url)])
        mixin._download_url = AsyncMock(side_effect=retryable_error)
        mixin._VIDEO_DOWNLOAD_RETRY_DELAYS = (0,)

        with pytest.raises(ArtifactDownloadError) as exc_info:
            await mixin.download_video("nb-1", "/tmp/video.mp4", artifact_id="video-1")

        assert "still propagating" in exc_info.value.details
        assert mixin._download_url.await_count == 2


class TestDownloadUrlCookies:
    """Cookie handling for cross-domain artifact downloads."""

    @pytest.mark.asyncio
    async def test_download_url_strips_osid_cookies(self, tmp_path):
        """OSID cookies must be removed before issuing the download request.

        OSID is scoped to notebooklm.google.com. If it leaks onto a download
        host such as lh3.googleusercontent.com, Google treats the request as
        an invalid session and redirects to ServiceLogin.
        """
        mixin = DownloadMixin(
            cookies=[
                {"name": "SID", "value": "sid-value", "domain": ".google.com", "path": "/"},
                {"name": "OSID", "value": "osid-value", "domain": ".google.com", "path": "/"},
                {
                    "name": "__Secure-OSID",
                    "value": "secure-osid-value",
                    "domain": ".google.com",
                    "path": "/",
                },
            ],
            csrf_token="token",
        )

        captured = {}

        class MockStreamResponse:
            headers = {
                "content-length": "4",
                "content-type": "application/octet-stream",
            }

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return None

            def raise_for_status(self):
                return None

            async def aiter_bytes(self, chunk_size=8192):
                yield b"data"

        class MockAsyncClient:
            def __init__(self, *, cookies, headers, follow_redirects, timeout):
                captured["cookies"] = cookies
                captured["headers"] = headers

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return None

            def stream(self, method, url):
                return MockStreamResponse()

        output = tmp_path / "out.bin"
        output.write_bytes(b"old")

        with patch("notebooklm_tools.core.download.httpx.AsyncClient", MockAsyncClient):
            result = await mixin._download_url(
                "https://lh3.googleusercontent.com/file", str(output)
            )

        assert result == str(output)
        assert output.read_bytes() == b"data"
        assert not list(tmp_path.glob(".nlm-download-*.tmp"))

        cookies = captured["cookies"]
        assert cookies.get("SID", domain=".google.com") == "sid-value"
        assert cookies.get("SID", domain=".googleusercontent.com") == "sid-value"
        for domain in (".google.com", ".googleusercontent.com"):
            assert cookies.get("OSID", domain=domain) is None
            assert cookies.get("__Secure-OSID", domain=domain) is None

        headers = captured["headers"]
        assert headers.get("Sec-Fetch-Site") == "cross-site"
        assert headers.get("Referer") == f"{mixin._get_base_url()}/"


class TestDownloadMindMapNoteFiltering:
    """The notes store mixes notes and mind maps; download_mind_map must only
    consider entries whose content is real mind map JSON."""

    @staticmethod
    def _mixin_with_entries(entries):
        from unittest.mock import patch

        from notebooklm_tools.core.download import DownloadMixin

        with patch.object(DownloadMixin, "_refresh_auth_tokens"):
            mixin = DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")
        patcher = patch.object(mixin, "_call_rpc", return_value=[entries])
        patcher.start()
        return mixin, patcher

    _NOTE = [
        "note-1",
        ["note-1", "Prose note content, not JSON.", [None, None, None], None, "A Note"],
        1,
    ]
    _MIND_MAP = [
        "mm-1",
        ["mm-1", '{"name": "Root", "children": []}', [None, None, None], None, "Real Map"],
        1,
    ]

    def test_unqualified_download_skips_notes(self, tmp_path):
        mixin, patcher = self._mixin_with_entries([self._NOTE, self._MIND_MAP])
        try:
            out = mixin.download_mind_map("nb-1", str(tmp_path / "mm.json"))
        finally:
            patcher.stop()
        import json as _json

        data = _json.loads((tmp_path / "mm.json").read_text(encoding="utf-8"))
        assert data == {"name": "Root", "children": []}
        assert out == str(tmp_path / "mm.json")

    def test_note_id_reports_not_found(self, tmp_path):
        import pytest as _pytest

        from notebooklm_tools.core.errors import ArtifactNotFoundError

        mixin, patcher = self._mixin_with_entries([self._NOTE, self._MIND_MAP])
        try:
            with _pytest.raises(ArtifactNotFoundError):
                mixin.download_mind_map("nb-1", str(tmp_path / "mm.json"), "note-1")
        finally:
            patcher.stop()

    def test_only_notes_reports_not_ready(self, tmp_path):
        import pytest as _pytest

        from notebooklm_tools.core.errors import ArtifactNotReadyError

        mixin, patcher = self._mixin_with_entries([self._NOTE])
        try:
            with _pytest.raises(ArtifactNotReadyError):
                mixin.download_mind_map("nb-1", str(tmp_path / "mm.json"))
        finally:
            patcher.stop()


class TestStudioMindMapDownload:
    """Mind maps stored as type-4 studio artifacts (format code 4)."""

    _MM_HTML = (
        '<div data-app-data="{&quot;name&quot;: &quot;Root&quot;, &quot;children&quot;: []}"></div>'
    )

    @staticmethod
    def _raw_type4(artifact_id, title, format_code):
        return [
            artifact_id,
            title,
            4,
            None,
            3,
            None,
            None,
            None,
            None,
            ["", [format_code, None, None, "en", None, None, None, None, True]],
        ]

    @staticmethod
    def _mixin():
        from unittest.mock import patch

        from notebooklm_tools.core.download import DownloadMixin

        with patch.object(DownloadMixin, "_refresh_auth_tokens"):
            return DownloadMixin(cookies={"test": "cookie"}, csrf_token="test")

    def test_download_mind_map_falls_back_to_studio_artifact(self, tmp_path):
        import json as _json
        from unittest.mock import patch

        mixin = self._mixin()
        raw = self._raw_type4("mm-9", "Studio Map", 4)
        with (
            patch.object(mixin, "_call_rpc", return_value=[[]]),  # notes store empty
            patch.object(mixin, "_list_raw", return_value=[raw]),
            patch.object(mixin, "_get_artifact_content", return_value=self._MM_HTML),
        ):
            out = mixin.download_mind_map("nb-1", str(tmp_path / "mm.json"), "mm-9")

        assert out == str(tmp_path / "mm.json")
        data = _json.loads((tmp_path / "mm.json").read_text(encoding="utf-8"))
        assert data == {"name": "Root", "children": []}

    def test_unqualified_download_uses_studio_when_notes_store_empty(self, tmp_path):
        import json as _json
        from unittest.mock import patch

        mixin = self._mixin()
        raw = self._raw_type4("mm-9", "Studio Map", 4)
        with (
            patch.object(mixin, "_call_rpc", return_value=[[]]),
            patch.object(mixin, "_list_raw", return_value=[raw]),
            patch.object(mixin, "_get_artifact_content", return_value=self._MM_HTML),
        ):
            out = mixin.download_mind_map("nb-1", str(tmp_path / "mm.json"))

        data = _json.loads((tmp_path / "mm.json").read_text(encoding="utf-8"))
        assert data["name"] == "Root"
        assert out == str(tmp_path / "mm.json")

    @pytest.mark.asyncio
    async def test_flashcards_download_excludes_mind_maps(self, tmp_path):
        from unittest.mock import patch

        from notebooklm_tools.core.errors import ArtifactNotReadyError

        mixin = self._mixin()
        raw = self._raw_type4("mm-9", "Studio Map", 4)
        with (
            patch.object(mixin, "_list_raw", return_value=[raw]),
            pytest.raises(ArtifactNotReadyError),
        ):
            await mixin.download_flashcards("nb-1", str(tmp_path / "cards.json"))

    @pytest.mark.asyncio
    async def test_quiz_download_still_finds_quiz(self, tmp_path):
        from unittest.mock import patch

        quiz_html = '<div data-app-data="{&quot;quiz&quot;: [{&quot;question&quot;: &quot;Q1&quot;}]}"></div>'
        mixin = self._mixin()
        raws = [
            self._raw_type4("mm-9", "Studio Map", 4),
            self._raw_type4("q-1", "The Quiz", 2),
        ]
        with (
            patch.object(mixin, "_list_raw", return_value=raws),
            patch.object(mixin, "_get_artifact_content", return_value=quiz_html) as mock_content,
        ):
            out = await mixin.download_quiz("nb-1", str(tmp_path / "quiz.json"))

        assert out == str(tmp_path / "quiz.json")
        assert mock_content.call_args[0][1] == "q-1"


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_download_temp_file_honors_umask_not_owner_only(tmp_path):
    umask = os.umask(0)
    os.umask(umask)
    temp = _create_download_temp_path(tmp_path / "artifact.bin")
    try:
        assert temp.stat().st_mode & 0o777 == 0o666 & ~umask
    finally:
        temp.unlink(missing_ok=True)


def test_interrupted_download_removes_its_temp_file(tmp_path):
    mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
    output = tmp_path / "artifact.bin"

    class InterruptedClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def stream(self, method, url):
            raise KeyboardInterrupt

    with (
        patch("notebooklm_tools.core.download.httpx.Client", InterruptedClient),
        pytest.raises(KeyboardInterrupt),
    ):
        mixin._download_url_sync("https://example.com/file", str(output))

    assert not list(tmp_path.glob(".nlm-download-*.tmp"))
    assert not output.exists()


@pytest.mark.asyncio
async def test_download_url_propagates_authentication_error_on_login_redirect(tmp_path):
    """HTML login redirects must raise ClientAuthenticationError, not ArtifactDownloadError."""
    mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
    output = tmp_path / "audio.m4a"
    output.write_bytes(b"existing-audio")

    class LoginRedirectResponse:
        headers = {"content-type": "text/html; charset=utf-8"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        def raise_for_status(self):
            return None

        async def aiter_bytes(self, chunk_size=8192):
            yield b"<!doctype html><html><title>Sign in - Google Accounts</title></html>"

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        def stream(self, method, url):
            return LoginRedirectResponse()

    with (
        patch("notebooklm_tools.core.download.httpx.AsyncClient", FakeAsyncClient),
        pytest.raises(ClientAuthenticationError, match="Redirected to login page"),
    ):
        await mixin._download_url("https://lh3.googleusercontent.com/audio", str(output))

    assert output.read_bytes() == b"existing-audio"
    assert not list(tmp_path.glob(".nlm-download-*.tmp"))


def test_download_url_sync_rejects_login_redirect_without_overwriting(tmp_path):
    """Sync downloads must detect HTML login redirects instead of saving HTML as the artifact."""
    mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
    output = tmp_path / "table.xlsx"
    output.write_bytes(b"existing-xlsx")

    class LoginRedirectResponse:
        headers = {"content-type": "text/html; charset=utf-8"}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def raise_for_status(self):
            return None

        def iter_bytes(self, chunk_size=65536):
            yield b"<!doctype html><html><title>Sign in - Google Accounts</title></html>"

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def stream(self, method, url):
            return LoginRedirectResponse()

    with (
        patch("notebooklm_tools.core.download.httpx.Client", FakeClient),
        pytest.raises(ClientAuthenticationError, match="Redirected to login page"),
    ):
        mixin._download_url_sync(
            "https://contribution.usercontent.google/download?c=token", str(output)
        )

    assert output.read_bytes() == b"existing-xlsx"
    assert not list(tmp_path.glob(".nlm-download-*.tmp"))


def test_download_url_sync_allows_non_login_html_content(tmp_path):
    """Non-login text/html payloads still stream completely to disk."""
    mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
    output = tmp_path / "snippet.html"

    class HtmlFragmentResponse:
        headers = {"content-type": "text/html; charset=utf-8"}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def raise_for_status(self):
            return None

        def iter_bytes(self, chunk_size=65536):
            yield b"<div>Hello "
            yield b"world</div>"

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def stream(self, method, url):
            return HtmlFragmentResponse()

    with patch("notebooklm_tools.core.download.httpx.Client", FakeClient):
        result = mixin._download_url_sync("https://example.com/snippet", str(output))

    assert result == str(output)
    assert output.read_bytes() == b"<div>Hello world</div>"
    assert not list(tmp_path.glob(".nlm-download-*.tmp"))


class TestFileViewerAuthAndRedirectGuards:
    viewer_url = "https://drive.google.com/viewer/upload"
    sign_in_url = "https://accounts.google.com/ServiceLogin"
    pdf_url = "https://doc-1.googleusercontent.com/file.pdf"

    @pytest.fixture
    def viewer(self, monkeypatch):
        client_class = httpx.Client
        mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
        artifact = [None] * 25
        artifact[0] = "file-1"
        artifact[2] = DownloadMixin.STUDIO_TYPE_DATA_TABLE_XLSX
        artifact[4] = 3
        artifact[24] = ["analysis.md", "text/markdown", self.viewer_url]
        mixin._list_raw = Mock(return_value=[artifact])

        def install_transport(handler):
            transport = httpx.MockTransport(handler)
            monkeypatch.setattr(
                httpx, "Client", lambda **kwargs: client_class(transport=transport, **kwargs)
            )

        return mixin, install_transport

    def test_sign_in_redirect_is_reported_without_loading_sign_in_page(self, viewer, tmp_path):
        mixin, install_transport = viewer
        requested = []

        def respond(request):
            requested.append(str(request.url))
            if request.url == self.viewer_url:
                return httpx.Response(302, headers={"location": self.sign_in_url})
            return httpx.Response(200, json={})

        install_transport(respond)
        output = tmp_path / "analysis.pdf"
        with pytest.raises(ClientAuthenticationError, match="Redirected to login page"):
            mixin.download_file("nb-1", str(output), "file-1")

        assert requested == [self.viewer_url]
        assert not output.exists()

    def test_trusted_relative_redirect_resolves_envelope_and_downloads(self, viewer, tmp_path):
        mixin, install_transport = viewer
        responses = {
            self.viewer_url: httpx.Response(302, headers={"location": "/viewer/result"}),
            "https://drive.google.com/viewer/result": httpx.Response(
                200, json={"pdf": self.pdf_url}
            ),
            self.pdf_url: httpx.Response(200, content=b"%PDF-1.7"),
        }
        install_transport(lambda request: responses[str(request.url)])
        output = tmp_path / "analysis.bin"

        assert mixin.download_file("nb-1", str(output), "file-1") == str(output.with_suffix(".pdf"))
        assert output.with_suffix(".pdf").read_bytes() == b"%PDF-1.7"

    @pytest.mark.parametrize("status", [200, 403])
    def test_google_login_html_is_reported_as_authentication_error(self, viewer, tmp_path, status):
        mixin, install_transport = viewer
        install_transport(
            lambda request: httpx.Response(
                status,
                headers={"content-type": "text/html; charset=utf-8"},
                content=b"<!doctype html><html><title>Sign in to Google</title></html>",
            )
        )

        with pytest.raises(ClientAuthenticationError, match="Redirected to login page"):
            mixin.download_file("nb-1", str(tmp_path / "analysis.pdf"), "file-1")

    @pytest.mark.parametrize("status", [200, 403])
    def test_generic_viewer_html_is_reported_as_parse_error(self, viewer, tmp_path, status):
        mixin, install_transport = viewer
        install_transport(
            lambda request: httpx.Response(
                status,
                headers={"content-type": "text/html"},
                content=b"<!doctype html><html><title>Viewer unavailable</title></html>",
            )
        )

        with pytest.raises(ArtifactParseError):
            mixin.download_file("nb-1", str(tmp_path / "analysis.pdf"), "file-1")

    def test_http_401_is_reported_as_authentication_error(self, viewer, tmp_path):
        mixin, install_transport = viewer
        install_transport(lambda request: httpx.Response(401))

        with pytest.raises(ClientAuthenticationError, match="HTTP 401"):
            mixin.download_file("nb-1", str(tmp_path / "analysis.pdf"), "file-1")


# =============================================================================
# Comic (type 12) downloads
# =============================================================================

_COMIC_PDF_URL = "https://contribution.example/download?id=comic"


def _comic_raw(artifact_id="c-1", status=3, pdf_url=_COMIC_PDF_URL):
    entry = ["x"] * 39
    entry[0] = artifact_id
    entry[2] = 12
    entry[4] = status
    entry[38] = [["steer", "en", 1, None, None, None, True, 3, None], "", [], pdf_url]
    return entry


def _comic_mixin(artifacts):
    mixin = DownloadMixin(cookies={"SID": "cookie"}, csrf_token="test")
    mixin._list_raw = Mock(return_value=artifacts)
    return mixin


class TestDownloadComic:
    async def test_status_2_is_not_ready(self, tmp_path):
        mixin = _comic_mixin([_comic_raw(status=2)])
        with pytest.raises(ArtifactNotReadyError):
            await mixin.download_comic("nb-1", str(tmp_path / "c.pdf"))

    async def test_status_1_with_artifact_id_is_not_ready(self, tmp_path):
        mixin = _comic_mixin([_comic_raw(artifact_id="c-1", status=1)])
        with pytest.raises(ArtifactNotReadyError):
            await mixin.download_comic("nb-1", str(tmp_path / "c.pdf"), artifact_id="c-1")

    async def test_status_4_is_terminal_generation_failure(self, tmp_path):
        mixin = _comic_mixin([_comic_raw(status=4)])
        with pytest.raises(ArtifactDownloadError) as exc_info:
            await mixin.download_comic("nb-1", str(tmp_path / "c.pdf"))
        assert exc_info.value.details == "generation failed"

    async def test_status_4_with_artifact_id_is_terminal(self, tmp_path):
        mixin = _comic_mixin([_comic_raw(artifact_id="c-9", status=4)])
        with pytest.raises(ArtifactDownloadError) as exc_info:
            await mixin.download_comic("nb-1", str(tmp_path / "c.pdf"), artifact_id="c-9")
        assert exc_info.value.details == "generation failed"

    async def test_completed_comic_preferred_over_failed_one(self, tmp_path):
        mixin = _comic_mixin([_comic_raw("c-bad", status=4), _comic_raw("c-ok", status=3)])
        mixin._download_url = AsyncMock(side_effect=_write_pdf)

        await mixin.download_comic("nb-1", str(tmp_path / "c.pdf"))

        assert mixin._download_url.await_args.args[0] == _COMIC_PDF_URL

    async def test_missing_comic_is_not_ready(self, tmp_path):
        mixin = _comic_mixin([])
        with pytest.raises(ArtifactNotReadyError):
            await mixin.download_comic("nb-1", str(tmp_path / "c.pdf"))

    async def test_missing_pdf_url_is_parse_error(self, tmp_path):
        mixin = _comic_mixin([_comic_raw(pdf_url=None)])
        with pytest.raises(ArtifactParseError):
            await mixin.download_comic("nb-1", str(tmp_path / "c.pdf"))

    async def test_short_payload_is_parse_error(self, tmp_path):
        raw = _comic_raw()
        raw[38] = [["steer"]]
        mixin = _comic_mixin([raw])
        with pytest.raises(ArtifactParseError):
            await mixin.download_comic("nb-1", str(tmp_path / "c.pdf"))

    async def test_pdf_body_is_written(self, tmp_path):
        mixin = _comic_mixin([_comic_raw()])
        mixin._download_url = AsyncMock(side_effect=_write_pdf)
        output = tmp_path / "comic.pdf"

        result = await mixin.download_comic("nb-1", str(output))

        assert result == str(output)
        assert output.read_bytes().startswith(b"%PDF")
        assert list(tmp_path.iterdir()) == [output]

    async def test_non_pdf_body_is_rejected_and_no_file_written(self, tmp_path):
        mixin = _comic_mixin([_comic_raw()])

        async def html_body(url, path, progress_callback=None):
            Path(path).write_bytes(b"<!DOCTYPE html><html>hi</html>")
            return path

        mixin._download_url = AsyncMock(side_effect=html_body)
        output = tmp_path / "comic.pdf"

        with pytest.raises(ArtifactDownloadError, match="not a PDF"):
            await mixin.download_comic("nb-1", str(output))

        assert not output.exists()
        assert list(tmp_path.iterdir()) == []

    async def test_login_redirect_propagates_and_writes_nothing(self, tmp_path):
        mixin = _comic_mixin([_comic_raw()])
        mixin._download_url = AsyncMock(side_effect=ClientAuthenticationError("login redirect"))
        output = tmp_path / "comic.pdf"

        with pytest.raises(ClientAuthenticationError):
            await mixin.download_comic("nb-1", str(output))

        assert list(tmp_path.iterdir()) == []


async def _write_pdf(url, path, progress_callback=None):
    Path(path).write_bytes(b"%PDF-1.4\n%fake\n")
    return path


async def _write_png(url, path, progress_callback=None):
    data = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + url.encode("utf-8")
    Path(path).write_bytes(data)
    if progress_callback:
        progress_callback(len(data), len(data))
    return path


async def _write_jpg(url, path, progress_callback=None):
    data = b"\xff\xd8\xff\xe0\x00\x10JFIF" + url.encode("utf-8")
    Path(path).write_bytes(data)
    if progress_callback:
        progress_callback(len(data), len(data))
    return path


def _visual_pages(count: int = 3, prefix: str = "comic"):
    return [
        [
            [f"https://lh3.googleusercontent.com/notebooklm/{prefix}_{i}", 2688, 1512],
            f"Caption for {prefix} {i}",
            f"PANEL {i}\nDetails",
        ]
        for i in range(1, count + 1)
    ]


def _comic_raw_with_pages(artifact_id="c-1", status=3, page_count=3):
    entry = _comic_raw(artifact_id=artifact_id, status=status)
    entry[38][2] = _visual_pages(page_count, "comic")
    return entry


def _slide_deck_raw_with_pages(artifact_id="s-1", status=3, page_count=3):
    entry = [None] * 17
    entry[0] = artifact_id
    entry[1] = "Demo Deck"
    entry[2] = DownloadMixin.STUDIO_TYPE_SLIDE_DECK
    entry[4] = status
    entry[16] = [
        ["focus", "en", 2, 1],
        "Demo Deck",
        _visual_pages(page_count, "slide"),
        "https://contribution.usercontent.google.com/download?id=pdf",
        "https://contribution.usercontent.google.com/download?id=pptx",
    ]
    return entry


class TestDownloadVisualPages:
    async def test_comic_images_all_pages_to_directory(self, tmp_path):
        mixin = _comic_mixin([_comic_raw_with_pages(page_count=3)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        out_dir = tmp_path / "comic_pages"

        result = await mixin.download_comic_images("nb-1", str(out_dir))

        assert result["path"] == str(out_dir)
        assert result["page_count"] == 3
        assert len(result["files"]) == 3
        assert [Path(p).name for p in result["files"]] == [
            "page_01.png",
            "page_02.png",
            "page_03.png",
        ]
        assert result["pages"][0]["width"] == 2688
        assert result["pages"][0]["height"] == 1512
        assert result["pages"][0]["caption"] == "Caption for comic 1"
        assert result["pages"][0]["text"] == "PANEL 1\nDetails"
        for f in result["files"]:
            assert Path(f).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    async def test_comic_images_single_page_to_png_file(self, tmp_path):
        mixin = _comic_mixin([_comic_raw_with_pages(page_count=3)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        out_file = tmp_path / "page2.png"

        result = await mixin.download_comic_images("nb-1", str(out_file), pages=[2])

        assert result["path"] == str(out_file)
        assert result["files"] == [str(out_file)]
        assert result["page_count"] == 3
        assert result["pages"][0]["page"] == 2
        assert b"comic_2" in out_file.read_bytes()

    async def test_comic_images_multi_page_with_png_suffix_writes_siblings(self, tmp_path):
        mixin = _comic_mixin([_comic_raw_with_pages(page_count=3)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        out_file = tmp_path / "review.png"

        result = await mixin.download_comic_images("nb-1", str(out_file), pages=[1, 3])

        assert result["path"] == str(tmp_path)
        assert [Path(p).name for p in result["files"]] == [
            "review_page_01.png",
            "review_page_03.png",
        ]

    async def test_comic_images_out_of_range_raises_value_error(self, tmp_path):
        mixin = _comic_mixin([_comic_raw_with_pages(page_count=3)])
        mixin._download_url = AsyncMock(side_effect=_write_png)

        with pytest.raises(ValueError, match="out of range"):
            await mixin.download_comic_images("nb-1", str(tmp_path / "out"), pages=[4])

    async def test_comic_images_non_image_rejected_and_cleans_up(self, tmp_path):
        mixin = _comic_mixin([_comic_raw_with_pages(page_count=2)])
        calls = 0

        async def second_is_html(url, path, progress_callback=None):
            nonlocal calls
            calls += 1
            if calls == 1:
                return await _write_png(url, path, progress_callback)
            Path(path).write_bytes(b"<!DOCTYPE html>login")
            return path

        mixin._download_url = AsyncMock(side_effect=second_is_html)
        out_dir = tmp_path / "comic_pages"

        with pytest.raises(ArtifactDownloadError, match="not an image"):
            await mixin.download_comic_images("nb-1", str(out_dir))

        assert list(out_dir.iterdir()) == []

    async def test_visual_promotion_failure_restores_previous_pages(self, tmp_path):
        import os
        from unittest.mock import patch

        mixin = _comic_mixin([_comic_raw_with_pages(page_count=2)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        folder = tmp_path / "pages"
        folder.mkdir()
        first = folder / "page_01.png"
        second = folder / "page_02.png"
        first.write_bytes(b"previous-first")
        second.write_bytes(b"previous-second")
        replace = os.replace

        def fail_second(source, target):
            if Path(target) == second and str(source).endswith(".part"):
                raise PermissionError("injected promotion error")
            return replace(source, target)

        with (
            patch("notebooklm_tools.core.download.os.replace", side_effect=fail_second),
            pytest.raises(PermissionError, match="injected promotion"),
        ):
            await mixin.download_comic_images("nb-1", str(folder))

        assert first.read_bytes() == b"previous-first"
        assert second.read_bytes() == b"previous-second"
        assert sorted(p.name for p in folder.iterdir()) == ["page_01.png", "page_02.png"]

    @pytest.mark.parametrize("fail_at", [1, 2])
    async def test_failed_backup_copy_cleans_partial_private_files(self, tmp_path, fail_at):
        import shutil
        from unittest.mock import patch

        mixin = _comic_mixin([_comic_raw_with_pages(page_count=2)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        folder = tmp_path / "pages"
        folder.mkdir()
        first, second = folder / "page_01.png", folder / "page_02.png"
        first.write_bytes(b"old-private-page-one")
        second.write_bytes(b"old-private-page-two")
        copy = shutil.copy2
        attempts = 0

        def copy_with_failure(source, target, *args, **kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == fail_at:
                Path(target).write_bytes(b"private-partial-backup")
                raise OSError("injected incomplete backup")
            return copy(source, target, *args, **kwargs)

        with (
            patch(
                "notebooklm_tools.core.download.shutil.copy2",
                side_effect=copy_with_failure,
            ),
            patch("notebooklm_tools.core.download.os.replace") as replace,
            pytest.raises(OSError, match="injected incomplete backup"),
        ):
            await mixin.download_comic_images("nb-1", str(folder))
        assert attempts == fail_at
        replace.assert_not_called()
        assert first.read_bytes() == b"old-private-page-one"
        assert second.read_bytes() == b"old-private-page-two"
        assert sorted(p.name for p in folder.iterdir()) == ["page_01.png", "page_02.png"]

    async def test_failed_page_cancels_sibling_before_staging_cleanup(self, tmp_path):
        import asyncio

        mixin = _comic_mixin([_comic_raw_with_pages(page_count=2)])
        sibling_cancelled = False
        sibling_wrote_file = False

        async def injected_download(url, path, progress_callback=None):
            nonlocal sibling_cancelled, sibling_wrote_file
            if url.endswith("comic_1"):
                await asyncio.sleep(0.01)
                raise OSError("injected download error")
            try:
                await asyncio.sleep(0.12)
                await _write_png(url, path, progress_callback)
                sibling_wrote_file = True
            except asyncio.CancelledError:
                sibling_cancelled = True
                raise

        mixin._download_url = AsyncMock(side_effect=injected_download)
        folder = tmp_path / "pages"
        with pytest.raises(OSError, match="injected download error"):
            await mixin.download_comic_images("nb-1", str(folder))
        await asyncio.sleep(0.15)
        assert sibling_cancelled
        assert not sibling_wrote_file
        assert list(folder.iterdir()) == []

    @pytest.mark.parametrize("cleanup_target", [".part", ".bak"])
    async def test_cleanup_failure_preserves_original_promotion_exception(
        self, tmp_path, cleanup_target
    ):
        import os
        from unittest.mock import patch

        mixin = _comic_mixin([_comic_raw_with_pages(page_count=2)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        folder = tmp_path / "pages"
        folder.mkdir()
        first, second = folder / "page_01.png", folder / "page_02.png"
        first.write_bytes(b"previous-one")
        second.write_bytes(b"previous-two")
        real_replace = os.replace
        real_unlink = Path.unlink
        cleanup_errors = 0

        def fail_second(source, target):
            if Path(target) == second and str(source).endswith(".part"):
                raise PermissionError("original publication failure")
            return real_replace(source, target)

        def deny_cleanup(path, *args, **kwargs):
            nonlocal cleanup_errors
            if str(path).endswith(cleanup_target):
                cleanup_errors += 1
                raise PermissionError("temporary cleanup locked")
            return real_unlink(path, *args, **kwargs)

        with (
            patch("notebooklm_tools.core.download.os.replace", side_effect=fail_second),
            patch("notebooklm_tools.core.download.Path.unlink", new=deny_cleanup),
            pytest.raises(PermissionError, match="original publication failure"),
        ):
            await mixin.download_comic_images("nb-1", str(folder))
        assert cleanup_errors >= 1
        assert first.read_bytes() == b"previous-one"
        assert second.read_bytes() == b"previous-two"

    async def test_failed_rollback_retains_backups_and_primary_exception(self, tmp_path):
        import os
        from unittest.mock import patch

        mixin = _comic_mixin([_comic_raw_with_pages(page_count=2)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        folder = tmp_path / "pages"
        folder.mkdir()
        first, second = folder / "page_01.png", folder / "page_02.png"
        first.write_bytes(b"private-first-original")
        second.write_bytes(b"private-second-original")
        real_replace = os.replace
        real_unlink = Path.unlink

        def fail_promotion_and_restore(source, target):
            if Path(target) == second and str(source).endswith(".part"):
                raise PermissionError("original promotion denied")
            if Path(target) == first and str(source).endswith(".bak"):
                raise PermissionError("rollback denied")
            return real_replace(source, target)

        def deny_staging_cleanup(path, *args, **kwargs):
            if str(path).endswith(".part"):
                raise PermissionError("temporary staging locked")
            return real_unlink(path, *args, **kwargs)

        with (
            patch(
                "notebooklm_tools.core.download.os.replace",
                side_effect=fail_promotion_and_restore,
            ),
            patch(
                "notebooklm_tools.core.download.Path.unlink",
                new=deny_staging_cleanup,
            ),
            pytest.raises(
                ArtifactDownloadError, match=r"rollback is incomplete for page_01\.png"
            ) as error,
        ):
            await mixin.download_comic_images("nb-1", str(folder))
        assert isinstance(error.value.__cause__, PermissionError)
        assert "original promotion denied" in str(error.value.__cause__)
        backups = list(folder.glob(".nlm-backup-*.bak"))
        # Only the failed-rollback target's backup is retained, and its name identifies the page.
        assert len(backups) == 1
        assert backups[0].name.startswith(".nlm-backup-page_01.png.")
        assert backups[0].read_bytes() == b"private-first-original"

    async def test_backup_cleanup_failure_after_success_warns_without_failing_export(
        self, tmp_path, caplog
    ):
        from unittest.mock import patch

        mixin = _comic_mixin([_comic_raw_with_pages(page_count=2)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        folder = tmp_path / "pages"
        folder.mkdir()
        first, second = folder / "page_01.png", folder / "page_02.png"
        first.write_bytes(b"old-one")
        second.write_bytes(b"old-two")
        real_unlink = Path.unlink

        def deny_backup_cleanup(path, *args, **kwargs):
            if str(path).endswith(".bak"):
                raise PermissionError("backup transiently locked")
            return real_unlink(path, *args, **kwargs)

        with (
            patch("notebooklm_tools.core.download.Path.unlink", new=deny_backup_cleanup),
            caplog.at_level("WARNING"),
        ):
            result = await mixin.download_comic_images("nb-1", str(folder))

        assert result["page_count"] == 2
        assert len(result["files"]) == 2
        assert first.read_bytes().startswith(b"\x89PNG")
        assert second.read_bytes().startswith(b"\x89PNG")
        assert "could not remove" in caplog.text

    async def test_external_cancellation_survives_staging_cleanup_failure(self, tmp_path):
        import asyncio
        from unittest.mock import patch

        mixin = _comic_mixin([_comic_raw_with_pages(page_count=2)])
        started = asyncio.Event()
        blocker = asyncio.Event()
        real_unlink = Path.unlink

        async def slow_download(url, path, progress_callback=None):
            started.set()
            await blocker.wait()
            await _write_png(url, path, progress_callback)

        def deny_staging_cleanup(path, *args, **kwargs):
            if str(path).endswith(".part"):
                raise PermissionError("temporary staging locked")
            return real_unlink(path, *args, **kwargs)

        mixin._download_url = AsyncMock(side_effect=slow_download)
        task = asyncio.create_task(mixin.download_comic_images("nb-1", str(tmp_path / "pages")))
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with (
            patch("notebooklm_tools.core.download.Path.unlink", new=deny_staging_cleanup),
            pytest.raises(asyncio.CancelledError),
        ):
            await task

    async def test_visual_rejects_directory_as_existing_page_target(self, tmp_path):
        mixin = _comic_mixin([_comic_raw_with_pages(page_count=1)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        folder = tmp_path / "pages"
        folder.mkdir()
        (folder / "page_01.png").mkdir()

        with pytest.raises(ArtifactDownloadError, match="not a regular file"):
            await mixin.download_comic_images("nb-1", str(folder))
        assert sorted(p.name for p in folder.iterdir()) == ["page_01.png"]

    async def test_comic_images_missing_pages_raises_parse_error(self, tmp_path):
        mixin = _comic_mixin([_comic_raw()])  # empty pages []
        with pytest.raises(ArtifactParseError, match="No page images"):
            await mixin.download_comic_images("nb-1", str(tmp_path / "out"))

    async def test_slide_deck_images_all_and_subset(self, tmp_path):
        mixin = _comic_mixin([_slide_deck_raw_with_pages(page_count=4)])
        mixin._download_url = AsyncMock(side_effect=_write_png)
        out_dir = tmp_path / "slides_png"

        result = await mixin.download_slide_deck_images("nb-1", str(out_dir), pages=[2, 4])

        assert result["path"] == str(out_dir)
        assert result["page_count"] == 4
        assert [Path(p).name for p in result["files"]] == [
            "slide_02.png",
            "slide_04.png",
        ]
        assert [p["page"] for p in result["pages"]] == [2, 4]
        assert result["pages"][0]["text"] == "PANEL 2\nDetails"

    async def test_comic_images_jpg_transforms_lh3_urls_and_saves_jpg(self, tmp_path):
        entry = _comic_raw_with_pages(page_count=2)
        entry[38][2][0][0][0] = "https://lh3.googleusercontent.com/notebooklm/comic_1=w1512-h2688"
        entry[38][2][1][0][0] = "https://lh3.googleusercontent.com/notebooklm/comic_2"
        mixin = _comic_mixin([entry])
        seen_urls: list[str] = []

        async def _capture_jpg(url, path, progress_callback=None):
            seen_urls.append(url)
            return await _write_jpg(url, path, progress_callback)

        mixin._download_url = AsyncMock(side_effect=_capture_jpg)
        out_dir = tmp_path / "comic_jpg"

        result = await mixin.download_comic_images("nb-1", str(out_dir), image_format="jpg")

        assert sorted(seen_urls) == [
            "https://lh3.googleusercontent.com/notebooklm/comic_1=w1512-h2688-rj",
            "https://lh3.googleusercontent.com/notebooklm/comic_2=rj",
        ]
        assert [Path(p).name for p in result["files"]] == ["page_01.jpg", "page_02.jpg"]
        assert result["pages"][0]["text"] == "PANEL 1\nDetails"
        for f in result["files"]:
            assert Path(f).read_bytes().startswith(b"\xff\xd8\xff")

    def test_format_google_image_url_cases(self):
        from notebooklm_tools.core.download import _format_google_image_url

        lh3_sized = "https://lh3.googleusercontent.com/notebooklm/abc=w1512-h2688"
        assert _format_google_image_url(lh3_sized, "png") == lh3_sized
        assert _format_google_image_url(lh3_sized, "jpg") == f"{lh3_sized}-rj"
        assert _format_google_image_url(f"{lh3_sized}-rj", "jpg") == f"{lh3_sized}-rj"
        assert (
            _format_google_image_url("https://lh3.google.com/notebooklm/abc", "jpg")
            == "https://lh3.google.com/notebooklm/abc=rj"
        )
        assert (
            _format_google_image_url("https://example.com/img=w100", "jpg")
            == "https://example.com/img=w100"
        )
        with pytest.raises(ValueError, match="Unsupported image format"):
            _format_google_image_url(lh3_sized, "gif")

    async def test_parallel_page_downloads_preserve_page_order(self, tmp_path):
        import asyncio

        mixin = _comic_mixin([_comic_raw_with_pages(page_count=5)])

        async def _staggered_png(url, path, progress_callback=None):
            # Reverse delay so later pages finish before earlier pages
            idx = int(url.rsplit("_", 1)[1])
            await asyncio.sleep((6 - idx) * 0.005)
            return await _write_png(url, path, progress_callback)

        mixin._download_url = AsyncMock(side_effect=_staggered_png)
        out_dir = tmp_path / "parallel_pages"

        result = await mixin.download_comic_images("nb-1", str(out_dir))

        assert [p["page"] for p in result["pages"]] == [1, 2, 3, 4, 5]
        assert [Path(p).name for p in result["files"]] == [
            "page_01.png",
            "page_02.png",
            "page_03.png",
            "page_04.png",
            "page_05.png",
        ]


@pytest.mark.parametrize(
    ("side", "expected"),
    [
        ("Plain text", "Plain text"),
        ({"flashcardContentBlock": [{"type": "text", "content": "Block text"}]}, "Block text"),
        (
            {
                "flashcardContentBlock": [
                    {"type": "text", "content": "Name it"},
                    {"type": "image", "content": "https://example.com/a.png"},
                ]
            },
            "Name it\n[image: https://example.com/a.png]",
        ),
        (None, ""),
    ],
)
def test_flashcard_text_handles_old_and_block_formats(side, expected):
    assert flashcard_text(side) == expected


class TestInteractiveSiteDownloads:
    """Tests for HTML login-redirect detection and type-10 site downloads."""

    def test_html_login_redirect_allows_real_generated_site_html(self):
        real_site = (
            b'<!DOCTYPE html><html lang="en"><head>'
            b'<meta name="artifact-type" content="narrative">'
            b"<title>CLI &amp; Auth Guide</title></head>"
            b"<body><p>Run nlm login to sign in with Google.</p></body></html>"
        )
        assert DownloadMixin._is_html_login_redirect(real_site) is False

    @pytest.mark.parametrize(
        ("chunk", "final_url"),
        [
            (b"<!doctype html><html><title>Sign in - Google Accounts</title></html>", ""),
            (b"<!doctype html><html><title>Sign in to Google</title></html>", ""),
            (b"<html><body>redirecting</body></html>", "https://accounts.google.com/v3/signin"),
            (b"<html><a href='https://accounts.google.com/ServiceLogin'>go</a></html>", ""),
        ],
    )
    def test_html_login_redirect_detects_google_login_pages(self, chunk, final_url):
        assert DownloadMixin._is_html_login_redirect(chunk, final_url=final_url) is True

    def test_download_site_ignores_xlsx_and_downloads_html_site(self, tmp_path):
        xlsx_raw = [None] * 25
        xlsx_raw[0] = "xlsx-1"
        xlsx_raw[2] = 10
        xlsx_raw[4] = 3
        xlsx_raw[24] = [
            "table.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "https://drive.google.com/viewer/upload?ds=tbl",
            "https://contribution.usercontent.google.com/download?c=tbl",
        ]

        site_raw = [None] * 25
        site_raw[0] = "site-1"
        site_raw[2] = 10
        site_raw[4] = 3
        site_raw[24] = [
            "My_App.html",
            "text/html",
            "https://drive.google.com/viewer/upload?ds=site",
            "https://contribution.usercontent.google.com/download?c=site",
        ]

        mixin = DownloadMixin.__new__(DownloadMixin)
        mixin._list_raw = MagicMock(return_value=[xlsx_raw, site_raw])
        mixin._download_url_sync = MagicMock(return_value=str(tmp_path / "app.html"))

        out = mixin.download_site("nb-1", str(tmp_path / "app.html"))

        assert out == str(tmp_path / "app.html")
        mixin._download_url_sync.assert_called_once_with(
            "https://contribution.usercontent.google.com/download?c=site",
            str(tmp_path / "app.html"),
        )

    def test_download_site_raises_not_ready_when_queued_and_error_when_failed(self, tmp_path):
        queued = [None] * 25
        queued[0] = "site-q"
        queued[2] = 10
        queued[4] = 2
        queued[24] = ["Pending.html", "text/html", None, None, None, [1, "prompt", "en", True]]

        failed = [None] * 25
        failed[0] = "site-f"
        failed[2] = 10
        failed[4] = 4
        failed[24] = ["Failed.html", "text/html", None, None, None, [1, "prompt", "en", True]]

        mixin = DownloadMixin.__new__(DownloadMixin)
        mixin._list_raw = MagicMock(return_value=[queued, failed])

        with pytest.raises(ArtifactNotReadyError):
            mixin.download_site("nb-1", str(tmp_path / "q.html"), artifact_id="site-q")

        with pytest.raises(ArtifactDownloadError, match="generation failed"):
            mixin.download_site("nb-1", str(tmp_path / "f.html"), artifact_id="site-f")

    def test_extract_app_data_error_log_omits_raw_html_payload(self, caplog):
        mixin = DownloadMixin.__new__(DownloadMixin)
        secret_html = "<html><body>PRIVATE_NOTEBOOK_SECRET_TEXT</body></html>"

        with (
            caplog.at_level("ERROR", logger="notebooklm_mcp.api"),
            pytest.raises(ArtifactParseError),
        ):
            mixin._extract_app_data(secret_html)

        assert "PRIVATE_NOTEBOOK_SECRET_TEXT" not in caplog.text
        assert f"{len(secret_html)} bytes" in caplog.text

    @pytest.mark.parametrize(
        "title",
        [
            b"System Design in Practice",
            b"UX Design Interactive Lab",
            b"OAuth 2.0 Sign In Flow Guide",
        ],
    )
    def test_html_login_redirect_does_not_false_positive_on_design_or_auth_titles(self, title):
        html_bytes = b"<!DOCTYPE html><html><head><title>" + title + b"</title></head></html>"
        assert DownloadMixin._is_html_login_redirect(html_bytes) is False

    @pytest.mark.parametrize(
        ("chunk", "final_url"),
        [
            (b"<html><head><title>Sign in</title></head></html>", ""),
            (b"<html><body>ok</body></html>", "https://sub.accounts.google.com/v3/signin"),
        ],
    )
    def test_html_login_redirect_detects_exact_title_and_subdomain(self, chunk, final_url):
        assert DownloadMixin._is_html_login_redirect(chunk, final_url=final_url) is True

    def test_download_data_table_excludes_type10_site_and_generic_file(self, tmp_path):
        site_raw = [None] * 25
        site_raw[0] = "site-1"
        site_raw[2] = 10
        site_raw[4] = 3
        site_raw[24] = [
            "App.html",
            "text/html",
            "https://drive.google.com/viewer/upload?ds=site",
            "https://contribution.usercontent.google.com/download?c=site",
        ]

        file_raw = [None] * 25
        file_raw[0] = "file-1"
        file_raw[2] = 10
        file_raw[4] = 3
        file_raw[24] = [
            "notes.pdf",
            "application/pdf",
            "https://drive.google.com/viewer/upload?ds=file",
            "https://contribution.usercontent.google.com/download?c=file",
        ]

        mixin = DownloadMixin.__new__(DownloadMixin)
        mixin._list_raw = MagicMock(return_value=[site_raw, file_raw])

        with pytest.raises(ArtifactNotReadyError):
            mixin.download_data_table("nb-1", str(tmp_path / "table.xlsx"))

    def test_download_file_omitted_id_excludes_site_and_xlsx(self, tmp_path):
        site_raw = [None] * 25
        site_raw[0] = "site-1"
        site_raw[2] = 10
        site_raw[4] = 3
        site_raw[24] = [
            "App.html",
            "text/html",
            "https://drive.google.com/viewer/upload?ds=site",
            "https://contribution.usercontent.google.com/download?c=site",
        ]

        xlsx_raw = [None] * 25
        xlsx_raw[0] = "xlsx-1"
        xlsx_raw[2] = 10
        xlsx_raw[4] = 3
        xlsx_raw[24] = [
            "table.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "https://drive.google.com/viewer/upload?ds=tbl",
            "https://contribution.usercontent.google.com/download?c=tbl",
        ]

        mixin = DownloadMixin.__new__(DownloadMixin)
        mixin._list_raw = MagicMock(return_value=[site_raw, xlsx_raw])

        with pytest.raises(ArtifactNotReadyError):
            mixin.download_file("nb-1", str(tmp_path / "out.bin"))

    def test_download_site_recognizes_failed_web_craft_without_filename_and_rejects_untrusted_url(
        self, tmp_path
    ):
        failed_no_filename = [None] * 25
        failed_no_filename[0] = "site-fail"
        failed_no_filename[2] = 10
        failed_no_filename[4] = 4
        failed_no_filename[24] = [None, None, None, None, None, [1, "prompt", "en", True]]

        mixin = DownloadMixin.__new__(DownloadMixin)
        mixin._list_raw = MagicMock(return_value=[failed_no_filename])

        with pytest.raises(ArtifactDownloadError, match="generation failed"):
            mixin.download_site("nb-1", str(tmp_path / "fail.html"), artifact_id="site-fail")

        untrusted_site = [None] * 25
        untrusted_site[0] = "site-bad-url"
        untrusted_site[2] = 10
        untrusted_site[4] = 3
        untrusted_site[24] = [
            "App.html",
            "text/html",
            None,
            "https://evil.example.com/app.html",
        ]
        mixin._list_raw = MagicMock(return_value=[untrusted_site])

        with pytest.raises(ArtifactParseError, match="trusted Google host"):
            mixin.download_site("nb-1", str(tmp_path / "bad.html"), artifact_id="site-bad-url")
