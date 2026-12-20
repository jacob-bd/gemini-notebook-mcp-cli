"""Tests for Studio CLI commands."""

import json
from unittest.mock import MagicMock, patch

import click
import pytest
from typer.testing import CliRunner

from notebooklm_tools.cli.commands.studio import app, report_app, slides_app, video_app
from notebooklm_tools.cli.main import app as main_app
from notebooklm_tools.services.errors import ServiceError


@pytest.fixture
def runner():
    return CliRunner()


def test_slides_revise_surfaces_service_hint(runner):
    mock_client = MagicMock()
    mock_client.__enter__ = lambda s: s
    mock_client.__exit__ = MagicMock(return_value=False)
    alias_mgr = MagicMock()
    alias_mgr.resolve.side_effect = lambda x: x

    with (
        patch("notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=alias_mgr),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=mock_client),
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.revise_artifact",
            side_effect=ServiceError(
                "backend rejected revision",
                user_message="Failed to revise slide deck — Google API error code 7 (PERMISSION_DENIED).",
                hint=(
                    "Verify the artifact_id points to a completed slide deck in an editable "
                    "notebook you own. NotebookLM rejects revisions for view-only/shared decks."
                ),
            ),
        ),
    ):
        result = runner.invoke(
            slides_app,
            [
                "revise",
                "art-1",
                "--slide",
                "1 Tighten the title",
                "--confirm",
            ],
        )

    assert result.exit_code == 1
    assert "PERMISSION_DENIED" in result.output
    assert "Hint:" in result.output
    assert "editable" in result.output
    assert "notebook you own" in result.output


def _status_client():
    client = MagicMock()
    client.__enter__ = lambda instance: instance
    client.__exit__ = MagicMock(return_value=False)
    return client


def _status_result():
    return {
        "artifacts": [
            {"artifact_id": "video-1", "type": "video", "status": "completed"},
            {"artifact_id": "audio-1", "type": "audio", "status": "completed"},
        ],
        "total": 2,
        "completed": 2,
        "in_progress": 0,
        "queued": 0,
        "returned": 2,
        "offset": 0,
        "limit": 20,
        "has_more": False,
    }


def test_studio_status_can_emit_mcp_compatible_json(runner):
    alias_manager = MagicMock()
    alias_manager.resolve.side_effect = lambda value: value
    client = _status_client()

    with (
        patch("notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=alias_manager),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=client),
        patch(
            "notebooklm_tools.cli.commands.studio.notebooks_service.notebook_url",
            return_value="https://notebook.cloud.google.com/eu/notebook/nb-1?project=project-123",
        ) as get_notebook_url,
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.get_studio_status",
            return_value=_status_result(),
        ) as get_status,
    ):
        result = runner.invoke(
            app,
            ["status", "nb-1", "--json", "--mcp-compatible"],
        )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "success"
    assert payload["artifacts"][0]["artifact_id"] == "video-1"
    assert payload["notebook_url"] == (
        "https://notebook.cloud.google.com/eu/notebook/nb-1?project=project-123"
    )
    assert payload["summary"]["queued"] == 0
    assert payload["pagination"] == {
        "returned": 2,
        "offset": 0,
        "limit": 20,
        "has_more": False,
    }
    get_status.assert_called_once_with(
        client,
        "nb-1",
        artifact_id=None,
        include_details=False,
        limit=20,
        offset=0,
    )
    get_notebook_url.assert_called_once_with(client, "nb-1")


