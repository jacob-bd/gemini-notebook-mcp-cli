"""Tests for services.studio module."""

import json
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from notebooklm_tools.core import constants
from notebooklm_tools.core.errors import ResourceExhaustedError, RPCDriftError, RPCError
from notebooklm_tools.services import studio as studio_module
from notebooklm_tools.services.errors import ServiceError, ValidationError
from notebooklm_tools.services.studio import (
    VALID_ARTIFACT_TYPES,
    _normalize_video_style,
    create_artifact,
    delete_artifact,
    get_studio_status,
    rename_artifact,
    resolve_code,
    revise_artifact,
    revise_comic,
    validate_artifact_type,
)


@pytest.fixture
def mock_client():
    client = MagicMock()
    # Source resolution
    client.get_notebook_sources_with_types.return_value = [
        {"id": "src-1", "title": "Source 1"},
        {"id": "src-2", "title": "Source 2"},
    ]
    # Standard creation result
    client.create_audio_overview.return_value = {"artifact_id": "art-1", "status": "in_progress"}
    client.create_video_overview.return_value = {"artifact_id": "art-2", "status": "in_progress"}
    client.create_infographic.return_value = {"artifact_id": "art-3", "status": "in_progress"}
    client.create_slide_deck.return_value = {"artifact_id": "art-4", "status": "in_progress"}
    client.create_report.return_value = {"artifact_id": "art-5", "status": "in_progress"}
    client.create_flashcards.return_value = {"artifact_id": "art-6", "status": "in_progress"}
    client.create_quiz.return_value = {"artifact_id": "art-7", "status": "in_progress"}
    client.create_data_table.return_value = {"artifact_id": "art-8", "status": "in_progress"}
    # Mind map
    client.generate_mind_map.return_value = {
        "mind_map_json": json.dumps({"name": "Root", "children": [{"name": "A"}, {"name": "B"}]}),
    }
    client.save_mind_map.return_value = {
        "mind_map_id": "mm-1",
        "title": "My Map",
        "mind_map_json": json.dumps({"name": "Root", "children": [{"name": "A"}, {"name": "B"}]}),
    }
    # Status
    client.poll_studio_status.return_value = [
        {"artifact_id": "a1", "type": "audio", "status": "completed"},
        {"artifact_id": "a2", "type": "report", "status": "in_progress"},
    ]
    client.list_mind_maps.return_value = [
        {"mind_map_id": "mm-1", "title": "Map 1"},
    ]
    # Rename/delete
    client.rename_studio_artifact.return_value = True
    client.delete_studio_artifact.return_value = True
    return client


class TestValidateArtifactType:
    """Test validate_artifact_type function."""

    @pytest.mark.parametrize("artifact_type", sorted(VALID_ARTIFACT_TYPES))
    def test_valid_types_pass(self, artifact_type):
        validate_artifact_type(artifact_type)  # should not raise

    def test_invalid_type_raises(self):
        with pytest.raises(ValidationError, match="Unknown artifact type"):
            validate_artifact_type("podcast")


class TestResolveCode:
    """Test resolve_code function."""

    def test_valid_code(self):
        mapper = MagicMock()
        mapper.get_code.return_value = 42
        assert resolve_code(mapper, "deep_dive", "audio format") == 42

    def test_invalid_code_raises(self):
        mapper = MagicMock()
        mapper.get_code.side_effect = ValueError("Unknown")
        mapper.names = ["a", "b"]
        with pytest.raises(ValidationError, match="Unknown audio format"):
            resolve_code(mapper, "bad", "audio format")


