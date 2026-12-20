#!/usr/bin/env python3
"""Tests for StudioMixin."""

from unittest.mock import MagicMock

import pytest

from notebooklm_tools.core.base import BaseClient
from notebooklm_tools.core.studio import StudioMixin, classify_artifact_kind
from notebooklm_tools.core.utils import parse_timestamp


class TestStudioMixinImport:
    """Test that StudioMixin can be imported correctly."""

    def test_studio_mixin_import(self):
        """Test that StudioMixin can be imported."""
        assert StudioMixin is not None

    def test_studio_mixin_inherits_base(self):
        """Test that StudioMixin inherits from BaseClient."""
        assert issubclass(StudioMixin, BaseClient)

    def test_studio_mixin_has_creation_methods(self):
        """Test that StudioMixin has creation methods."""
        expected_methods = [
            "create_audio_overview",
            "create_video_overview",
            "create_infographic",
            "create_slide_deck",
            "create_report",
            "create_flashcards",
            "create_quiz",
            "create_data_table",
        ]
        for method in expected_methods:
            assert hasattr(StudioMixin, method), f"Missing method: {method}"

    def test_studio_mixin_has_status_methods(self):
        """Test that StudioMixin has status methods."""
        expected_methods = [
            "poll_studio_status",
            "get_studio_status",
            "delete_studio_artifact",
            "delete_mind_map",
        ]
        for method in expected_methods:
            assert hasattr(StudioMixin, method), f"Missing method: {method}"

    def test_studio_mixin_has_mind_map_methods(self):
        """Test that StudioMixin has mind map methods."""
        expected_methods = [
            "generate_mind_map",
            "save_mind_map",
            "list_mind_maps",
        ]
        for method in expected_methods:
            assert hasattr(StudioMixin, method), f"Missing method: {method}"


