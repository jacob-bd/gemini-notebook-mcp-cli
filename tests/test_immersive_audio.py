"""Comprehensive unit tests for Immersive Audio Overview support across core, service, MCP, and CLI."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from notebooklm_tools.cli.main import app as cli_app
from notebooklm_tools.core import constants
from notebooklm_tools.core.errors import RPCError
from notebooklm_tools.core.studio import StudioMixin
from notebooklm_tools.mcp.tools import studio as mcp_studio
from notebooklm_tools.services import ServiceError, ValidationError
from notebooklm_tools.services import studio as studio_service

runner = CliRunner()


# =============================================================================
# Core Layer Tests
# =============================================================================


class TestCoreImmersiveAudio:
    def _make_mixin(self) -> StudioMixin:
        return StudioMixin(cookies={"test": "cookie"}, csrf_token="test")

    def test_classic_audio_payload_unchanged(self):
        mixin = self._make_mixin()
        mixin._call_rpc = MagicMock(return_value=[["art-classic", "Title", 1, [], 1]])

        result = mixin.create_audio_overview(
            "nb-1",
            source_ids=["src-1", "src-2"],
            format_code=constants.AUDIO_FORMAT_DEEP_DIVE,
            length_code=constants.AUDIO_LENGTH_LONG,
            language="es-419",
            focus_prompt="Focus on key milestones",
        )

        rpc_id, params, path = mixin._call_rpc.call_args.args
        assert rpc_id == mixin.RPC_CREATE_STUDIO
        assert path == "/notebook/nb-1"
        assert params == [
            [2],
            "nb-1",
            [
                None,
                None,
                1,
                [[["src-1"]], [["src-2"]]],
                None,
                None,
                [
                    None,
                    [
                        "Focus on key milestones",
                        3,
                        None,
                        [["src-1"], ["src-2"]],
                        "es-419",
                        None,
                        1,
                    ],
                ],
            ],
        ]
        assert result is not None
        assert result["format"] == "deep_dive"
        assert result["length"] == "long"

    def test_immersive_custom_payload_layout(self):
        mixin = self._make_mixin()
        mixin._call_rpc = MagicMock(return_value=[["art-imm", "Title", 1, [], 2]])

        result = mixin.create_audio_overview(
            "nb-1",
            source_ids=["src-1"],
            format_code=constants.AUDIO_FORMAT_IMMERSIVE,
            length_code=None,
            language="en",
            focus_prompt="Make this a crisp news briefing.",
            target_duration_minutes=20,
        )

        rpc_id, params, _ = mixin._call_rpc.call_args.args
        assert rpc_id == mixin.RPC_CREATE_STUDIO
        audio_options = params[2][6]
        assert audio_options == [
            None,
            [
                "Make this a crisp news briefing.",
                None,
                None,
                [["src-1"]],
                "en",
                None,
                6,
                None,
                20,
            ],
        ]
        assert result is not None
        assert result["format"] == "immersive"
        assert result["length"] is None
        assert result["target_duration_minutes"] == 20
        assert result["status"] == "queued"

    def test_immersive_empty_prompt_sends_none(self):
        mixin = self._make_mixin()
        mixin._call_rpc = MagicMock(return_value=[["art-imm-empty", "Title", 1, [], 2]])

        mixin.create_audio_overview(
            "nb-1",
            source_ids=["src-1"],
            format_code=constants.AUDIO_FORMAT_IMMERSIVE,
            language="en",
            focus_prompt="",
            target_duration_minutes=5,
        )

        inner = mixin._call_rpc.call_args.args[1][2][6][1]
        assert inner[0] is None
        assert inner[1] is None
        assert inner[6] == 6
        assert inner[8] == 5

    def test_immersive_full_show_payload_with_production_spec(self):
        mixin = self._make_mixin()
        mixin._call_rpc = MagicMock(return_value=[["art-show", "Title", 1, [], 2]])

        result = mixin.create_audio_overview(
            "nb-1",
            source_ids=["src-1"],
            format_code=constants.AUDIO_FORMAT_IMMERSIVE,
            language="en",
            focus_prompt="Two engineers triage auth failures.",
            target_duration_minutes=10,
            archetype_id="qa_triage_desk",
            show_description="Live triage desk episode.",
            speaker_descriptions=[
                {"name": "Host 1", "description": "Fast-paced male engineer"},
                ["Host 2", "Deliberate female senior reviewer"],
            ],
            sound_direction="Active server room acoustics.",
        )

        inner = mixin._call_rpc.call_args.args[1][2][6][1]
        assert inner == [
            "Two engineers triage auth failures.",
            None,
            None,
            [["src-1"]],
            "en",
            None,
            6,
            "qa_triage_desk",
            10,
            "Live triage desk episode.",
            [
                ["Host 1", "Fast-paced male engineer"],
                ["Host 2", "Deliberate female senior reviewer"],
            ],
            "Active server room acoustics.",
        ]
        assert result is not None
        assert result["archetype_id"] == "qa_triage_desk"

    def test_immersive_trims_trailing_nones_beyond_duration(self):
        mixin = self._make_mixin()
        mixin._call_rpc = MagicMock(return_value=[["art-trim", "Title", 1, [], 2]])

        mixin.create_audio_overview(
            "nb-1",
            source_ids=["src-1"],
            format_code=constants.AUDIO_FORMAT_IMMERSIVE,
            language="en",
            focus_prompt="Premise",
            target_duration_minutes=5,
            show_description="Desc only",
        )

        inner = mixin._call_rpc.call_args.args[1][2][6][1]
        assert len(inner) == 10
        assert inner[9] == "Desc only"

    def test_get_studio_formats_parses_immersive_and_durations(self):
        mixin = self._make_mixin()
        mixin._call_rpc = MagicMock(
            return_value=[
                [
                    [
                        [1, "Deep Dive", "Hosts chat"],
                        [2, "Brief", "Short recap"],
                        [6, "Immersive", "Music and soundscapes", [5, 10, 20, 30, 40]],
                    ]
                ]
            ]
        )

        catalog = mixin.get_studio_formats()
        assert catalog["immersive_available"] is True
        assert catalog["immersive_durations"] == [5, 10, 20, 30, 40]
        assert [f["name"] for f in catalog["audio_formats"]] == ["deep_dive", "brief", "immersive"]

    def test_get_studio_formats_non_rollout_account(self):
        mixin = self._make_mixin()
        mixin._call_rpc = MagicMock(
            return_value=[[[[1, "Deep Dive", "Hosts chat"], [2, "Brief", "Short"]]]]
        )

        catalog = mixin.get_studio_formats()
        assert catalog["immersive_available"] is False
        assert catalog["immersive_durations"] == []

    def test_suggest_immersive_shows_parses_normal_and_malformed(self):
        mixin = self._make_mixin()
        mixin._call_rpc = MagicMock(
            return_value=[
                [
                    [
                        "Tech Release Briefing",
                        "An anchor and lead dev review releases.",
                        None,
                        [
                            "news_brief",
                            [None, "Female anchor + male dev", "Clean analytical studio"],
                        ],
                    ],
                    ["Truncated Show", "Premise without metadata"],
                    ["bad"],  # too short, skipped
                    "not-a-list",  # skipped
                ]
            ]
        )

        shows = mixin.suggest_immersive_shows("nb-1", source_ids=["src-1"], language="en")
        assert len(shows) == 2
        assert shows[0] == {
            "title": "Tech Release Briefing",
            "premise": "An anchor and lead dev review releases.",
            "archetype_id": "news_brief",
            "speaker_summary": "Female anchor + male dev",
            "sound_summary": "Clean analytical studio",
            "preview_spec": [None, "Female anchor + male dev", "Clean analytical studio"],
        }
        assert shows[1]["title"] == "Truncated Show"
        assert shows[1]["archetype_id"] is None
        assert shows[1]["preview_spec"] is None

    def test_generate_immersive_preview_decodes_mp3_and_spec(self):
        mixin = self._make_mixin()
        sample_mp3 = b"ID3\x04fake-mp3-payload"
        mixin._call_rpc = MagicMock(
            return_value=[
                base64.b64encode(sample_mp3).decode("ascii"),
                "audio/mpeg",
                [24, 500_000_000],
                "Expanded show description.",
                [["Host 1", "Crisp anchor voice"], ["Host 2", "Warm engineer voice"]],
                "Clean dry studio with no music.",
            ]
        )

        res = mixin.generate_immersive_preview(
            "nb-1",
            "Premise text",
            source_ids=["src-1"],
            archetype_id="news_brief",
            language="en",
            preview_spec=[None, "anchor", "studio"],
        )
        assert res["audio_bytes"] == sample_mp3
        assert res["mime_type"] == "audio/mpeg"
        assert res["duration_seconds"] == 24.5
        assert res["show_description"] == "Expanded show description."
        assert res["speaker_descriptions"] == [
            {"name": "Host 1", "description": "Crisp anchor voice"},
            {"name": "Host 2", "description": "Warm engineer voice"},
        ]
        assert res["sound_direction"] == "Clean dry studio with no music."

    def test_generate_immersive_preview_rejects_empty_response(self):
        mixin = self._make_mixin()
        mixin._call_rpc = MagicMock(return_value=[""])

        with pytest.raises(ValueError, match="empty audio data"):
            mixin.generate_immersive_preview("nb-1", "Premise", source_ids=["src-1"])

    def test_parse_studio_artifact_extracts_immersive_metadata(self):
        mixin = self._make_mixin()
        artifact_data = [
            "art-imm-1",
            "My Immersive Show",
            mixin.STUDIO_TYPE_AUDIO,
            [[["src-1"]]],
            3,
            None,
            [
                None,
                [
                    "Make this a crisp news briefing.",
                    None,
                    None,
                    [["src-1"]],
                    "en",
                    True,
                    6,
                    "news_brief",
                    20,
                ],
                None,
                None,
                None,
                [["https://lh3.googleusercontent.com/audio.m4a", 1, "audio/mp4"]],
            ],
        ]

        parsed = mixin._parse_studio_artifact(artifact_data)
        assert parsed["type"] == "audio"
        assert parsed["status"] == "completed"
        assert parsed["audio_format"] == "immersive"
        assert parsed["target_duration_minutes"] == 20
        assert parsed["archetype_id"] == "news_brief"
        assert parsed["audio_url"] == "https://lh3.googleusercontent.com/audio.m4a"


# =============================================================================
# Service Layer Tests
# =============================================================================


class TestServiceImmersiveAudio:
    def _mock_client(self) -> MagicMock:
        client = MagicMock()
        client.get_notebook_sources_with_types.return_value = [{"id": "src-1"}]
        client.create_audio_overview.return_value = {
            "artifact_id": "art-imm-99",
            "status": "queued",
            "type": "audio",
            "format": "immersive",
        }
        return client

    def test_create_immersive_defaults_to_5_minutes(self):
        client = self._mock_client()
        result = studio_service.create_artifact(
            client,
            "nb-1",
            "audio",
            audio_format="immersive",
            focus_prompt="A documentary walkthrough.",
        )

        assert result["artifact_id"] == "art-imm-99"
        client.create_audio_overview.assert_called_once_with(
            "nb-1",
            source_ids=["src-1"],
            format_code=constants.AUDIO_FORMAT_IMMERSIVE,
            length_code=None,
            language="en",
            focus_prompt="A documentary walkthrough.",
            target_duration_minutes=5,
            archetype_id=None,
            show_description=None,
            speaker_descriptions=None,
            sound_direction=None,
        )

    def test_create_immersive_merges_show_premise_and_steering(self):
        client = self._mock_client()
        show = {
            "title": "Live Bug Triage",
            "premise": "Two engineers debug auth locks.",
            "archetype_id": "qa_triage_desk",
            "show_description": "Full show desc",
            "speaker_descriptions": [{"name": "Host 1", "description": "Fast engineer"}],
            "sound_direction": "Server room hum.",
        }
        studio_service.create_artifact(
            client,
            "nb-1",
            "audio",
            audio_format="immersive",
            audio_minutes=20,
            immersive_show=json.dumps(show),
            focus_prompt="Do not include music in the show.",
        )

        kwargs = client.create_audio_overview.call_args.kwargs
        assert kwargs["target_duration_minutes"] == 20
        assert kwargs["archetype_id"] == "qa_triage_desk"
        assert kwargs["focus_prompt"] == (
            "Two engineers debug auth locks.\n\nDo not include music in the show."
        )
        assert kwargs["show_description"] == "Full show desc"
        assert kwargs["sound_direction"] == "Server room hum."

    def test_validation_rejects_audio_length_with_immersive(self):
        client = self._mock_client()
        with pytest.raises(ValidationError, match="audio_minutes"):
            studio_service.create_artifact(
                client,
                "nb-1",
                "audio",
                audio_format="immersive",
                audio_length="long",
            )

    @pytest.mark.parametrize("bad_minutes", [7, 0, 60, True])
    def test_validation_rejects_invalid_minutes(self, bad_minutes):
        client = self._mock_client()
        with pytest.raises(ValidationError, match="audio_minutes"):
            studio_service.create_artifact(
                client,
                "nb-1",
                "audio",
                audio_format="immersive",
                audio_minutes=bad_minutes,  # type: ignore[arg-type]
            )

    def test_validation_rejects_minutes_and_show_on_classic_audio(self):
        client = self._mock_client()
        with pytest.raises(ValidationError, match="only supported when audio_format='immersive'"):
            studio_service.create_artifact(
                client,
                "nb-1",
                "audio",
                audio_format="deep_dive",
                audio_minutes=10,
            )
        with pytest.raises(ValidationError, match="only supported when audio_format='immersive'"):
            studio_service.create_artifact(
                client,
                "nb-1",
                "audio",
                audio_format="brief",
                immersive_show={"archetype_id": "news_brief"},
            )

    def test_validation_rejects_prompt_over_5000_chars(self):
        client = self._mock_client()
        with pytest.raises(ValidationError, match="5000"):
            studio_service.create_artifact(
                client,
                "nb-1",
                "audio",
                audio_format="immersive",
                focus_prompt="a" * 5001,
            )

    def test_immersive_rpc_error_includes_rollout_hint(self):
        client = self._mock_client()
        client.create_audio_overview.side_effect = RPCError("Invalid argument", error_code=3)

        with pytest.raises(ServiceError) as exc_info:
            studio_service.create_artifact(
                client, "nb-1", "audio", audio_format="immersive", audio_minutes=5
            )
        assert exc_info.value.hint is not None
        assert "Immersive Audio" in exc_info.value.hint

    def test_list_immersive_shows(self):
        client = self._mock_client()
        client.suggest_immersive_shows.return_value = [
            {
                "title": "Show 1",
                "premise": "Premise 1",
                "archetype_id": "news_brief",
                "speaker_summary": "Anchor",
                "sound_summary": "Studio",
                "preview_spec": [None, "Anchor", "Studio"],
            }
        ]

        res = studio_service.list_immersive_shows(client, "nb-1", language="en")
        assert res["count"] == 1
        assert res["durations"] == [5, 10, 20, 30, 40]
        assert res["shows"][0]["title"] == "Show 1"

    def test_create_immersive_preview_writes_mp3_and_enforces_root(
        self, tmp_path: Path, monkeypatch
    ):
        client = self._mock_client()
        client.generate_immersive_preview.return_value = {
            "audio_bytes": b"ID3\x04audio",
            "mime_type": "audio/mpeg",
            "duration_seconds": 22.7,
            "show_description": "Expanded desc",
            "speaker_descriptions": [{"name": "Host 1", "description": "Voice"}],
            "sound_direction": "Dry studio",
        }
        monkeypatch.setenv("NOTEBOOKLM_DOWNLOAD_DIR", str(tmp_path))

        out = studio_service.create_immersive_preview(
            client,
            "nb-1",
            immersive_show={
                "title": "Show 1",
                "premise": "Premise 1",
                "archetype_id": "news_brief",
            },
            output_path="clip.mp3",
            enforce_output_root=True,
        )
        assert out["output_path"] == str((tmp_path / "clip.mp3").resolve())
        assert (tmp_path / "clip.mp3").read_bytes() == b"ID3\x04audio"
        assert out["show_spec"]["sound_direction"] == "Dry studio"

        # Path traversal outside NOTEBOOKLM_DOWNLOAD_DIR must fail
        with pytest.raises(ValidationError, match="outside"):
            studio_service.create_immersive_preview(
                client,
                "nb-1",
                premise="Premise 1",
                output_path=str(tmp_path.parent / "escape.mp3"),
                enforce_output_root=True,
            )


# =============================================================================
# MCP Tool Tests
# =============================================================================


class TestMCPImmersiveAudio:
    def test_studio_create_immersive_preview_shows_minutes_and_show(self):
        res = mcp_studio.studio_create(
            notebook_id="nb-1",
            artifact_type="audio",
            audio_format="immersive",
            audio_minutes=20,
            immersive_show={"title": "Live Bug Triage", "archetype_id": "qa_triage_desk"},
            confirm=False,
        )
        assert res["status"] == "pending_confirmation"
        assert res["settings"]["format"] == "immersive"
        assert res["settings"]["minutes"] == 20
        assert "length" not in res["settings"]
        assert res["settings"]["show_title"] == "Live Bug Triage"
        assert res["settings"]["archetype_id"] == "qa_triage_desk"

    def test_studio_create_immersive_confirm_forwards_params(self, monkeypatch):
        monkeypatch.setattr(mcp_studio, "_studio_auth_is_valid", lambda: (True, None, None))
        monkeypatch.setattr(mcp_studio, "get_client", lambda: MagicMock())
        monkeypatch.setattr(
            mcp_studio.notebooks_service,
            "notebook_url",
            lambda _c, nb: f"https://notebook.google.com/notebook/{nb}",
        )
        mock_create = MagicMock(
            return_value={
                "artifact_type": "audio",
                "artifact_id": "art-mcp-1",
                "status": "queued",
                "message": "Audio generation started.",
            }
        )
        monkeypatch.setattr(mcp_studio.studio_service, "create_artifact", mock_create)

        res = mcp_studio.studio_create(
            notebook_id="nb-1",
            artifact_type="audio",
            audio_format="immersive",
            audio_minutes=30,
            immersive_show={"archetype_id": "news_brief", "premise": "News premise"},
            confirm=True,
        )
        assert res["status"] == "success"
        assert res["artifact_id"] == "art-mcp-1"
        assert mock_create.call_args.kwargs["audio_format"] == "immersive"
        assert mock_create.call_args.kwargs["audio_minutes"] == 30
        assert mock_create.call_args.kwargs["immersive_show"]["archetype_id"] == "news_brief"

    def test_studio_status_immersive_shows_and_list_types(self, monkeypatch):
        types_res = mcp_studio.studio_status(notebook_id="nb-1", action="list_types")
        assert "immersive" in types_res["types"]["audio"]["options"]["audio_format"]
        assert types_res["types"]["audio"]["options"]["audio_minutes"] == [5, 10, 20, 30, 40]

        monkeypatch.setattr(mcp_studio, "get_client", lambda: MagicMock())
        monkeypatch.setattr(
            mcp_studio.notebooks_service,
            "notebook_url",
            lambda _c, nb: f"https://notebook.google.com/notebook/{nb}",
        )
        monkeypatch.setattr(
            mcp_studio.studio_service,
            "list_immersive_shows",
            MagicMock(
                return_value={
                    "notebook_id": "nb-1",
                    "language": "en",
                    "durations": [5, 10, 20, 30, 40],
                    "shows": [{"title": "Show A", "premise": "Premise A"}],
                    "count": 1,
                }
            ),
        )
        shows_res = mcp_studio.studio_status(notebook_id="nb-1", action="immersive_shows")
        assert shows_res["status"] == "success"
        assert shows_res["action"] == "immersive_shows"
        assert shows_res["count"] == 1


# =============================================================================
# CLI Tests
# =============================================================================


class TestCLIImmersiveAudio:
    def test_cli_audio_create_immersive_with_minutes_and_show_file(self, tmp_path: Path):
        show_file = tmp_path / "show.json"
        show_file.write_text(
            json.dumps({"title": "Show X", "premise": "Premise X", "archetype_id": "news_brief"}),
            encoding="utf-8",
        )
        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        with (
            patch("notebooklm_tools.cli.commands.studio.get_client", return_value=mock_client),
            patch(
                "notebooklm_tools.cli.commands.studio.studio_service.create_artifact",
                return_value={
                    "artifact_type": "audio",
                    "artifact_id": "art-cli-1",
                    "status": "queued",
                    "message": "Audio generation started.",
                },
            ) as mock_create,
        ):
            result = runner.invoke(
                cli_app,
                [
                    "audio",
                    "create",
                    "nb-1",
                    "--format",
                    "immersive",
                    "--minutes",
                    "20",
                    "--show-json",
                    f"@{show_file}",
                    "--confirm",
                    "--json",
                ],
            )
        assert result.exit_code == 0, result.output
        assert mock_create.call_args.kwargs["audio_format"] == "immersive"
        assert mock_create.call_args.kwargs["audio_minutes"] == 20
        assert mock_create.call_args.kwargs["immersive_show"]["archetype_id"] == "news_brief"

    def test_cli_audio_shows_list_and_create(self):
        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        shows_payload = {
            "notebook_id": "nb-1",
            "language": "en",
            "durations": [5, 10, 20, 30, 40],
            "shows": [
                {
                    "title": "Tech Briefing",
                    "premise": "Premise 1",
                    "archetype_id": "news_brief",
                    "speaker_summary": "Anchor",
                    "sound_summary": "Dry studio",
                }
            ],
            "count": 1,
        }
        with (
            patch("notebooklm_tools.cli.commands.studio.get_client", return_value=mock_client),
            patch(
                "notebooklm_tools.cli.commands.studio.studio_service.list_immersive_shows",
                return_value=shows_payload,
            ),
            patch(
                "notebooklm_tools.cli.commands.studio.studio_service.create_artifact",
                return_value={
                    "artifact_type": "audio",
                    "artifact_id": "art-cli-show",
                    "status": "queued",
                    "message": "Started",
                },
            ) as mock_create,
        ):
            res_list = runner.invoke(cli_app, ["audio", "shows", "nb-1", "--json"])
            assert res_list.exit_code == 0, res_list.output
            assert json.loads(res_list.output)["count"] == 1

            res_create = runner.invoke(
                cli_app,
                [
                    "audio",
                    "shows",
                    "nb-1",
                    "--create",
                    "1",
                    "--minutes",
                    "10",
                    "--confirm",
                    "--json",
                ],
            )
            assert res_create.exit_code == 0, res_create.output
            assert mock_create.call_args.kwargs["audio_format"] == "immersive"
            assert mock_create.call_args.kwargs["audio_minutes"] == 10
            assert mock_create.call_args.kwargs["immersive_show"]["title"] == "Tech Briefing"