class TestCreateArtifact:
    """Test create_artifact function."""

    def test_create_audio(self, mock_client):
        result = create_artifact(mock_client, "nb-1", "audio")
        assert result["artifact_type"] == "audio"
        assert result["artifact_id"] == "art-1"
        assert "generation started" in result["message"].lower()

    def test_create_video(self, mock_client):
        result = create_artifact(mock_client, "nb-1", "video")
        assert result["artifact_type"] == "video"
        assert result["artifact_id"] == "art-2"

    def test_create_video_cinematic(self, mock_client):
        """Cinematic format resolves to code 3 and calls client correctly."""
        result = create_artifact(mock_client, "nb-1", "video", video_format="cinematic")
        assert result["artifact_type"] == "video"
        assert result["artifact_id"] == "art-2"
        # Verify format_code=3 (VIDEO_FORMAT_CINEMATIC) was passed
        call_kwargs = mock_client.create_video_overview.call_args
        assert call_kwargs[1]["format_code"] == 3

    def test_create_video_custom_style_prompt_implies_custom_style(self, mock_client):
        result = create_artifact(
            mock_client,
            "nb-1",
            "video",
            video_style_prompt="children's storybook illustration",
        )
        assert result["artifact_type"] == "video"
        call_kwargs = mock_client.create_video_overview.call_args
        assert call_kwargs[1]["visual_style_code"] is None
        assert call_kwargs[1]["visual_style_prompt"] == "children's storybook illustration"

    def test_create_video_style_and_focus_are_sent_separately(self, mock_client):
        create_artifact(
            mock_client,
            "nb-1",
            "video",
            video_style_prompt="storybook",
            focus_prompt="explain slowly",
        )
        call_kwargs = mock_client.create_video_overview.call_args
        assert call_kwargs[1]["focus_prompt"] == "explain slowly"
        assert call_kwargs[1]["visual_style_prompt"] == "storybook"

    def test_create_video_invalid_format(self, mock_client):
        """Invalid video format raises ValidationError."""
        with pytest.raises(ValidationError, match="Unknown video format"):
            create_artifact(mock_client, "nb-1", "video", video_format="invalid_format")

    def test_create_video_custom_style_requires_prompt(self, mock_client):
        with pytest.raises(ValidationError, match="requires --style-prompt"):
            create_artifact(mock_client, "nb-1", "video", visual_style="custom")

    def test_create_video_style_prompt_rejects_fixed_style(self, mock_client):
        with pytest.raises(ValidationError, match="only be used with --style custom"):
            create_artifact(
                mock_client,
                "nb-1",
                "video",
                visual_style="classic",
                video_style_prompt="storybook",
            )

    def test_create_video_cinematic_maps_style_prompt_to_focus(self, mock_client):
        """Cinematic --style-prompt is remapped to focus_prompt (custom_instructions)."""
        result = create_artifact(
            mock_client,
            "nb-1",
            "video",
            video_format="cinematic",
            video_style_prompt="storybook illustration",
        )
        assert result["artifact_type"] == "video"
        call_kwargs = mock_client.create_video_overview.call_args
        assert call_kwargs[1]["focus_prompt"] == "storybook illustration"
        assert call_kwargs[1]["visual_style_prompt"] == ""

    def test_create_video_cinematic_merges_style_prompt_and_focus(self, mock_client):
        """Cinematic with both --style-prompt and --focus merges them."""
        create_artifact(
            mock_client,
            "nb-1",
            "video",
            video_format="cinematic",
            video_style_prompt="storybook illustration",
            focus_prompt="explain quantum physics",
        )
        call_kwargs = mock_client.create_video_overview.call_args
        assert "explain quantum physics" in call_kwargs[1]["focus_prompt"]
        assert "storybook illustration" in call_kwargs[1]["focus_prompt"]
        assert call_kwargs[1]["visual_style_prompt"] == ""

    def test_create_video_cinematic_rejects_style(self, mock_client):
        """Cinematic still rejects --style (style codes don't apply)."""
        with pytest.raises(ValidationError, match="does not support --style") as exc_info:
            create_artifact(
                mock_client,
                "nb-1",
                "video",
                video_format="cinematic",
                visual_style="classic",
            )
        assert "--focus" in str(exc_info.value)

    def test_create_video_short(self, mock_client):
        """Short format resolves to code 4 and calls client correctly."""
        result = create_artifact(mock_client, "nb-1", "video", video_format="short")
        assert result["artifact_type"] == "video"
        assert result["artifact_id"] == "art-2"
        call_kwargs = mock_client.create_video_overview.call_args
        assert call_kwargs[1]["format_code"] == 4

    def test_create_video_short_maps_style_prompt_to_focus(self, mock_client):
        """Short --style-prompt is remapped to focus_prompt (no visual style picker)."""
        result = create_artifact(
            mock_client,
            "nb-1",
            "video",
            video_format="short",
            video_style_prompt="key takeaways",
        )
        assert result["artifact_type"] == "video"
        call_kwargs = mock_client.create_video_overview.call_args
        assert call_kwargs[1]["focus_prompt"] == "key takeaways"
        assert call_kwargs[1]["visual_style_prompt"] == ""

    def test_create_video_short_adds_non_english_language_requirement(self, mock_client):
        create_artifact(
            mock_client,
            "nb-1",
            "video",
            video_format="short",
            language="de",
            focus_prompt="Explain the key ideas",
        )

        focus_prompt = mock_client.create_video_overview.call_args.kwargs["focus_prompt"]
        assert "de" in focus_prompt
        assert "narration, subtitles, and all on-screen text" in focus_prompt
        assert focus_prompt.endswith("Explain the key ideas")

    def test_create_video_short_rejects_style(self, mock_client):
        """Short still rejects --style (style codes don't apply)."""
        with pytest.raises(ValidationError, match="does not support --style") as exc_info:
            create_artifact(
                mock_client,
                "nb-1",
                "video",
                video_format="short",
                visual_style="classic",
            )
        assert "--focus" in str(exc_info.value)

    def test_resource_exhausted_gives_retry_hint(self, mock_client):
        """ResourceExhaustedError wraps with user-friendly retry message."""
        mock_client.create_infographic.side_effect = ResourceExhaustedError(
            "API error (code 8): Too many requests",
            detail_type="type.googleapis.com/UserDisplayableError",
            detail_data=["Too many requests"],
        )
        with pytest.raises(ServiceError) as exc_info:
            create_artifact(mock_client, "nb-1", "infographic")

        err = exc_info.value
        assert "Rate limited" in err.user_message
        assert "Wait" in err.user_message
        assert err.hint is not None
        assert "1-2 minutes" in err.hint

    def test_rpc_error_wraps_with_detail(self, mock_client):
        """Generic RPCError in create_artifact includes short detail name."""
        mock_client.create_infographic.side_effect = RPCError(
            "API error (code 7): PERMISSION_DENIED",
            error_code=7,
            detail_type="type.googleapis.com/SomeErrorDetail",
        )
        with pytest.raises(ServiceError) as exc_info:
            create_artifact(mock_client, "nb-1", "infographic")

        err = exc_info.value
        assert "SomeErrorDetail" in err.user_message
        assert "code 7" in err.user_message

    def test_other_artifact_invalid_argument_keeps_generic_message(self, mock_client):
        """INVALID_ARGUMENT on other artifact types is not mistaken for the data table case."""
        mock_client.create_infographic.side_effect = RPCError(
            "API error (code 3): INVALID_ARGUMENT",
            error_code=3,
        )
        with pytest.raises(ServiceError) as exc_info:
            create_artifact(mock_client, "nb-1", "infographic")

        err = exc_info.value
        assert "no longer offers" not in err.user_message
        assert err.hint is None

    def test_drift_error_propagates_verbatim(self, mock_client):
        """RPCDriftError must be wrapped in ServiceError but preserve its message."""
        mock_client.create_infographic.side_effect = RPCDriftError("izAoDd", ["wXbhsf", "ozz5Z"])
        with pytest.raises(ServiceError) as exc_info:
            create_artifact(mock_client, "nb-1", "infographic")
        assert "izAoDd" in exc_info.value.user_message
        assert "NOTEBOOKLM_RPC_OVERRIDES" in exc_info.value.user_message


