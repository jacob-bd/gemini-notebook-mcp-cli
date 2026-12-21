from unittest.mock import MagicMock, patch

import yaml

from notebooklm_tools.mcp.tools import pipeline as pipeline_tool

SVC = "notebooklm_tools.services.pipeline.pipeline_create"
STEPS = [{"action": "notebook_query", "params": {"query": "Summarize"}}]


def test_create_passes_name_description_steps():
    with patch(SVC, return_value={"name": "mine", "steps_count": 1}) as svc:
        out = pipeline_tool(action="create", pipeline_name="mine", description="d", steps=STEPS)
    svc.assert_called_once_with("mine", "d", STEPS, overwrite=False)
    assert out["status"] == "success" and out["name"] == "mine"


def test_create_passes_overwrite_flag():
    with patch(SVC, return_value={"name": "mine", "steps_count": 1}) as svc:
        out = pipeline_tool(
            action="create", pipeline_name="mine", description="d", steps=STEPS, overwrite=True
        )
    svc.assert_called_once_with("mine", "d", STEPS, overwrite=True)
    assert out["status"] == "success"


def test_create_requires_name_and_steps():
    assert pipeline_tool(action="create", steps=STEPS)["status"] == "error"
    assert pipeline_tool(action="create", pipeline_name="mine")["status"] == "error"


def test_create_rejects_notebook_delete(tmp_path):
    with patch("notebooklm_tools.services.pipeline.get_storage_dir", return_value=tmp_path):
        out = pipeline_tool(
            action="create",
            pipeline_name="bad",
            description="d",
            steps=[{"action": "notebook_delete", "params": {}}],
        )
    assert out["status"] == "error"
    assert not (tmp_path / "pipelines" / "bad.yaml").exists()


def test_run_rejects_preexisting_notebook_delete_without_client(tmp_path):
    pipeline_dir = tmp_path / "pipelines"
    pipeline_dir.mkdir(parents=True, exist_ok=True)
    (pipeline_dir / "legacy-delete.yaml").write_text(
        yaml.dump(
            {
                "name": "legacy-delete",
                "steps": [{"action": "notebook_delete", "params": {}}],
            }
        ),
        encoding="utf-8",
    )
    with (
        patch("notebooklm_tools.services.pipeline.get_storage_dir", return_value=tmp_path),
        patch("notebooklm_tools.mcp.tools.pipeline.get_client") as mock_get_client,
    ):
        out = pipeline_tool(action="run", notebook_id="nb-1", pipeline_name="legacy-delete")
    assert out["status"] == "error"
    mock_get_client.assert_not_called()


def test_run_studio_pipeline_requires_confirm_without_client(tmp_path):
    with (
        patch("notebooklm_tools.services.pipeline.get_storage_dir", return_value=tmp_path),
        patch("notebooklm_tools.mcp.tools.pipeline.get_client") as mock_get_client,
    ):
        out = pipeline_tool(action="run", notebook_id="nb-1", pipeline_name="ingest-and-podcast")
    assert out["status"] == "confirmation_required"
    assert out["pipeline_name"] == "ingest-and-podcast"
    assert out["studio_steps"] == [{"step": 3, "artifact_type": "audio"}]
    mock_get_client.assert_not_called()


def test_run_studio_pipeline_with_confirm_executes(tmp_path):
    fake_client = MagicMock()
    with (
        patch("notebooklm_tools.services.pipeline.get_storage_dir", return_value=tmp_path),
        patch("notebooklm_tools.mcp.tools.pipeline.get_client", return_value=fake_client),
        patch(
            "notebooklm_tools.services.pipeline.studio_service.create_artifact",
            return_value={"artifact_id": "a1"},
        ) as mock_create,
    ):
        out = pipeline_tool(
            action="run",
            notebook_id="nb-1",
            pipeline_name="multi-format",
            confirm=True,
        )
    assert out["status"] == "success"
    assert out["succeeded"] == 3
    assert mock_create.call_count == 3


def test_run_non_studio_pipeline_skips_confirm(tmp_path):
    fake_client = MagicMock()
    with (
        patch("notebooklm_tools.services.pipeline.get_storage_dir", return_value=tmp_path),
        patch("notebooklm_tools.mcp.tools.pipeline.get_client", return_value=fake_client),
        patch(
            "notebooklm_tools.services.pipeline.chat_service.query",
            return_value={"answer": "ok"},
        ) as mock_query,
    ):
        assert (
            pipeline_tool(
                action="create",
                pipeline_name="query-only",
                description="d",
                steps=STEPS,
            )["status"]
            == "success"
        )
        out = pipeline_tool(action="run", notebook_id="nb-1", pipeline_name="query-only")
    assert out["status"] == "success"
    mock_query.assert_called_once()