class TestStudioMixinMethods:
    """Test StudioMixin method behavior."""

    def test_create_report_validates_format(self):
        """Test that create_report validates report_format parameter."""
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        with pytest.raises(ValueError, match="Invalid report_format"):
            mixin.create_report("notebook-id", ["source-id"], report_format="invalid")

    def test_get_studio_status_is_alias(self):
        """Test that get_studio_status is an alias for poll_studio_status."""
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        # Verify method exists and is callable
        assert callable(mixin.get_studio_status)
        # Method docstring should indicate it's an alias
        assert "Alias" in mixin.get_studio_status.__doc__

    def test_normalize_studio_status_treats_audio_status_2_with_media_as_completed(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        artifact_data = [
            "art-1",
            "Audio Artifact",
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

        assert mixin._normalize_studio_status(artifact_data) == "completed"

    def test_normalize_studio_status_keeps_unverified_code_unknown(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        artifact_data = [
            "art-2",
            "Unknown Artifact",
            mixin.STUDIO_TYPE_REPORT,
            [],
            2,
        ]

        assert mixin._normalize_studio_status(artifact_data) == "unknown"

    def test_normalize_studio_status_handles_non_list_payloads(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        assert mixin._normalize_studio_status("unexpected-payload") == "unknown"
        assert mixin._normalize_studio_status({"status": 3}) == "unknown"
        assert mixin._normalize_studio_status(["too-short"]) == "unknown"

    def test_extract_audio_media_url_prefers_media_list_over_thumbnail_slot(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        artifact_data = [
            "art-1",
            "Audio Artifact",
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
                [
                    ["https://example.com/audio-stream.m3u8", 2],
                    ["https://example.com/audio.m4a", 1, "audio/mp4"],
                ],
                [],
            ],
        ]

        assert mixin._extract_audio_media_url(artifact_data) == "https://example.com/audio.m4a"

    def test_extract_artifact_source_ids_reads_top_level_field_any_type(self):
        """Top-level [3] is the documented, type-agnostic source field."""
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        artifact_data = [
            "art-1",
            "Report Artifact",
            mixin.STUDIO_TYPE_REPORT,
            [["uuid-x"], ["uuid-y"]],  # [3] Source IDs used
            3,
            None,
        ]

        assert mixin._extract_artifact_source_ids(artifact_data, mixin.STUDIO_TYPE_REPORT) == [
            "uuid-x",
            "uuid-y",
        ]

    def test_extract_artifact_source_ids_reads_live_triple_nested_shape(self):
        """Poll responses wrap each source UUID in two single-element lists."""
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        artifact_data = [
            "art-1",
            "Video Artifact",
            mixin.STUDIO_TYPE_VIDEO,
            [[["uuid-x"]], [["uuid-y"]]],
            3,
            None,
        ]

        assert mixin._extract_artifact_source_ids(artifact_data, mixin.STUDIO_TYPE_VIDEO) == [
            "uuid-x",
            "uuid-y",
        ]

    def test_extract_artifact_source_ids_accepts_flat_string_entries(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        artifact_data = [
            "art-1",
            "Audio Artifact",
            mixin.STUDIO_TYPE_AUDIO,
            ["uuid-a", "uuid-b"],  # bare strings instead of single-element lists
            2,
            None,
        ]

        assert mixin._extract_artifact_source_ids(artifact_data, mixin.STUDIO_TYPE_AUDIO) == [
            "uuid-a",
            "uuid-b",
        ]

    def test_extract_artifact_source_ids_falls_back_to_audio_options(self):
        """When the top-level field is empty, audio sources at [6][1][3] are used."""
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        artifact_data = [
            "art-1",
            "Audio Artifact",
            mixin.STUDIO_TYPE_AUDIO,
            [],  # empty top-level field -> forces the audio-options fallback
            2,
            None,
            [
                None,
                ["", 2, None, [["uuid-aaa"], ["uuid-bbb"]], "en", True, 1],
                "https://example.com/thumb",
                "https://example.com/thumb-dv",
                None,
                [["https://example.com/audio.m4a", 1, "audio/mp4"]],
                [],
            ],
        ]

        assert mixin._extract_artifact_source_ids(artifact_data, mixin.STUDIO_TYPE_AUDIO) == [
            "uuid-aaa",
            "uuid-bbb",
        ]

    def test_extract_artifact_source_ids_returns_empty_for_malformed_payload(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        artifact_data = [
            "art-1",
            "Audio Artifact",
            mixin.STUDIO_TYPE_AUDIO,
            [],
            2,
            None,
        ]

        assert mixin._extract_artifact_source_ids(artifact_data, mixin.STUDIO_TYPE_AUDIO) == []

    def test_poll_studio_status_uses_normalized_status_mapping(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        http_client = MagicMock()
        http_client.post.return_value = MagicMock(
            text="unused",
            raise_for_status=lambda: None,
        )

        mixin._get_client = MagicMock(return_value=http_client)
        mixin._build_request_body = MagicMock(return_value="body")
        mixin._build_url = MagicMock(return_value="url")
        mixin._parse_response = MagicMock(return_value=["parsed"])
        mixin._extract_rpc_result = MagicMock(
            return_value=[
                [
                    [
                        "art-1",
                        "Audio Artifact",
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
                ]
            ]
        )

        result = mixin.poll_studio_status("nb-1")

        assert result[0]["status"] == "completed"
        assert result[0]["audio_url"] == "https://example.com/audio.m4a"

    def test_poll_studio_status_identifies_mind_map_subtype(self):
        """Shared type code 4 with subtype 4 is a saved mind map, not flashcards."""
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._call_rpc = MagicMock(
            return_value=[
                [
                    [
                        "mind-map-1",
                        "Budget Map",
                        mixin.STUDIO_TYPE_FLASHCARDS,
                        [[["source-1"]]],
                        3,
                        None,
                        None,
                        None,
                        None,
                        ["", [4, None, None, "en", None, None, None, None, True]],
                    ]
                ]
            ]
        )

        result = mixin.poll_studio_status("nb-1")

        assert result[0]["artifact_id"] == "mind-map-1"
        assert result[0]["type"] == "mind_map"
        assert result[0]["flashcard_count"] is None

    def test_poll_studio_status_classifies_xlsx_data_table_artifact(self):
        """Studio type 10 is the downloadable XLSX data-table export."""
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        raw_artifact = [
            "xlsx-1",
            "sawn-lumber-design.xlsx",
            10,
            None,
            3,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            "cursor",
            None,
            None,
            [
                "sawn-lumber-design.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "https://drive.google.com/viewer/upload?ds=viewer-token",
                "https://contribution.usercontent.google/download?c=download-token",
            ],
        ]
        mixin._call_rpc = MagicMock(return_value=[[raw_artifact]])

        result = mixin.poll_studio_status("nb-1")

        assert result[0]["type"] == "data_table_xlsx"
        assert result[0]["download_filename"] == "sawn-lumber-design.xlsx"
        assert result[0]["mime_type"] == (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    def test_poll_studio_status_classifies_non_xlsx_type_10_as_file(self):
        """A type-10 Markdown export must not be routed through the XLSX downloader."""
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        raw_artifact = [
            "file-1",
            "analysis.md",
            10,
            [["source-1"]],
            3,
        ]
        raw_artifact.extend([None] * 20)
        raw_artifact[24] = [
            "analysis.md",
            "text/markdown",
            "https://drive.google.com/viewer/upload?ds=viewer-token",
        ]
        mixin._call_rpc = MagicMock(return_value=[[raw_artifact]])

        result = mixin.poll_studio_status("nb-1")

        assert result[0]["type"] == "file"
        assert result[0]["download_filename"] == "analysis.md"
        assert result[0]["mime_type"] == "text/markdown"

    def test_create_audio_overview_uses_normalized_status_mapping(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        http_client = MagicMock()
        http_client.post.return_value = MagicMock(
            text="unused",
            raise_for_status=lambda: None,
        )

        mixin._get_client = MagicMock(return_value=http_client)
        mixin._build_request_body = MagicMock(return_value="body")
        mixin._build_url = MagicMock(return_value="url")
        mixin._parse_response = MagicMock(return_value=["parsed"])
        mixin._extract_rpc_result = MagicMock(
            return_value=[
                [
                    "art-1",
                    "Audio Artifact",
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
            ]
        )

        result = mixin.create_audio_overview("nb-1", ["src-1"])

        assert result["status"] == "completed"

    def test_create_audio_overview_keeps_unknown_for_unexpected_payload_shape(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        http_client = MagicMock()
        http_client.post.return_value = MagicMock(
            text="unused",
            raise_for_status=lambda: None,
        )

        mixin._get_client = MagicMock(return_value=http_client)
        mixin._build_request_body = MagicMock(return_value="body")
        mixin._build_url = MagicMock(return_value="url")
        mixin._parse_response = MagicMock(return_value=["parsed"])
        mixin._extract_rpc_result = MagicMock(return_value=["unexpected-payload"])

        result = mixin.create_audio_overview("nb-1", ["src-1"])

        assert result["artifact_id"] is None
        assert result["status"] == "unknown"

    def test_revise_slide_deck_uses_normalized_failed_status(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._call_rpc = MagicMock(return_value=[["art-2", "Revised Deck", 8, None, 4]])

        result = mixin.revise_slide_deck("art-1", [(0, "Tighten slide title")])

        assert result == {
            "artifact_id": "art-2",
            "title": "Revised Deck",
            "original_artifact_id": "art-1",
            "status": "failed",
        }


class TestCinematicVideoConstant:
    """Test that the Cinematic video format constant is correctly defined."""

    def test_cinematic_constant_value(self):
        """VIDEO_FORMAT_CINEMATIC should be 3."""
        from notebooklm_tools.core import constants

        assert constants.VIDEO_FORMAT_CINEMATIC == 3

    def test_cinematic_code_mapper_lookup(self):
        """CodeMapper should resolve 'cinematic' to 3 and back."""
        from notebooklm_tools.core import constants

        assert constants.VIDEO_FORMATS.get_code("cinematic") == 3
        assert constants.VIDEO_FORMATS.get_name(3) == "cinematic"

    def test_custom_style_code_mapper_lookup(self):
        """CodeMapper should resolve 'custom' to 2 and back."""
        from notebooklm_tools.core import constants

        assert constants.VIDEO_STYLES.get_code("custom") == 2
        assert constants.VIDEO_STYLES.get_name(2) == "custom"


class TestShortVideoFormat:
    """Test the Short video format (code 4), verified via live network capture."""

    def test_short_constant_value(self):
        """VIDEO_FORMAT_SHORT should be 4."""
        from notebooklm_tools.core import constants

        assert constants.VIDEO_FORMAT_SHORT == 4

    def test_short_code_mapper_lookup(self):
        """CodeMapper should resolve 'short' to 4 and back."""
        from notebooklm_tools.core import constants

        assert constants.VIDEO_FORMATS.get_code("short") == 4
        assert constants.VIDEO_FORMATS.get_name(4) == "short"

    def test_short_inner_options_omit_language_and_style_add_trailing_flag(self):
        """Short sends null language, no visual style fields, and a trailing `1` flag.

        Matches the payload captured from a live NotebookLM request on 2026-06-30:
        [sources_simple, None, focus_prompt, None, 4, None, None, 1]
        """
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._get_all_source_ids = MagicMock(return_value=["src-1"])
        mixin._call_rpc = MagicMock(return_value=[["art-1", "Title", 3, [], 1]])

        mixin.create_video_overview(
            "nb-1",
            source_ids=["src-1"],
            format_code=4,
            language="en",
            focus_prompt="Key topic",
        )

        params = mixin._call_rpc.call_args[0][1]
        inner_options = params[2][8][2]
        assert inner_options == [[["src-1"]], None, "Key topic", None, 4, None, None, 1]

    def test_short_result_reports_no_visual_style_and_english_language(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._get_all_source_ids = MagicMock(return_value=["src-1"])
        mixin._call_rpc = MagicMock(return_value=[["art-1", "Title", 3, [], 1]])

        result = mixin.create_video_overview(
            "nb-1",
            source_ids=["src-1"],
            format_code=4,
            language="es",
            focus_prompt="Key topic",
        )

        assert result["format"] == "short"
        assert result["visual_style"] is None
        assert result["language"] == "en"


def test_list_mind_maps_excludes_prose_notes():
    """Issue: the notes store mixes notes and mind maps; only real mind maps
    (JSON content with children/nodes) may be returned as mind maps."""
    from unittest.mock import patch

    from notebooklm_tools.core.studio import StudioMixin

    mind_map_entry = [
        "mm-1",
        [
            "mm-1",
            '{"name": "Root", "children": []}',
            [None, None, [1700000000, 0]],
            None,
            "Real Map",
        ],
        1,
    ]
    note_entry = [
        "note-1",
        [
            "note-1",
            "To run Docling locally, follow these steps...",
            [None, None, None],
            None,
            "A Note",
        ],
        1,
    ]
    tombstone_entry = ["gone-1", None, 2]

    with (
        patch.object(StudioMixin, "_refresh_auth_tokens"),
        patch.object(StudioMixin, "_call_rpc") as mock_rpc,
    ):
        mock_rpc.return_value = [[note_entry, mind_map_entry, tombstone_entry]]
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        result = mixin.list_mind_maps("nb-1")

    assert len(result) == 1
    assert result[0]["mind_map_id"] == "mm-1"
    assert result[0]["title"] == "Real Map"


def _raw_type4_artifact(artifact_id, title, format_code):
    """Raw poll entry for a type-4 (interactive) studio artifact."""
    return [
        artifact_id,
        title,
        4,  # STUDIO_TYPE_FLASHCARDS — shared by flashcards/quiz/mind map
        None,
        3,  # completed
        None,
        None,
        None,
        None,
        ["", [format_code, None, None, "en", None, None, None, None, True]],
    ]


def test_poll_studio_status_classifies_type4_subtypes():
    """Type-4 artifacts split by format code: 1=flashcards, 2=quiz, 4=mind map."""
    from unittest.mock import patch

    from notebooklm_tools.core.studio import StudioMixin

    raw = [
        _raw_type4_artifact("f-1", "Cards", 1),
        _raw_type4_artifact("q-1", "Quiz", 2),
        _raw_type4_artifact("mm-1", "Map", 4),
    ]
    with (
        patch.object(StudioMixin, "_refresh_auth_tokens"),
        patch.object(StudioMixin, "_call_rpc") as mock_rpc,
    ):
        mock_rpc.return_value = [raw]
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        artifacts = mixin.poll_studio_status("nb-1")

    types = {a["artifact_id"]: a["type"] for a in artifacts}
    assert types == {"f-1": "flashcards", "q-1": "quiz", "mm-1": "mind_map"}


# =============================================================================
# Comic (type 12): create payload, status, classification, poll isolation
# =============================================================================

_COMIC_OPTIONS = [
    "steer",  # 0 steering prompt
    "en",  # 1 language
    1,  # 2 style (watercolor)
    None,  # 3 unknown
    None,  # 4 unknown
    None,  # 5 unknown
    True,  # 6 portrait
    3,  # 7 length (long)
    None,  # 8 unknown
]


def _raw_comic(artifact_id="c-1", status=3, payload="absent", type_code=12):
    """Raw poll entry for a comic; ``payload`` replaces index 38 when given."""
    entry = [artifact_id, "Comic", type_code, [["src-1"]], status] + [None] * 34
    if payload != "absent":
        entry[38] = payload
    return entry


def _poll_with(raw_entries):
    mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
    mixin._call_rpc = MagicMock(return_value=[raw_entries])
    return mixin.poll_studio_status("nb-1")


class TestCreateComicPayload:
    def _create(self, **kwargs):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._call_rpc = MagicMock(return_value=[["c-new", None, 12, None, 2]])
        result = mixin.create_comic("nb-1", ["src-1", "src-2"], **kwargs)
        return mixin, result

    def test_payload_golden(self):
        mixin, result = self._create(
            comic_style_code=1,
            comic_length_code=3,
            portrait=True,
            language="en",
            focus_prompt="steer",
        )

        params = mixin._call_rpc.call_args[0][1]
        assert params[0] == [2]
        assert params[1] == "nb-1"
        content = params[2]
        assert len(content) == 39
        assert content[2] == 12
        assert content[3] == [[["src-1"]], [["src-2"]]]
        for index in range(4, 38):
            assert content[index] is None, index
        assert content[38] == [_COMIC_OPTIONS, ""]

        assert result == {
            "artifact_id": "c-new",
            "notebook_id": "nb-1",
            "type": "comic",
            "status": "queued",
            "style": "watercolor",
            "length": "long",
            "orientation": "portrait",
            "language": "en",
        }

    def test_defaults_send_none_prompt_and_landscape(self):
        mixin, result = self._create(language="en")

        content = mixin._call_rpc.call_args[0][1][2]
        options = content[38][0]
        assert options[0] is None  # empty prompt -> None
        assert options[2] == 6  # Default style
        assert options[6] is False  # landscape
        assert options[7] == 2  # medium
        assert result["style"] == "default"
        assert result["length"] == "medium"
        assert result["orientation"] == "landscape"

    def test_sources_default_to_all_notebook_sources(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._get_all_source_ids = MagicMock(return_value=["s-a"])
        mixin._call_rpc = MagicMock(return_value=[["c-1", None, None, None, 1]])

        mixin.create_comic("nb-1", language="en")

        mixin._get_all_source_ids.assert_called_once_with("nb-1")
        assert mixin._call_rpc.call_args[0][1][2][3] == [[["s-a"]]]

    def test_no_sources_raises(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._get_all_source_ids = MagicMock(return_value=[])
        mixin._call_rpc = MagicMock()

        with pytest.raises(ValueError, match="No sources found"):
            mixin.create_comic("nb-1", language="en")
        mixin._call_rpc.assert_not_called()

    def test_empty_result_returns_none(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._call_rpc = MagicMock(return_value=None)

        assert mixin.create_comic("nb-1", ["s"], language="en") is None


class TestComicStatusAndExtraction:
    def test_comic_steering_prompt_reported_as_custom_instructions(self):
        options = ["Explain the paradox", "en", 1, None, None, None, False, 2, 1]

        (artifact,) = _poll_with([_raw_comic(payload=[options, "Title", [], None])])

        assert artifact["custom_instructions"] == "Explain the paradox"

    def test_comic_created_at_uses_creation_slot_not_completion(self):
        raw = _raw_comic(payload=[_COMIC_OPTIONS, "", [], None])
        raw[10] = [1796775039, 0]  # completion
        raw[15] = [1796774274, 0]  # creation

        (artifact,) = _poll_with([raw])

        assert artifact["created_at"] == parse_timestamp([1796774274, 0])

    def test_comic_url_and_page_count_extracted(self):
        pages = [[["https://lh3.example/p1", 2688, 1512], "cap", "text"]] * 5
        payload = [_COMIC_OPTIONS, "", pages, "https://contribution.example/download?id=1"]

        (artifact,) = _poll_with([_raw_comic(payload=payload)])

        assert artifact["type"] == "comic"
        assert artifact["status"] == "completed"
        assert artifact["comic_url"] == "https://contribution.example/download?id=1"
        assert artifact["comic_page_count"] == 5

    @pytest.mark.parametrize(
        "payload",
        [
            None,
            [],
            [_COMIC_OPTIONS],
            [_COMIC_OPTIONS, "", [None, [[]]], None],
            [_COMIC_OPTIONS, "", "not-a-list", 42],
        ],
        ids=["none", "empty", "options-only", "truncated-pages", "wrong-types"],
    )
    def test_truncated_comic_payload_never_raises(self, payload):
        (artifact,) = _poll_with([_raw_comic(payload=payload)])

        assert artifact["type"] == "comic"
        assert artifact["comic_url"] is None

    def test_malformed_comic_next_to_audio_and_slide_deck(self):
        audio = [
            "a-1",
            "Audio",
            1,
            [],
            3,
            None,
            [None, ["", 2, None, [["src-1"]], "en", True, 1]],
        ]
        slide_deck = [
            "s-1",
            "Deck",
            8,
            [],
            3,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            [[None, "en", 1, 3]],
        ]
        malformed = ["c-bad", "Comic", 12, None, None]

        artifacts = _poll_with([audio, malformed, slide_deck])

        by_id = {a["artifact_id"]: a for a in artifacts}
        assert set(by_id) == {"a-1", "c-bad", "s-1"}
        assert by_id["a-1"]["type"] == "audio"
        assert by_id["s-1"]["type"] == "slide_deck"
        assert by_id["c-bad"]["type"] == "comic"
        assert by_id["c-bad"]["status"] == "unknown"

    def test_per_artifact_exception_isolated_with_minimal_entry(self, caplog):
        # An unhashable type code makes the type-name lookup raise TypeError.
        bad = ["c-broken", "Broken", [12], None, 3]
        good = _raw_comic(artifact_id="c-good", status=3, payload=None)

        with caplog.at_level("DEBUG", logger="notebooklm_mcp.api"):
            artifacts = _poll_with([bad, good])

        by_id = {a["artifact_id"]: a for a in artifacts}
        assert by_id["c-broken"] == {
            "artifact_id": "c-broken",
            "title": "Broken",
            "type": "unknown",
            "status": "unknown",
            "created_at": None,
            "custom_instructions": None,
            "source_ids": [],
            "visual_style_prompt": None,
            "audio_url": None,
            "audio_video_url": None,
            "video_url": None,
            "infographic_url": None,
            "slide_deck_url": None,
            "slide_deck_page_count": None,
            "comic_url": None,
            "comic_page_count": None,
            "pages": None,
            "download_filename": None,
            "mime_type": None,
            "site_language": None,
            "report_content": None,
            "report_prompt": None,
            "report_language": None,
            "report_elements": None,
            "flashcard_count": None,
            "duration_seconds": None,
            "audio_format": None,
            "target_duration_minutes": None,
            "archetype_id": None,
            "show_description": None,
            "speaker_descriptions": None,
            "sound_direction": None,
        }
        assert by_id["c-good"]["type"] == "comic"
        assert any("Could not parse studio artifact" in r.getMessage() for r in caplog.records)

    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            (1, "in_progress"),
            (2, "queued"),
            (3, "completed"),
            (4, "failed"),
            (5, "suggested"),
            (9, "unknown"),
        ],
    )
    def test_comic_status_codes(self, status, expected):
        assert (
            StudioMixin(cookies={"test": "cookie"}, csrf_token="test")._normalize_studio_status(
                _raw_comic(status=status)
            )
            == expected
        )

    def test_type_2_status_2_stays_unknown(self):
        raw = ["r-1", "Report", 2, [], 2]
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        assert mixin._normalize_studio_status(raw) == "unknown"

    def test_classify_comic(self):
        assert classify_artifact_kind(_raw_comic()) == "comic"

    @pytest.mark.parametrize(
        ("subtype", "expected_poll", "expected_classify"),
        [
            (None, "flashcards", "flashcards"),
            (1, "flashcards", "flashcards"),
            (2, "quiz", "quiz"),
            (4, "mind_map", "mind_map"),
            (99, "flashcards", "unsupported"),
        ],
    )
    def test_type4_subtype_regression(self, subtype, expected_poll, expected_classify):
        raw = _raw_type4_artifact("t4-1", "Interactive", 4)
        raw[9] = ["", [subtype, None, None, "en"]]
        assert _poll_with([raw])[0]["type"] == expected_poll
        assert classify_artifact_kind(raw) == expected_classify


class TestDeleteStudioArtifactFallback:
    def test_standard_delete_failure_for_non_mind_map_returns_false(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._call_rpc = MagicMock(side_effect=RuntimeError("rejected"))
        mixin.list_mind_maps = MagicMock(return_value=[{"mind_map_id": "mm-1"}])
        mixin.delete_mind_map = MagicMock(return_value=True)

        assert mixin.delete_studio_artifact("comic-1", notebook_id="nb-1") is False
        mixin.delete_mind_map.assert_not_called()

    def test_standard_delete_failure_for_mind_map_still_falls_back(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._call_rpc = MagicMock(side_effect=RuntimeError("rejected"))
        mixin.list_mind_maps = MagicMock(return_value=[{"mind_map_id": "mm-1"}])
        mixin.delete_mind_map = MagicMock(return_value=True)

        assert mixin.delete_studio_artifact("mm-1", notebook_id="nb-1") is True
        mixin.delete_mind_map.assert_called_once_with("nb-1", "mm-1")

    def test_listing_failure_is_not_a_false_success(self):
        mixin = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        mixin._call_rpc = MagicMock(side_effect=RuntimeError("rejected"))
        mixin.list_mind_maps = MagicMock(side_effect=RuntimeError("list failed"))
        mixin.delete_mind_map = MagicMock(return_value=True)

        assert mixin.delete_studio_artifact("comic-1", notebook_id="nb-1") is False
        mixin.delete_mind_map.assert_not_called()


@pytest.mark.parametrize(
    ("args", "changes"),
    [
        (([(1, "night")], [], None), [[[1, "night"]]]),
        (([], [], [0, 2]), [None, None, [0, 2]]),
        (([], ["new"], [0, -1]), [None, [["new"]], [0, -1]]),
        (([(2, "green")], ["new"], [0, 1, -1, 2]), [[[2, "green"]], [["new"]], [0, 1, -1, 2]]),
    ],
)
def test_revise_comic_matches_captured_wire_format(args, changes):
    client = StudioMixin.__new__(StudioMixin)
    client._call_rpc = MagicMock(return_value=[["c-2", "Title", 12, None, 1]])

    result = client.revise_comic("c-1", *args)

    rpc_id, params = client._call_rpc.call_args.args
    assert rpc_id == "KmcKPe"
    assert params == [
        [2, None, None, [1] + [None] * 9 + [[1]], [[1, 25, 4, 8, 10, 14, 2, 3, 6]]],
        "c-1",
        changes,
    ]
    assert result["artifact_id"] == "c-2"


class TestInteractiveSiteCore:
    """Tests for interactive site (type 10, text/html) creation and status parsing."""

    def test_create_site_wire_payload(self):
        client = StudioMixin.__new__(StudioMixin)
        client._call_rpc = MagicMock(return_value=[["site-1", "My App", 10, None, 2]])

        result = client.create_site(
            "nb-1",
            source_ids=["src-1", "src-2"],
            language="es",
            focus_prompt="Build a playful interactive science lab",
        )

        rpc_id, params, path = client._call_rpc.call_args.args
        assert rpc_id == client.RPC_CREATE_STUDIO
        assert path == "/notebook/nb-1"
        assert params[0] == [2]
        assert params[1] == "nb-1"
        content = params[2]
        assert len(content) == 25
        assert content[2] == 10
        assert content[3] == [[["src-1"]], [["src-2"]]]
        assert content[24] == [
            None,
            None,
            None,
            None,
            None,
            [1, "Build a playful interactive science lab", "es", True],
        ]
        assert result == {
            "artifact_id": "site-1",
            "notebook_id": "nb-1",
            "type": "site",
            "status": "queued",
            "language": "es",
        }

    def test_create_site_empty_focus_sends_none(self):
        client = StudioMixin.__new__(StudioMixin)
        client._call_rpc = MagicMock(return_value=[["site-auto", "Auto Site", 10, None, 2]])

        result = client.create_site(
            "nb-1",
            source_ids=["src-1"],
            language="en",
            focus_prompt="",
        )

        content = client._call_rpc.call_args.args[1][2]
        assert content[24] == [
            None,
            None,
            None,
            None,
            None,
            [1, None, "en", True],
        ]
        assert result["artifact_id"] == "site-auto"
        assert result["type"] == "site"

    def test_create_site_requires_sources(self):
        client = StudioMixin.__new__(StudioMixin)
        client._get_all_source_ids = MagicMock(return_value=[])

        with pytest.raises(ValueError, match="No sources found"):
            client.create_site("nb-1", focus_prompt="Build an app")

    def test_poll_studio_status_parses_site_prompt_status_and_unescapes_title(self):
        client = StudioMixin.__new__(StudioMixin)
        raw_site = [None] * 38
        raw_site[0] = "site-1"
        raw_site[1] = "Math &amp; Brain Arcade"
        raw_site[2] = 10
        raw_site[3] = [[["src-1"], None, 5]]
        raw_site[4] = 3
        raw_site[10] = [1796784557, 0]
        raw_site[24] = [
            "Math__amp__Brain_Arcade.html",
            "text/html",
            "https://drive.google.com/viewer/upload?ds=abc",
            "https://contribution.usercontent.google.com/download?c=xyz",
            None,
            [1, "Build a vibrant kids arcade web app", "en", True],
        ]

        raw_queued = [None] * 25
        raw_queued[0] = "site-2"
        raw_queued[1] = "Pending Site"
        raw_queued[2] = 10
        raw_queued[4] = 2
        raw_queued[24] = [
            "Pending_Site.html",
            "text/html",
            None,
            None,
            None,
            [1, "Build another app", "en", True],
        ]

        raw_xlsx = [None] * 25
        raw_xlsx[0] = "xlsx-1"
        raw_xlsx[1] = "Table"
        raw_xlsx[2] = 10
        raw_xlsx[4] = 3
        raw_xlsx[24] = [
            "table.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "https://drive.google.com/viewer/upload?ds=tbl",
        ]

        client._call_rpc = MagicMock(return_value=[[raw_site, raw_queued, raw_xlsx]])

        artifacts = client.poll_studio_status("nb-1")
        by_id = {a["artifact_id"]: a for a in artifacts}

        assert by_id["site-1"]["type"] == "site"
        assert by_id["site-1"]["title"] == "Math & Brain Arcade"
        assert by_id["site-1"]["status"] == "completed"
        assert by_id["site-1"]["custom_instructions"] == "Build a vibrant kids arcade web app"
        assert by_id["site-1"]["site_language"] == "en"
        assert by_id["site-1"]["source_ids"] == ["src-1"]
        assert by_id["site-1"]["download_filename"] == "Math__amp__Brain_Arcade.html"
        assert by_id["site-1"]["mime_type"] == "text/html"

        assert by_id["site-2"]["type"] == "site"
        assert by_id["site-2"]["status"] == "queued"
        assert by_id["site-2"]["custom_instructions"] == "Build another app"
        assert by_id["site-2"]["site_language"] == "en"

        assert by_id["xlsx-1"]["type"] == "data_table_xlsx"
        assert by_id["xlsx-1"]["site_language"] is None

    def test_poll_studio_status_classifies_web_craft_site_before_filename_populated(self):
        client = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        raw_pending = [None] * 25
        raw_pending[0] = "site-pending"
        raw_pending[1] = "Kids &amp; Science Lab"
        raw_pending[2] = 10
        raw_pending[4] = 2
        raw_pending[24] = [None, None, None, None, None, [1, "Build kids lab", "en", True]]

        client._call_rpc = MagicMock(return_value=[[raw_pending]])

        artifacts = client.poll_studio_status("nb-1")
        assert len(artifacts) == 1
        assert artifacts[0]["type"] == "site"
        assert artifacts[0]["title"] == "Kids & Science Lab"
        assert artifacts[0]["status"] == "queued"
        assert artifacts[0]["custom_instructions"] == "Build kids lab"
        assert artifacts[0]["site_language"] == "en"

    def test_poll_studio_status_extracts_trimmed_site_language_and_sources(self):
        client = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        raw_site = [None] * 25
        raw_site[0] = "site-es"
        raw_site[1] = "Laboratorio"
        raw_site[2] = 10
        raw_site[3] = [[["src-a"]], [["src-b"]]]
        raw_site[4] = 3
        raw_site[24] = [
            "Laboratorio.html",
            "text/html",
            None,
            None,
            None,
            [1, "   ", " es-419 ", True],
        ]
        client._call_rpc = MagicMock(return_value=[[raw_site]])

        (artifact,) = client.poll_studio_status("nb-1")

        assert artifact["type"] == "site"
        assert artifact["custom_instructions"] is None
        assert artifact["site_language"] == "es-419"
        assert artifact["source_ids"] == ["src-a", "src-b"]

    def test_rename_and_delete_site_artifact(self):
        client = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")
        client._call_rpc = MagicMock(return_value=[])

        assert client.rename_studio_artifact("site-1", "Renamed Site") is True
        rpc_id, params = client._call_rpc.call_args.args
        assert rpc_id == client.RPC_RENAME_ARTIFACT
        assert params == [["site-1", "Renamed Site"], [["title"]]]

        client._call_rpc.reset_mock()
        assert client.delete_studio_artifact("site-1", notebook_id="nb-1") is True
        rpc_id, params = client._call_rpc.call_args.args
        assert rpc_id == client.RPC_DELETE_STUDIO
        assert params == [[2], "site-1"]

    def test_poll_studio_status_extracts_visual_pages_for_comic_and_slide_deck(self):
        client = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        raw_comic = [None] * 39
        raw_comic[0] = "comic-1"
        raw_comic[1] = "Demo Comic"
        raw_comic[2] = StudioMixin.STUDIO_TYPE_COMIC
        raw_comic[4] = 3
        raw_comic[38] = [
            ["Focus prompt", "en", 6],
            "Demo Comic",
            [
                [
                    ["https://lh3.googleusercontent.com/c1=w1512-h2688", 1512, 2688],
                    "Maya discovers comics.",
                    "PANEL 1\nMaya: Hello!",
                ]
            ],
            "https://contribution.usercontent.google.com/download?id=pdf",
        ]

        raw_deck = [None] * 17
        raw_deck[0] = "deck-1"
        raw_deck[1] = "Demo Deck"
        raw_deck[2] = StudioMixin.STUDIO_TYPE_SLIDE_DECK
        raw_deck[4] = 3
        raw_deck[16] = [
            ["Deck prompt", "en", 2, 1],
            "Demo Deck",
            [
                [
                    ["https://lh3.googleusercontent.com/s1=w1376-h768", 1376, 768],
                    "Intro slide.",
                    "TITLE SLIDE\nWelcome",
                ]
            ],
            "https://contribution.usercontent.google.com/download?id=deck-pdf",
            "https://contribution.usercontent.google.com/download?id=deck-pptx",
        ]

        client._call_rpc = MagicMock(return_value=[[raw_comic, raw_deck]])
        artifacts = client.poll_studio_status("nb-1")
        by_id = {a["artifact_id"]: a for a in artifacts}

        assert by_id["comic-1"]["comic_page_count"] == 1
        assert by_id["comic-1"]["pages"] == [
            {
                "page": 1,
                "width": 1512,
                "height": 2688,
                "caption": "Maya discovers comics.",
                "text": "PANEL 1\nMaya: Hello!",
            }
        ]
        assert by_id["deck-1"]["slide_deck_page_count"] == 1
        assert by_id["deck-1"]["pages"] == [
            {
                "page": 1,
                "width": 1376,
                "height": 768,
                "caption": "Intro slide.",
                "text": "TITLE SLIDE\nWelcome",
            }
        ]

    def test_poll_studio_status_extracts_immersive_audio_video_duration_and_production_spec(self):
        client = StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

        raw_immersive = [
            "imm-1",
            "The Corroded Bronze Gears",
            StudioMixin.STUDIO_TYPE_AUDIO,
            [[["src-1"]]],
            3,
            None,
            [
                None,
                [
                    "Take a museum walk through the gears.",
                    None,
                    None,
                    [["src-1"]],
                    "en",
                    None,
                    6,
                    "field_tape",
                    5,
                    "A field-tape tour of the bronze gears.",
                    [["Clara", "Warm curator"], ["Theo", "Curious engineer"]],
                    "Echoing museum gallery ambience with quiet footsteps.",
                ],
                None,
                None,
                None,
                [
                    ["https://example.com/audio-hls", 1, "audio/mp4"],
                    ["https://example.com/audio.m4a", 4, "audio/mp4"],
                    ["https://example.com/visualizer.mp4", 4, "video/mp4"],
                ],
                [299, 135999000],
            ],
        ]

        client._call_rpc = MagicMock(return_value=[[raw_immersive]])
        artifacts = client.poll_studio_status("nb-1")

        assert len(artifacts) == 1
        art = artifacts[0]
        assert art["audio_format"] == "immersive"
        assert art["target_duration_minutes"] == 5
        assert art["archetype_id"] == "field_tape"
        assert art["audio_url"] == "https://example.com/audio-hls"
        assert art["audio_video_url"] == "https://example.com/visualizer.mp4"
        assert art["duration_seconds"] == 299
        assert art["show_description"] == "A field-tape tour of the bronze gears."
        assert art["speaker_descriptions"] == [
            {"name": "Clara", "description": "Warm curator"},
            {"name": "Theo", "description": "Curious engineer"},
        ]
        assert art["sound_direction"] == "Echoing museum gallery ambience with quiet footsteps."