def test_video_list_only_emits_video_artifacts(runner):
    alias_manager = MagicMock()
    alias_manager.resolve.side_effect = lambda value: value

    with (
        patch("notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=alias_manager),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=_status_client()),
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.get_studio_status",
            return_value=_status_result(),
        ),
    ):
        result = runner.invoke(video_app, ["list", "nb-1", "--json"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == [
        {
            "id": "video-1",
            "artifact_id": "video-1",
            "type": "video",
            "status": "completed",
            "custom_instructions": None,
            "visual_style_prompt": None,
        }
    ]


def _cli_client():
    mock_client = MagicMock()
    mock_client.__enter__ = lambda s: s
    mock_client.__exit__ = MagicMock(return_value=False)
    alias_mgr = MagicMock()
    alias_mgr.resolve.side_effect = lambda x: x
    return mock_client, alias_mgr


def test_element_create_parses_settings(runner):
    client, aliases = _cli_client()
    with (
        patch("notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=aliases),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=client),
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.generate_report_element",
            return_value={
                "report_id": "r",
                "element_id": "e",
                "title": "T",
                "outcome": "started",
                "element_status": "queued",
                "message": "ok",
            },
        ) as gen,
    ):
        result = runner.invoke(
            report_app,
            [
                "element",
                "create",
                "nb",
                "r",
                "--type",
                "quiz",
                "--setting",
                "difficulty=hard",
                "--setting",
                "question_amount=more",
                "--confirm",
            ],
        )
    assert result.exit_code == 0, result.output
    assert gen.call_args.kwargs["settings"] == {"difficulty": "hard", "question_amount": "more"}


def test_element_create_rejects_malformed_setting(runner):
    result = runner.invoke(
        report_app,
        ["element", "create", "nb", "r", "--type", "quiz", "--setting", "hard", "--confirm"],
    )
    assert result.exit_code != 0
    assert "name=value" in result.output


def test_create_batch_rejects_bad_plan_file_before_network(runner, tmp_path):
    bad = tmp_path / "plan.json"
    bad.write_text("not json")
    client, aliases = _cli_client()
    with (
        patch("notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=aliases),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=client) as gc,
    ):
        result = runner.invoke(
            report_app, ["element", "create-batch", "nb", "r", "--plan", str(bad), "--confirm"]
        )
    assert result.exit_code != 0
    gc.assert_not_called()


def test_create_batch_runs_plan(runner, tmp_path):
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps([{"element_id": "e1"}, {"element_id": "e2", "settings": {"difficulty": "easy"}}])
    )
    client, aliases = _cli_client()
    batch = {
        "report_id": "r",
        "results": [
            {
                "element_id": "e1",
                "title": "A",
                "outcome": "started",
                "element_status": "queued",
                "error": None,
                "error_category": None,
            },
            {
                "element_id": "e2",
                "title": "B",
                "outcome": "unknown",
                "element_status": None,
                "error": "lost",
                "error_category": "unknown_outcome",
            },
        ],
        "counts": {"started": 1, "failed": 0, "unknown": 1, "not_started": 0},
        "stopped_reason": None,
    }
    with (
        patch("notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=aliases),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=client),
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.generate_report_elements",
            return_value=batch,
        ) as gen,
    ):
        result = runner.invoke(
            report_app,
            ["element", "create-batch", "nb", "r", "--plan", str(plan), "--confirm", "--json"],
        )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["counts"]["unknown"] == 1
    assert gen.call_args.args[3][1]["settings"] == {"difficulty": "easy"}


def test_elements_wait_passes_ids(runner):
    client, aliases = _cli_client()
    with (
        patch("notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=aliases),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=client),
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.list_report_elements",
            return_value={"elements": [], "timed_out": False, "review_label": None},
        ) as lst,
    ):
        result = runner.invoke(
            report_app,
            [
                "elements",
                "nb",
                "r",
                "--wait",
                "e1",
                "--wait",
                "e2",
                "--timeout",
                "60",
                "--json",
            ],
        )
    assert result.exit_code == 0, result.output
    assert lst.call_args.kwargs["wait_for"] == ["e1", "e2"]
    assert lst.call_args.kwargs["timeout"] == 60.0


def _comic_patches(client, create_return=None):
    alias_mgr = MagicMock()
    alias_mgr.resolve.side_effect = lambda x: x
    return (
        patch("notebooklm_tools.cli.commands.studio.get_alias_manager", return_value=alias_mgr),
        patch("notebooklm_tools.cli.commands.studio.get_client", return_value=client),
    )


def test_comic_create_passes_exact_service_kwargs(runner, monkeypatch):
    monkeypatch.setenv("NOTEBOOKLM_HL", "de")
    client = _status_client()
    alias_patch, client_patch = _comic_patches(client)

    with (
        alias_patch,
        client_patch,
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.create_artifact",
            return_value={"artifact_id": "c-1", "status": "queued"},
        ) as create,
    ):
        result = runner.invoke(
            main_app,
            [
                "comic",
                "create",
                "nb-1",
                "--style",
                "fantasy",
                "--length",
                "long",
                "-o",
                "portrait",
                "--focus",
                "heist",
                "-s",
                "src-1,src-2",
                "--confirm",
            ],
        )

    assert result.exit_code == 0, result.output
    create.assert_called_once_with(
        client,
        "nb-1",
        "comic",
        source_ids=["src-1", "src-2"],
        comic_style="fantasy",
        comic_length="long",
        orientation="portrait",
        language="de",
        focus_prompt="heist",
    )


def test_comic_create_defaults(runner, monkeypatch):
    monkeypatch.delenv("NOTEBOOKLM_HL", raising=False)
    client = _status_client()
    alias_patch, client_patch = _comic_patches(client)

    with (
        alias_patch,
        client_patch,
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.create_artifact",
            return_value={"artifact_id": "c-1", "status": "queued"},
        ) as create,
    ):
        result = runner.invoke(main_app, ["comic", "create", "nb-1", "--confirm"])

    assert result.exit_code == 0, result.output
    create.assert_called_once_with(
        client,
        "nb-1",
        "comic",
        source_ids=None,
        comic_style="default",
        comic_length="medium",
        orientation="landscape",
        language="en",
        focus_prompt="",
    )