class TestNormalizeVideoStyle:
    """Test video style normalization rules."""

    def test_auto_select_with_style_prompt_becomes_custom(self):
        style, prompt = _normalize_video_style(
            video_format="explainer",
            visual_style="auto_select",
            video_style_prompt="storybook",
        )
        assert style == "custom"
        assert prompt == "storybook"

    def test_custom_without_prompt_raises(self):
        with pytest.raises(ValidationError, match="requires --style-prompt"):
            _normalize_video_style(
                video_format="explainer",
                visual_style="custom",
                video_style_prompt="",
            )

    def test_create_infographic(self, mock_client):
        result = create_artifact(mock_client, "nb-1", "infographic")
        assert result["artifact_type"] == "infographic"
        assert result["artifact_id"] == "art-3"

    def test_create_slide_deck(self, mock_client):
        result = create_artifact(mock_client, "nb-1", "slide_deck")
        assert result["artifact_type"] == "slide_deck"
        assert result["artifact_id"] == "art-4"

    def test_create_report(self, mock_client):
        result = create_artifact(mock_client, "nb-1", "report")
        assert result["artifact_type"] == "report"
        assert result["artifact_id"] == "art-5"

    def test_create_flashcards(self, mock_client):
        result = create_artifact(mock_client, "nb-1", "flashcards")
        assert result["artifact_type"] == "flashcards"
        assert result["artifact_id"] == "art-6"

    def test_create_quiz(self, mock_client):
        result = create_artifact(mock_client, "nb-1", "quiz")
        assert result["artifact_type"] == "quiz"
        assert result["artifact_id"] == "art-7"

    def test_create_data_table(self, mock_client):
        result = create_artifact(
            mock_client,
            "nb-1",
            "data_table",
            description="Compare features",
        )
        assert result["artifact_type"] == "data_table"
        assert result["artifact_id"] == "art-8"

    def test_create_data_table_missing_description(self, mock_client):
        with pytest.raises(ValidationError, match="description is required"):
            create_artifact(mock_client, "nb-1", "data_table")

    def test_create_mind_map(self, mock_client):
        result = create_artifact(mock_client, "nb-1", "mind_map")
        assert result["artifact_type"] == "mind_map"
        assert result["artifact_id"] == "mm-1"
        assert result["root_name"] == "Root"
        assert result["children_count"] == 2

    def test_invalid_type(self, mock_client):
        with pytest.raises(ValidationError, match="Unknown artifact type"):
            create_artifact(mock_client, "nb-1", "podcast")

    def test_uses_provided_source_ids(self, mock_client):
        create_artifact(mock_client, "nb-1", "report", source_ids=["s1"])
        mock_client.get_notebook_sources_with_types.assert_not_called()
        mock_client.create_report.assert_called_once()

    def test_fetches_source_ids_when_not_provided(self, mock_client):
        create_artifact(mock_client, "nb-1", "report")
        mock_client.get_notebook_sources_with_types.assert_called_once_with("nb-1")

    def test_no_sources_in_notebook_raises(self, mock_client):
        mock_client.get_notebook_sources_with_types.return_value = []
        with pytest.raises(ValidationError, match="No sources found"):
            create_artifact(mock_client, "nb-1", "report")

    def test_no_artifact_id_raises(self, mock_client):
        mock_client.create_report.return_value = {}
        with pytest.raises(ServiceError, match="rejected"):
            create_artifact(mock_client, "nb-1", "report")

    def test_api_error_wraps(self, mock_client):
        mock_client.create_report.side_effect = RuntimeError("boom")
        with pytest.raises(ServiceError, match="Failed to create"):
            create_artifact(mock_client, "nb-1", "report")

    def test_mind_map_gen_failure(self, mock_client):
        mock_client.generate_mind_map.return_value = {}
        with pytest.raises(ServiceError, match="Failed to generate"):
            create_artifact(mock_client, "nb-1", "mind_map")

    def test_mind_map_save_failure(self, mock_client):
        mock_client.save_mind_map.return_value = None
        with pytest.raises(ServiceError, match="Failed to save mind map"):
            create_artifact(mock_client, "nb-1", "mind_map")


class TestGetStudioStatus:
    """Test get_studio_status function."""

    def test_returns_combined_artifacts(self, mock_client):
        result = get_studio_status(mock_client, "nb-1")
        assert result["total"] == 3  # 2 studio + 1 mind map
        assert result["completed"] == 2  # 1 studio + 1 mind map
        assert result["in_progress"] == 1

    def test_counts_queued_artifacts_separately(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {"artifact_id": "a1", "type": "video", "status": "queued"},
            {"artifact_id": "a2", "type": "audio", "status": "queued"},
        ]
        mock_client.list_mind_maps.return_value = []

        result = get_studio_status(mock_client, "nb-1")

        assert result["queued"] == 2
        assert result["in_progress"] == 0

    def test_preserves_xlsx_download_filename(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {
                "artifact_id": "xlsx-1",
                "type": "data_table_xlsx",
                "title": "Excel Table",
                "status": "completed",
                "download_filename": "sawn-lumber-design.xlsx",
            }
        ]
        mock_client.list_mind_maps.return_value = []

        result = get_studio_status(mock_client, "nb-1")

        assert result["artifacts"][0]["download_filename"] == "sawn-lumber-design.xlsx"

    def test_preserves_generic_file_metadata(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {
                "artifact_id": "file-1",
                "type": "file",
                "title": "analysis.md",
                "status": "completed",
                "download_filename": "analysis.md",
                "mime_type": "text/markdown",
            }
        ]
        mock_client.list_mind_maps.return_value = []

        result = get_studio_status(mock_client, "nb-1")

        assert result["artifacts"][0]["type"] == "file"
        assert result["artifacts"][0]["download_filename"] == "analysis.md"
        assert result["artifacts"][0]["mime_type"] == "text/markdown"

    def test_mind_map_fetch_failure_ignored(self, mock_client):
        mock_client.list_mind_maps.side_effect = RuntimeError("fail")
        result = get_studio_status(mock_client, "nb-1")
        assert result["total"] == 2  # only studio artifacts

    def test_deduplicates_mind_map_returned_by_both_status_apis(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {
                "artifact_id": "mm-1",
                "type": "mind_map",
                "title": "Map 1",
                "status": "completed",
            }
        ]
        mock_client.list_mind_maps.return_value = [
            {"mind_map_id": "mm-1", "title": "Map 1"},
        ]

        result = get_studio_status(mock_client, "nb-1")

        assert result["total"] == 1
        assert result["artifacts"][0]["type"] == "mind_map"

    def test_api_error(self, mock_client):
        mock_client.poll_studio_status.side_effect = RuntimeError("fail")
        with pytest.raises(ServiceError, match="Failed to poll"):
            get_studio_status(mock_client, "nb-1")

    def test_lean_status_omits_large_detail_fields(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {
                "artifact_id": "a1",
                "type": "video",
                "title": "Short",
                "status": "completed",
                "created_at": "2026-07-16T00:00:00Z",
                "custom_instructions": "x" * 10_000,
                "report_content": "y" * 10_000,
                "source_ids": ["src-1"],
                "video_url": "https://example.com/video.mp4",
            }
        ]
        mock_client.list_mind_maps.return_value = []

        result = get_studio_status(mock_client, "nb-1", include_details=False)

        assert result["artifacts"] == [
            {
                "artifact_id": "a1",
                "type": "video",
                "title": "Short",
                "status": "completed",
                "created_at": "2026-07-16T00:00:00Z",
                "error_reason": None,
            }
        ]

    def test_status_supports_artifact_lookup(self, mock_client):
        result = get_studio_status(mock_client, "nb-1", artifact_id="a2")

        assert [artifact["artifact_id"] for artifact in result["artifacts"]] == ["a2"]
        assert result["returned"] == 1
        assert result["has_more"] is False

    def test_status_supports_bounded_pages(self, mock_client):
        result = get_studio_status(mock_client, "nb-1", limit=1, offset=1)

        assert [artifact["artifact_id"] for artifact in result["artifacts"]] == ["a2"]
        assert result["total"] == 3
        assert result["returned"] == 1
        assert result["offset"] == 1
        assert result["limit"] == 1
        assert result["has_more"] is True

    @pytest.mark.parametrize(
        ("limit", "offset", "message"),
        [
            (0, 0, "limit must be between 1 and 100"),
            (101, 0, "limit must be between 1 and 100"),
            (1, -1, "offset must be 0 or greater"),
        ],
    )
    def test_status_rejects_invalid_pagination(self, mock_client, limit, offset, message):
        with pytest.raises(ValidationError, match=message):
            get_studio_status(mock_client, "nb-1", limit=limit, offset=offset)