def test_comic_create_rejects_square_orientation(runner):
    client = _status_client()
    alias_patch, client_patch = _comic_patches(client)

    with alias_patch, client_patch:
        result = runner.invoke(main_app, ["comic", "create", "nb-1", "-o", "square", "--confirm"])

    assert result.exit_code == 1
    assert "square" in result.output
    assert "landscape, portrait" in result.output


def test_comic_create_has_no_short_focus_flag(runner):
    result = runner.invoke(main_app, ["comic", "create", "nb-1", "-f", "heist", "--confirm"])

    assert result.exit_code == 2
    # CI forces color, which splits the message with escape codes.
    assert "No such option: -f" in click.unstyle(result.output)


def test_create_comic_verb_delegates_to_studio_create(runner):
    from notebooklm_tools.cli.commands.verbs import create_app

    with patch("notebooklm_tools.cli.commands.verbs.create_comic") as create_comic:
        result = runner.invoke(
            create_app,
            ["comic", "nb-1", "--style", "kawaii", "--length", "one_page", "--confirm"],
        )

    assert result.exit_code == 0, result.output
    create_comic.assert_called_once_with(
        notebook_id="nb-1",
        style="kawaii",
        length="one_page",
        orientation="landscape",
        language="",
        focus="",
        source_ids=None,
        confirm=True,
        json_output=False,
        profile=None,
    )


def test_download_comic_verb_delegates_to_download_comic(runner):
    from notebooklm_tools.cli.commands.verbs import download_app

    with patch("notebooklm_tools.cli.commands.verbs.download_comic") as download_comic:
        result = runner.invoke(
            download_app,
            ["comic", "nb-1", "--id", "c-1", "--format", "png", "--pages", "2,4", "--no-progress"],
        )

    assert result.exit_code == 0, result.output
    download_comic.assert_called_once_with(
        notebook_id="nb-1",
        output=None,
        artifact_id="c-1",
        no_progress=True,
        format="png",
        pages="2,4",
        uniform=False,
    )


def test_download_comic_uses_pdf_default_filename(runner):
    from notebooklm_tools.cli.commands.download import app as download_cli

    with patch("notebooklm_tools.cli.commands.download._streaming_download") as streaming:
        result = runner.invoke(download_cli, ["comic", "nb-1", "--no-progress"])

    assert result.exit_code == 0, result.output
    streaming.assert_called_once_with(
        "nb-1",
        "comic",
        None,
        None,
        True,
        "comic.pdf",
        "Downloading comic",
        comic_format="pdf",
        pages=None,
        uniform_pages=False,
    )


def test_download_comic_png_default_dir_and_pages(runner):
    from notebooklm_tools.cli.commands.download import app as download_cli

    with patch("notebooklm_tools.cli.commands.download._streaming_download") as streaming:
        result = runner.invoke(
            download_cli, ["comic", "nb-1", "--format", "png", "--pages", "2-3", "--no-progress"]
        )

    assert result.exit_code == 0, result.output
    streaming.assert_called_once_with(
        "nb-1",
        "comic",
        None,
        None,
        True,
        "comic_pages",
        "Downloading comic",
        comic_format="png",
        pages="2-3",
        uniform_pages=False,
    )


def test_download_comic_jpg_default_dir_and_pages(runner):
    from notebooklm_tools.cli.commands.download import app as download_cli

    with patch("notebooklm_tools.cli.commands.download._streaming_download") as streaming:
        result = runner.invoke(
            download_cli, ["comic", "nb-1", "--format", "jpg", "--pages", "2-3", "--no-progress"]
        )

    assert result.exit_code == 0, result.output
    streaming.assert_called_once_with(
        "nb-1",
        "comic",
        None,
        None,
        True,
        "comic_pages",
        "Downloading comic",
        comic_format="jpg",
        pages="2-3",
        uniform_pages=False,
    )