class TestReviseArtifact:
    """Test revise_artifact function."""

    def test_rpc_error_uses_short_detail_name_and_hint(self, mock_client):
        mock_client.revise_slide_deck.side_effect = RPCError(
            "API error (code 7): PERMISSION_DENIED",
            error_code=7,
            detail_type="type.googleapis.com/notebooklm.ReviseSlideDeckErrorDetail",
            detail_data=[1],
        )

        with pytest.raises(ServiceError) as exc_info:
            revise_artifact(
                mock_client,
                "art-123",
                [{"slide": 1, "instruction": "Tighten the title"}],
            )

        err = exc_info.value
        assert "Google API error code 7" in err.user_message
        assert "code 7" in err.user_message
        assert "ReviseSlideDeckErrorDetail" in err.user_message
        assert "type.googleapis.com" not in err.user_message
        assert err.hint is not None
        assert "editable notebook you own" in err.hint
        assert "view-only/shared decks" in err.hint

    def test_drift_error_propagates_verbatim(self, mock_client):
        """RPCDriftError must be wrapped in ServiceError but preserve its message."""
        mock_client.revise_slide_deck.side_effect = RPCDriftError("KmcKPe", ["rc3d8d"])
        with pytest.raises(ServiceError) as exc_info:
            revise_artifact(
                mock_client,
                "art-123",
                [{"slide": 1, "instruction": "Tighten the title"}],
            )
        assert "KmcKPe" in exc_info.value.user_message
        assert "NOTEBOOKLM_RPC_OVERRIDES" in exc_info.value.user_message

    def test_rpc_error_without_detail_type_preserves_original_message(self, mock_client):
        mock_client.revise_slide_deck.side_effect = RPCError(
            "API error (code 7): PERMISSION_DENIED",
            error_code=7,
        )

        with pytest.raises(ServiceError) as exc_info:
            revise_artifact(
                mock_client,
                "art-123",
                [{"slide": 1, "instruction": "Tighten the title"}],
            )

        err = exc_info.value
        assert "PERMISSION_DENIED" in err.user_message
        assert err.hint is not None
        assert "editable notebook you own" in err.hint

    def test_rpc_error_code_8_gives_throttle_hint(self, mock_client):
        """Code 8 on revise gives throttle-specific hint."""
        mock_client.revise_slide_deck.side_effect = ResourceExhaustedError(
            "API error (code 8): Rate limited",
            detail_type="type.googleapis.com/UserDisplayableError",
        )

        with pytest.raises(ServiceError) as exc_info:
            revise_artifact(
                mock_client,
                "art-123",
                [{"slide": 1, "instruction": "Tighten the title"}],
            )

        err = exc_info.value
        assert err.hint is not None
        assert "1-2 minutes" in err.hint


class TestRenameArtifact:
    """Test rename_artifact function."""

    def test_success(self, mock_client):
        result = rename_artifact(mock_client, "art-1", "New Title")
        assert result["artifact_id"] == "art-1"
        assert result["new_title"] == "New Title"

    def test_missing_artifact_id(self, mock_client):
        with pytest.raises(ValidationError, match="artifact_id is required"):
            rename_artifact(mock_client, "", "Title")

    def test_missing_new_title(self, mock_client):
        with pytest.raises(ValidationError, match="new_title is required"):
            rename_artifact(mock_client, "art-1", "")

    def test_falsy_result(self, mock_client):
        mock_client.rename_studio_artifact.return_value = False
        with pytest.raises(ServiceError, match="Rename returned falsy"):
            rename_artifact(mock_client, "art-1", "Title")

    def test_api_error(self, mock_client):
        mock_client.rename_studio_artifact.side_effect = RuntimeError("fail")
        with pytest.raises(ServiceError, match="Failed to rename"):
            rename_artifact(mock_client, "art-1", "Title")


class TestDeleteArtifact:
    """Test delete_artifact function."""

    def test_success(self, mock_client):
        delete_artifact(mock_client, "art-1", "nb-1")
        mock_client.delete_studio_artifact.assert_called_once_with("art-1", notebook_id="nb-1")

    def test_falsy_result(self, mock_client):
        mock_client.delete_studio_artifact.return_value = False
        with pytest.raises(ServiceError, match="Delete returned falsy"):
            delete_artifact(mock_client, "art-1", "nb-1")

    def test_api_error(self, mock_client):
        mock_client.delete_studio_artifact.side_effect = RuntimeError("fail")
        with pytest.raises(ServiceError, match="Failed to delete"):
            delete_artifact(mock_client, "art-1", "nb-1")


class TestStudioStatusSourceIds:
    """get_studio_status surfaces per-artifact source_ids from the client."""

    def test_source_ids_propagate_to_artifact_info(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {
                "artifact_id": "a1",
                "type": "audio",
                "status": "completed",
                "source_ids": ["uuid-aaa", "uuid-bbb"],
            },
        ]
        result = get_studio_status(mock_client, "nb-1")
        assert result["artifacts"][0]["source_ids"] == ["uuid-aaa", "uuid-bbb"]

    def test_source_ids_default_empty_when_absent(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {"artifact_id": "a1", "type": "report", "status": "completed"},
        ]
        result = get_studio_status(mock_client, "nb-1")
        assert result["artifacts"][0]["source_ids"] == []


class TestDataTableChatFallback:
    """Data table creation falls back to the notebook chat when Studio rejects type 9."""

    @pytest.fixture(autouse=True)
    def fast_polling(self, monkeypatch):
        monkeypatch.setattr(studio_module, "_DATA_TABLE_CHAT_POLL_INTERVAL", 0)
        monkeypatch.setattr(studio_module, "_DATA_TABLE_CHAT_POLL_ATTEMPTS", 3)
        monkeypatch.setattr(studio_module, "uuid4", lambda: UUID(hex="123456789abc" + "0" * 20))

    @pytest.fixture
    def rejected_client(self, mock_client):
        mock_client.create_data_table.side_effect = RPCError(
            "API error (code 3): INVALID_ARGUMENT",
            error_code=3,
        )
        mock_client.query.return_value = {"answer": "I created Topics.xlsx in Studio."}
        return mock_client

    @staticmethod
    def _artifact(artifact_id, artifact_type="data_table_xlsx", status="completed"):
        return {
            "artifact_id": artifact_id,
            "type": artifact_type,
            "status": status,
            "title": f"{artifact_id}.xlsx",
            "download_filename": f"{artifact_id}.xlsx",
        }

    def test_returns_new_excel_artifact(self, rejected_client):
        old = self._artifact("old-xlsx")
        new = self._artifact("new-xlsx")
        new["download_filename"] = "nlm-data-table-123456789abc.xlsx"
        rejected_client.poll_studio_status.return_value = [old, new]

        result = create_artifact(
            rejected_client,
            "nb-1",
            "data_table",
            description="One row per topic",
            language="de",
        )

        assert result["artifact_type"] == "data_table"
        assert result["artifact_id"] == "new-xlsx"
        assert result["status"] == "completed"
        assert "Excel file (nlm-data-table-123456789abc.xlsx)" in result["message"]

        args, kwargs = rejected_client.query.call_args
        assert args[0] == "nb-1"
        assert "Excel file" in args[1]
        assert '"nlm-data-table-123456789abc.xlsx"' in args[1]
        assert "One row per topic" in args[1]
        assert "'de'" in args[1]
        assert kwargs["source_ids"] == ["src-1", "src-2"]
        assert kwargs["new_conversation"] is True
        assert kwargs["timeout"] == studio_module._DATA_TABLE_CHAT_TIMEOUT

    def test_ignores_other_requests_workbook(self, rejected_client):
        unrelated = self._artifact("another-request")
        requested = self._artifact("requested")
        requested["download_filename"] = "nlm-data-table-123456789abc.xlsx"
        rejected_client.poll_studio_status.return_value = [unrelated, requested]

        result = create_artifact(rejected_client, "nb-1", "data_table", description="desc")

        assert result["artifact_id"] == "requested"

    def test_detailed_invalid_argument_does_not_use_chat(self, rejected_client):
        rejected_client.create_data_table.side_effect = RPCError(
            "API error (code 3): Notebook has too many sources",
            error_code=3,
            detail_type="type.googleapis.com/UserDisplayableError",
        )

        with pytest.raises(ServiceError) as exc_info:
            create_artifact(rejected_client, "nb-1", "data_table", description="desc")

        assert "Notebook has too many sources" in exc_info.value.user_message
        rejected_client.query.assert_not_called()

    def test_whitespace_only_description_does_not_create_artifact(self, rejected_client):
        with pytest.raises(ValidationError, match="description is required"):
            create_artifact(rejected_client, "nb-1", "data_table", description="  ")

        rejected_client.create_data_table.assert_not_called()
        rejected_client.query.assert_not_called()

    def test_ignores_existing_and_non_excel_artifacts_until_table_appears(self, rejected_client):
        old = self._artifact("old-xlsx")
        report = self._artifact("new-report", artifact_type="report")
        new = self._artifact("new-xlsx", status="in_progress")
        report["title"] = new["title"] = "nlm-data-table-123456789abc.xlsx"
        rejected_client.poll_studio_status.side_effect = [
            [old],
            [old, report],
            [old, report, new],
        ]

        result = create_artifact(rejected_client, "nb-1", "data_table", description="desc")

        assert result["artifact_id"] == "new-xlsx"
        assert result["status"] == "in_progress"
        assert rejected_client.poll_studio_status.call_count == 3

    def test_no_new_excel_file_raises_with_chat_answer(self, rejected_client):
        rejected_client.poll_studio_status.return_value = [self._artifact("another-request")]

        with pytest.raises(ServiceError) as exc_info:
            create_artifact(rejected_client, "nb-1", "data_table", description="desc")

        err = exc_info.value
        assert "expected Excel file" in err.user_message
        assert "I created Topics.xlsx in Studio." in err.user_message
        assert "nlm studio status" in err.hint
        assert rejected_client.poll_studio_status.call_count == 3

    def test_chat_request_failure_raises_with_manual_route_hint(self, rejected_client):
        rejected_client.poll_studio_status.return_value = []
        rejected_client.query.side_effect = TimeoutError("query deadline expired")

        with pytest.raises(ServiceError) as exc_info:
            create_artifact(rejected_client, "nb-1", "data_table", description="desc")

        err = exc_info.value
        assert "Studio rejected the request" in err.user_message
        assert "chat request for an Excel file failed" in err.user_message
        assert "Excel file in the notebook chat yourself" in err.hint

    def test_rate_limit_during_chat_keeps_retry_hint(self, rejected_client):
        rejected_client.poll_studio_status.return_value = []
        rejected_client.query.side_effect = ResourceExhaustedError(
            "API error (code 8): Too many requests"
        )

        with pytest.raises(ServiceError) as exc_info:
            create_artifact(rejected_client, "nb-1", "data_table", description="desc")

        assert "Rate limited" in exc_info.value.user_message

    def test_other_rpc_errors_do_not_use_chat(self, mock_client):
        mock_client.create_data_table.side_effect = RPCError(
            "API error (code 7): PERMISSION_DENIED",
            error_code=7,
        )

        with pytest.raises(ServiceError) as exc_info:
            create_artifact(mock_client, "nb-1", "data_table", description="desc")

        assert "code 7" in exc_info.value.user_message
        mock_client.query.assert_not_called()

    def test_studio_success_does_not_use_chat(self, mock_client):
        result = create_artifact(mock_client, "nb-1", "data_table", description="desc")

        assert result["artifact_id"] == "art-8"
        assert result["message"] == "Data Table generation started."
        mock_client.query.assert_not_called()