def test_download_comic_uniform_flag_and_validation(runner):
    from notebooklm_tools.cli.commands.download import app as download_cli

    with patch("notebooklm_tools.cli.commands.download._streaming_download") as streaming:
        ok = runner.invoke(download_cli, ["comic", "nb-1", "--uniform", "--no-progress"])
    assert ok.exit_code == 0, ok.output
    assert streaming.call_args.kwargs["uniform_pages"] is True

    bad = runner.invoke(download_cli, ["comic", "nb-1", "--format", "jpg", "--uniform"])
    assert bad.exit_code != 0
    assert "--uniform is only supported with --format pdf" in bad.output


def test_download_comic_rejects_pages_without_png(runner):
    from notebooklm_tools.cli.commands.download import app as download_cli

    result = runner.invoke(download_cli, ["comic", "nb-1", "--pages", "1"])

    assert result.exit_code != 0
    assert "--pages is only supported with --format png or jpg" in result.output


def test_comic_revise_passes_page_changes(runner):
    client = MagicMock()
    alias_patch, client_patch = _comic_patches(client)

    with (
        alias_patch,
        client_patch,
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.revise_comic",
            return_value={"artifact_id": "c-2"},
        ) as revise,
    ):
        result = runner.invoke(
            main_app,
            ["comic", "revise", "nb-1", "c-1", "--page", "2 night", "--add", "0 cover",
             "--delete", "4", "--order", "2,1,3,5", "--confirm"],
        )  # fmt: skip

    assert result.exit_code == 0, result.output
    assert revise.call_args.args[1:] == ("nb-1", "c-1")
    assert revise.call_args.kwargs == {
        "page_instructions": [{"slide": 2, "instruction": "night"}],
        "add_pages": [{"after": 0, "instruction": "cover"}],
        "delete_pages": [4],
        "page_order": [2, 1, 3, 5],
    }


@pytest.mark.parametrize("option", [["--page", "night"], ["--delete", "two"]])
def test_comic_revise_rejects_malformed_options(runner, option):
    alias_patch, client_patch = _comic_patches(MagicMock())

    with alias_patch, client_patch:
        result = runner.invoke(main_app, ["comic", "revise", "nb-1", "c-1", *option, "-y"])

    assert result.exit_code == 1


@pytest.mark.parametrize("cmd", [["site", "create"], ["create", "site"]])
def test_site_create_cli_forwards_focus_and_language(runner, cmd):
    client = MagicMock()
    alias_patch, client_patch = _comic_patches(client)

    with (
        alias_patch,
        client_patch,
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.create_artifact",
            return_value={
                "artifact_type": "site",
                "artifact_id": "site-1",
                "status": "queued",
                "message": "Site generation started.",
            },
        ) as create_mock,
    ):
        result = runner.invoke(
            main_app,
            [
                *cmd,
                "nb-1",
                "--focus",
                "Build a colorful kids Tetris lab",
                "--language",
                "es",
                "--source-ids",
                "s1,s2",
                "--confirm",
            ],
        )

    assert result.exit_code == 0, result.output
    assert create_mock.call_args.args[1:] == ("nb-1", "site")
    assert create_mock.call_args.kwargs == {
        "source_ids": ["s1", "s2"],
        "language": "es",
        "focus_prompt": "Build a colorful kids Tetris lab",
    }


@pytest.mark.parametrize("cmd", [["site", "create"], ["create", "site"]])
def test_site_create_cli_allows_omitting_focus(runner, cmd):
    client = MagicMock()
    alias_patch, client_patch = _comic_patches(client)

    with (
        alias_patch,
        client_patch,
        patch(
            "notebooklm_tools.cli.commands.studio.studio_service.create_artifact",
            return_value={
                "artifact_type": "site",
                "artifact_id": "site-auto",
                "status": "queued",
                "message": "Site generation started.",
            },
        ) as create_mock,
    ):
        result = runner.invoke(main_app, [*cmd, "nb-1", "-y"])

    assert result.exit_code == 0, result.output
    assert create_mock.call_args.args[1:] == ("nb-1", "site")
    assert create_mock.call_args.kwargs == {
        "source_ids": None,
        "language": "en",
        "focus_prompt": "",
    }