class TestComicCreate:
    """Comic creation: validation before dispatch, and exact client kwargs."""

    def test_dispatch_passes_exact_kwargs(self, mock_client):
        mock_client.create_comic.return_value = {"artifact_id": "c-1", "status": "queued"}

        result = create_artifact(
            mock_client,
            "nb-1",
            "comic",
            source_ids=["src-1"],
            comic_style="kawaii",
            comic_length="long",
            orientation="portrait",
            language="fr",
            focus_prompt="Make it funny",
        )

        mock_client.create_comic.assert_called_once_with(
            "nb-1",
            source_ids=["src-1"],
            comic_style_code=2,
            comic_length_code=3,
            portrait=True,
            language="fr",
            focus_prompt="Make it funny",
        )
        assert result["artifact_type"] == "comic"
        assert result["artifact_id"] == "c-1"
        assert result["status"] == "queued"

    def test_defaults_are_default_style_medium_landscape(self, mock_client):
        mock_client.create_comic.return_value = {"artifact_id": "c-1", "status": "queued"}

        create_artifact(mock_client, "nb-1", "comic", source_ids=["src-1"])

        mock_client.create_comic.assert_called_once_with(
            "nb-1",
            source_ids=["src-1"],
            comic_style_code=constants.COMIC_STYLE_DEFAULT,
            comic_length_code=constants.COMIC_LENGTH_MEDIUM,
            portrait=False,
            language="en",
            focus_prompt="",
        )

    def test_prompt_of_exactly_5000_chars_is_accepted(self, mock_client):
        mock_client.create_comic.return_value = {"artifact_id": "c-1", "status": "queued"}

        create_artifact(mock_client, "nb-1", "comic", source_ids=["src-1"], focus_prompt="x" * 5000)

        assert len(mock_client.create_comic.call_args.kwargs["focus_prompt"]) == 5000

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"focus_prompt": "x" * 5001}, "at most 5000 characters"),
            ({"orientation": "square"}, "orientation"),
            ({"comic_style": "neon"}, "comic style"),
            ({"comic_length": "short"}, "comic length"),
        ],
        ids=["prompt-too-long", "square", "bad-style", "bad-length"],
    )
    def test_invalid_options_raise_before_any_api_call(self, mock_client, kwargs, message):
        with pytest.raises(ValidationError, match=message):
            create_artifact(mock_client, "nb-1", "comic", source_ids=["src-1"], **kwargs)

        mock_client.get_notebook_sources_with_types.assert_not_called()
        mock_client.create_comic.assert_not_called()

    def test_comic_style_does_not_change_video_visual_style(self, mock_client):
        mock_client.create_video_overview.return_value = {"artifact_id": "v-1", "status": "queued"}

        create_artifact(mock_client, "nb-1", "video", source_ids=["src-1"], comic_style="fantasy")

        kwargs = mock_client.create_video_overview.call_args.kwargs
        assert kwargs["visual_style_code"] == constants.VIDEO_STYLES.get_code("auto_select")

    def test_rpc_error_on_comic_gives_rollout_hint(self, mock_client):
        mock_client.create_comic.side_effect = RPCError("boom", error_code=3)

        with pytest.raises(ServiceError) as exc_info:
            create_artifact(mock_client, "nb-1", "comic", source_ids=["src-1"])

        assert "rolled out per Google account" in exc_info.value.hint

    def test_missing_artifact_id_on_comic_gives_rollout_hint(self, mock_client):
        mock_client.create_comic.return_value = {"status": "unknown"}

        with pytest.raises(ServiceError) as exc_info:
            create_artifact(mock_client, "nb-1", "comic", source_ids=["src-1"])

        assert "rolled out per Google account" in exc_info.value.hint


class TestComicStatusFields:
    def test_comic_url_page_count_and_queued_count(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {
                "artifact_id": "c-1",
                "type": "comic",
                "status": "completed",
                "title": "Comic",
                "comic_url": "https://example.com/comic.pdf",
                "comic_page_count": 5,
            },
            {"artifact_id": "c-2", "type": "comic", "status": "queued", "title": "Next"},
        ]

        result = get_studio_status(mock_client, "nb-1")

        by_id = {a["artifact_id"]: a for a in result["artifacts"] if "artifact_id" in a}
        assert by_id["c-1"]["comic_url"] == "https://example.com/comic.pdf"
        assert by_id["c-1"]["comic_page_count"] == 5
        assert by_id["c-2"]["comic_url"] is None
        assert by_id["c-2"]["comic_page_count"] is None
        assert result["queued"] == 1


def _comic(status="completed", pages=5):
    return [
        {"artifact_id": "c-1", "type": "comic", "status": status, "comic_page_count": pages},
    ]


class TestComicRevise:
    @pytest.fixture
    def comic_client(self, mock_client):
        mock_client.poll_studio_status.return_value = _comic()
        mock_client.revise_comic.return_value = {"artifact_id": "c-2", "status": "in_progress"}
        return mock_client

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [
            (
                {"page_instructions": [{"slide": 2, "instruction": "night"}]},
                ([(1, "night")], [], None),
            ),
            ({"delete_pages": [2]}, ([], [], [0, 2, 3, 4])),
            (
                {"add_pages": [{"after": 2, "instruction": "new"}]},
                ([], ["new"], [0, 1, -1, 2, 3, 4]),
            ),
            ({"page_order": [3, 1, 2, 4, 5]}, ([], [], [2, 0, 1, 3, 4])),
            (
                {
                    "page_instructions": [{"slide": 3, "instruction": "green"}],
                    "add_pages": [
                        {"after": 5, "instruction": "end"},
                        {"after": 0, "instruction": "cover"},
                    ],
                    "delete_pages": [4],
                    "page_order": [5, 1, 2, 3],
                },
                ([(2, "green")], ["cover", "end"], [-1, 4, -1, 0, 1, 2]),
            ),
        ],
    )
    def test_builds_wire_changes(self, comic_client, changes, expected):
        result = revise_comic(comic_client, "nb-1", "c-1", **changes)

        comic_client.revise_comic.assert_called_once_with("c-1", *expected)
        assert result["artifact_type"] == "comic"
        assert result["artifact_id"] == "c-2"

    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({}, "Nothing to change"),
            ({"page_instructions": [{"slide": 6, "instruction": "x"}]}, "not a page"),
            ({"page_instructions": [{"slide": 1, "instruction": ""}]}, "must not be empty"),
            ({"delete_pages": [0]}, "not a page"),
            ({"delete_pages": [1, 2, 3, 4, 5]}, "at least one page"),
            ({"delete_pages": [2, 2]}, "more than once"),
            (
                {"delete_pages": [2], "page_instructions": [{"slide": 2, "instruction": "x"}]},
                "both edited and deleted",
            ),
            ({"add_pages": [{"after": 9, "instruction": "x"}]}, "'after' must be"),
            ({"add_pages": [{"after": 1, "instruction": ""}]}, "needs an instruction"),
            ({"page_order": [1, 2]}, "exactly once"),
            ({"page_order": [1, 2, 3, 4, 5]}, "Nothing to change"),
        ],
    )
    def test_rejects_invalid_changes(self, comic_client, changes, message):
        with pytest.raises(ValidationError, match=message):
            revise_comic(comic_client, "nb-1", "c-1", **changes)

        comic_client.revise_comic.assert_not_called()

    def test_rejects_unfinished_comic(self, comic_client):
        comic_client.poll_studio_status.return_value = _comic(status="in_progress")

        with pytest.raises(ValidationError, match="only a completed comic"):
            revise_comic(comic_client, "nb-1", "c-1", delete_pages=[1])

    def test_revise_artifact_routes_comics(self, comic_client):
        revise_artifact(comic_client, "c-1", [{"slide": 1, "instruction": "x"}], notebook_id="nb-1")

        comic_client.revise_comic.assert_called_once_with("c-1", [(0, "x")], [], None)
        comic_client.revise_slide_deck.assert_not_called()

    def test_revise_rejects_other_types(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {"artifact_id": "a-1", "type": "audio", "status": "completed"},
        ]

        with pytest.raises(ValidationError, match="slide decks and comics only"):
            revise_artifact(
                mock_client, "a-1", [{"slide": 1, "instruction": "x"}], notebook_id="nb-1"
            )

    def test_page_changes_rejected_for_slide_decks(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {"artifact_id": "d-1", "type": "slide_deck", "status": "completed"},
        ]

        with pytest.raises(ValidationError, match="comics only"):
            revise_artifact(mock_client, "d-1", notebook_id="nb-1", delete_pages=[1])

        mock_client.revise_slide_deck.assert_not_called()

    def test_revise_accepts_slide_deck_when_notebook_given(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {"artifact_id": "d-1", "type": "slide_deck", "status": "completed"},
        ]
        mock_client.revise_slide_deck.return_value = {"artifact_id": "d-2", "status": "in_progress"}

        result = revise_artifact(
            mock_client,
            "d-1",
            [{"slide": 1, "instruction": "Tighten"}],
            notebook_id="nb-1",
        )

        assert result["artifact_id"] == "d-2"

    def test_revise_without_notebook_skips_type_lookup(self, mock_client):
        mock_client.revise_slide_deck.return_value = {"artifact_id": "d-2", "status": "in_progress"}

        revise_artifact(mock_client, "c-1", [{"slide": 1, "instruction": "Tighten"}])

        mock_client.poll_studio_status.assert_not_called()


class TestDeleteFalseSuccess:
    def test_false_delete_raises_service_error(self, mock_client):
        mock_client.delete_studio_artifact.return_value = False

        with pytest.raises(ServiceError):
            delete_artifact(mock_client, "comic-1", "nb-1")


class TestCreateSiteService:
    """Service-layer tests for interactive site creation."""

    def test_create_site_dispatches_to_client(self, mock_client):
        mock_client.get_notebook_sources_with_types.return_value = [{"id": "src-1"}]
        mock_client.create_site.return_value = {
            "artifact_id": "site-1",
            "status": "queued",
            "type": "site",
            "language": "en",
        }

        result = create_artifact(
            mock_client,
            "nb-1",
            "site",
            focus_prompt="Build a playful kids science arcade",
            language="en",
        )

        mock_client.create_site.assert_called_once_with(
            "nb-1",
            source_ids=["src-1"],
            language="en",
            focus_prompt="Build a playful kids science arcade",
        )
        assert result["artifact_id"] == "site-1"
        assert result["artifact_type"] == "site"
        assert result["status"] == "queued"

    def test_create_site_allows_empty_focus_prompt(self, mock_client):
        mock_client.get_notebook_sources_with_types.return_value = [{"id": "src-1"}]
        mock_client.create_site.return_value = {
            "artifact_id": "site-auto",
            "status": "queued",
            "type": "site",
            "language": "en",
        }

        result = create_artifact(mock_client, "nb-1", "site", focus_prompt="   ")

        mock_client.create_site.assert_called_once_with(
            "nb-1",
            source_ids=["src-1"],
            language="en",
            focus_prompt="",
        )
        assert result["artifact_id"] == "site-auto"
        assert result["artifact_type"] == "site"
        assert result["status"] == "queued"

    def test_create_site_accepts_custom_prompt_fallback(self, mock_client):
        mock_client.create_site.return_value = {
            "artifact_id": "site-2",
            "status": "queued",
            "type": "site",
            "language": "fr",
        }

        result = create_artifact(
            mock_client,
            "nb-1",
            "site",
            source_ids=["src-1"],
            custom_prompt="Construire un guide interactif",
            language="fr",
        )

        mock_client.create_site.assert_called_once_with(
            "nb-1",
            source_ids=["src-1"],
            language="fr",
            focus_prompt="Construire un guide interactif",
        )
        assert result["artifact_id"] == "site-2"

    def test_create_site_rpc_error_attaches_rollout_hint(self, mock_client):
        from notebooklm_tools.core.errors import RPCError

        mock_client.create_site.side_effect = RPCError("rejected", error_code=7)

        with pytest.raises(ServiceError) as exc_info:
            create_artifact(
                mock_client,
                "nb-1",
                "site",
                source_ids=["src-1"],
                focus_prompt="Build a dashboard",
            )

        assert exc_info.value.hint and "18+" in exc_info.value.hint

    def test_create_site_whitespace_focus_falls_back_to_custom_prompt(self, mock_client):
        mock_client.create_site.return_value = {
            "artifact_id": "site-3",
            "status": "queued",
            "type": "site",
            "language": "en",
        }

        result = create_artifact(
            mock_client,
            "nb-1",
            "site",
            source_ids=["src-1"],
            focus_prompt="   ",
            custom_prompt="Interactive study board",
        )

        assert mock_client.create_site.call_args.kwargs["focus_prompt"] == "Interactive study board"
        assert result["artifact_id"] == "site-3"

    def test_create_site_missing_artifact_id_attaches_rollout_hint(self, mock_client):
        mock_client.create_site.return_value = None

        with pytest.raises(ServiceError) as exc_info:
            create_artifact(
                mock_client,
                "nb-1",
                "site",
                source_ids=["src-1"],
                focus_prompt="Interactive guide",
            )

        assert exc_info.value.hint and "18+" in exc_info.value.hint

    def test_revise_artifact_rejects_site(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {"artifact_id": "site-1", "type": "site", "status": "completed"}
        ]

        with pytest.raises(ValidationError, match="slide decks and comics"):
            revise_artifact(
                mock_client,
                "site-1",
                [{"slide": 1, "instruction": "Change theme"}],
                notebook_id="nb-1",
            )

    def test_get_studio_status_surfaces_site_details_and_strips_when_lean(self, mock_client):
        mock_client.poll_studio_status.return_value = [
            {
                "artifact_id": "site-1",
                "type": "site",
                "title": "Arcade Lab",
                "status": "completed",
                "custom_instructions": "Build an interactive arcade",
                "source_ids": ["src-1", "src-2"],
                "site_language": "es-419",
                "download_filename": "Arcade_Lab.html",
                "mime_type": "text/html",
            }
        ]
        mock_client.list_mind_maps.return_value = []

        detailed = get_studio_status(mock_client, "nb-1", include_details=True)
        site = detailed["artifacts"][0]
        assert site["site_language"] == "es-419"
        assert site["custom_instructions"] == "Build an interactive arcade"
        assert site["source_ids"] == ["src-1", "src-2"]
        assert site["download_filename"] == "Arcade_Lab.html"
        assert site["mime_type"] == "text/html"
        assert site["artifact_url"].endswith("/notebook/nb-1/artifact/site-1")

        lean = get_studio_status(mock_client, "nb-1", include_details=False)
        lean_site = lean["artifacts"][0]
        for field in (
            "site_language",
            "custom_instructions",
            "source_ids",
            "download_filename",
            "mime_type",
            "artifact_url",
        ):
            assert field not in lean_site


def test_get_studio_status_exposes_pages_only_when_include_details_is_true(mock_client):
    mock_client.poll_studio_status.return_value = [
        {
            "artifact_id": "comic-1",
            "type": "comic",
            "title": "Demo Comic",
            "status": "completed",
            "comic_page_count": 1,
            "pages": [
                {
                    "page": 1,
                    "width": 1512,
                    "height": 2688,
                    "caption": "Summary",
                    "text": "PANEL 1\nFull script",
                }
            ],
        }
    ]
    mock_client.list_mind_maps.return_value = []

    detailed = get_studio_status(mock_client, "nb-1", include_details=True)
    assert detailed["artifacts"][0]["pages"] == [
        {
            "page": 1,
            "width": 1512,
            "height": 2688,
            "caption": "Summary",
            "text": "PANEL 1\nFull script",
        }
    ]

    lean = get_studio_status(mock_client, "nb-1", include_details=False)
    assert "pages" not in lean["artifacts"][0]


def test_get_studio_status_includes_elapsed_seconds_for_active_artifacts(mock_client):
    from datetime import UTC, datetime, timedelta

    five_min_ago = (datetime.now(UTC) - timedelta(seconds=305)).strftime("%Y-%m-%dT%H:%M:%SZ")
    mock_client.poll_studio_status.return_value = [
        {
            "artifact_id": "comic-queued",
            "type": "comic",
            "title": "Queued Comic",
            "status": "queued",
            "created_at": five_min_ago,
        },
        {
            "artifact_id": "comic-done",
            "type": "comic",
            "title": "Done Comic",
            "status": "completed",
            "created_at": five_min_ago,
        },
    ]
    mock_client.list_mind_maps.return_value = []

    lean = get_studio_status(mock_client, "nb-1", include_details=False)
    by_id = {a["artifact_id"]: a for a in lean["artifacts"]}
    assert 300 <= by_id["comic-queued"]["elapsed_seconds"] <= 330
    assert "elapsed_seconds" not in by_id["comic-done"]
