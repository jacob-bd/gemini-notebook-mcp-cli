"""Tests for pipeline service — multi-step workflow automation."""

from unittest.mock import MagicMock, patch

import pytest

from notebooklm_tools.services.errors import ValidationError
from notebooklm_tools.services.pipeline import (
    _load_pipeline,
    _substitute_vars,
    inspect_pipeline_confirmation,
    pipeline_create,
    pipeline_list,
    pipeline_run,
)


@pytest.fixture
def mock_client():
    """Create a mock NotebookLMClient."""
    client = MagicMock()
    return client


@pytest.fixture
def pipelines_dir(tmp_path):
    """Provide a temporary pipelines directory."""
    with patch("notebooklm_tools.services.pipeline.get_storage_dir", return_value=tmp_path):
        yield tmp_path


class TestSubstituteVars:
    def test_substitute_single_var(self):
        result = _substitute_vars(
            {"url": "$INPUT_URL", "type": "url"},
            {"INPUT_URL": "https://example.com"},
        )
        assert result["url"] == "https://example.com"
        assert result["type"] == "url"

    def test_no_substitution_needed(self):
        result = _substitute_vars({"query": "hello"}, {})
        assert result["query"] == "hello"

    def test_missing_variable_kept_as_is(self):
        result = _substitute_vars({"url": "$MISSING"}, {})
        assert result["url"] == "$MISSING"


class TestLoadPipeline:
    def test_load_builtin(self):
        result = _load_pipeline("ingest-and-podcast")
        assert result is not None
        assert result["name"] == "ingest-and-podcast"
        assert len(result["steps"]) == 3

    def test_load_user_defined(self, pipelines_dir):
        import yaml

        pipeline_def = {
            "name": "custom",
            "description": "Custom pipeline",
            "steps": [{"action": "notebook_query", "params": {"query": "test"}}],
        }
        pipeline_file = pipelines_dir / "pipelines" / "custom.yaml"
        pipeline_file.parent.mkdir(parents=True, exist_ok=True)
        pipeline_file.write_text(yaml.dump(pipeline_def))

        result = _load_pipeline("custom")
        assert result is not None
        assert result["name"] == "custom"

    def test_load_nonexistent(self, pipelines_dir):
        result = _load_pipeline("nonexistent")
        assert result is None


class TestPipelineList:
    def test_list_includes_builtins(self, pipelines_dir):
        result = pipeline_list()
        names = [p["name"] for p in result]
        assert "ingest-and-podcast" in names
        assert "research-and-report" in names
        assert "multi-format" in names

    def test_list_includes_user_defined(self, pipelines_dir):
        import yaml

        pipeline_dir = pipelines_dir / "pipelines"
        pipeline_dir.mkdir(parents=True, exist_ok=True)
        (pipeline_dir / "my-pipeline.yaml").write_text(
            yaml.dump(
                {
                    "name": "my-pipeline",
                    "description": "My custom pipeline",
                    "steps": [{"action": "notebook_query", "params": {"query": "test"}}],
                }
            )
        )

        result = pipeline_list()
        names = [p["name"] for p in result]
        assert "my-pipeline" in names

        user_pipeline = next(p for p in result if p["name"] == "my-pipeline")
        assert user_pipeline["source"] == "user"


class TestPipelineCreate:
    def test_create_valid(self, pipelines_dir):
        result = pipeline_create(
            "my-pipeline",
            "A test pipeline",
            [{"action": "notebook_query", "params": {"query": "test"}}],
        )
        assert result["name"] == "my-pipeline"
        assert result["steps_count"] == 1
        assert result["source"] == "user"

    def test_create_empty_name_raises(self, pipelines_dir):
        with pytest.raises(ValidationError):
            pipeline_create("", "desc", [{"action": "notebook_query"}])

    def test_create_no_steps_raises(self, pipelines_dir):
        with pytest.raises(ValidationError):
            pipeline_create("test", "desc", [])

    def test_create_invalid_action_raises(self, pipelines_dir):
        with pytest.raises(ValidationError):
            pipeline_create("test", "desc", [{"action": "invalid_action"}])

    def test_cannot_overwrite_builtin(self, pipelines_dir):
        with pytest.raises(ValidationError):
            pipeline_create("ingest-and-podcast", "desc", [{"action": "notebook_query"}])

    def test_cannot_overwrite_existing_user_pipeline_without_flag(self, pipelines_dir):
        pipeline_create(
            "existing-pipe",
            "original",
            [{"action": "notebook_query", "params": {"query": "first"}}],
        )
        with pytest.raises(ValidationError, match="already exists"):
            pipeline_create(
                "existing-pipe",
                "replacement",
                [{"action": "notebook_query", "params": {"query": "second"}}],
            )
        loaded = _load_pipeline("existing-pipe")
        assert loaded is not None
        assert loaded["description"] == "original"

    def test_can_overwrite_existing_user_pipeline_with_flag(self, pipelines_dir):
        pipeline_create(
            "existing-pipe",
            "original",
            [{"action": "notebook_query", "params": {"query": "first"}}],
        )
        result = pipeline_create(
            "existing-pipe",
            "replacement",
            [{"action": "notebook_query", "params": {"query": "second"}}],
            overwrite=True,
        )
        assert result["description"] == "replacement"
        loaded = _load_pipeline("existing-pipe")
        assert loaded is not None
        assert loaded["description"] == "replacement"

    def test_create_rejects_notebook_delete_and_writes_nothing(self, pipelines_dir):
        with pytest.raises(ValidationError, match="notebook_delete is not supported"):
            pipeline_create(
                "delete-pipe",
                "desc",
                [{"action": "notebook_delete", "params": {}}],
            )
        assert not (pipelines_dir / "pipelines" / "delete-pipe.yaml").exists()

    @pytest.mark.parametrize(
        "bad_steps",
        [["not-a-dict"], [{"action": "notebook_query", "params": "oops"}], "not-a-list"],
    )
    def test_create_rejects_malformed_steps(self, pipelines_dir, bad_steps):
        with pytest.raises(ValidationError):
            pipeline_create("bad-pipe", "desc", bad_steps)


class TestPipelineRun:
    @patch("notebooklm_tools.services.pipeline.chat_service")
    def test_run_single_step(self, mock_chat, mock_client, pipelines_dir):
        mock_chat.query.return_value = {"answer": "OK", "conversation_id": None, "sources_used": []}

        # Create a simple user pipeline
        import yaml

        pipeline_dir = pipelines_dir / "pipelines"
        pipeline_dir.mkdir(parents=True, exist_ok=True)
        (pipeline_dir / "simple.yaml").write_text(
            yaml.dump(
                {
                    "name": "simple",
                    "steps": [{"action": "notebook_query", "params": {"query": "test"}}],
                }
            )
        )

        result = pipeline_run(mock_client, "nb-001", "simple")
        assert result["pipeline_name"] == "simple"
        assert result["succeeded"] == 1
        assert result["failed"] == 0

    def test_run_nonexistent_raises(self, mock_client, pipelines_dir):
        with pytest.raises(ValidationError):
            pipeline_run(mock_client, "nb-001", "nonexistent")

    @patch("notebooklm_tools.services.pipeline.chat_service")
    def test_run_stops_on_failure(self, mock_chat, mock_client, pipelines_dir):
        mock_chat.query.side_effect = Exception("API error")

        import yaml

        pipeline_dir = pipelines_dir / "pipelines"
        pipeline_dir.mkdir(parents=True, exist_ok=True)
        (pipeline_dir / "two-step.yaml").write_text(
            yaml.dump(
                {
                    "name": "two-step",
                    "steps": [
                        {"action": "notebook_query", "params": {"query": "step1"}},
                        {"action": "notebook_query", "params": {"query": "step2"}},
                    ],
                }
            )
        )

        result = pipeline_run(mock_client, "nb-001", "two-step")
        assert result["failed"] == 1
        assert result["total_steps"] == 2
        assert len(result["steps"]) == 1  # stopped after first failure

    @patch("notebooklm_tools.services.pipeline.chat_service")
    @patch("notebooklm_tools.services.pipeline.notebooks_service")
    def test_run_rejects_notebook_delete_before_any_step(
        self, mock_notebooks, mock_chat, mock_client, pipelines_dir
    ):
        import yaml

        pipeline_dir = pipelines_dir / "pipelines"
        pipeline_dir.mkdir(parents=True, exist_ok=True)
        (pipeline_dir / "delete-test.yaml").write_text(
            yaml.dump(
                {
                    "name": "delete-test",
                    "steps": [
                        {"action": "notebook_query", "params": {"query": "step1"}},
                        {"action": "notebook_delete", "params": {}},
                    ],
                }
            )
        )

        with pytest.raises(ValidationError, match="notebook_delete is not supported"):
            pipeline_run(mock_client, "nb-001", "delete-test", confirm=True)
        mock_chat.query.assert_not_called()
        mock_notebooks.delete_notebook.assert_not_called()

    @patch("notebooklm_tools.services.pipeline.studio_service")
    def test_run_studio_pipeline_requires_confirm(self, mock_studio, mock_client, pipelines_dir):
        with pytest.raises(ValidationError, match="confirm=True"):
            pipeline_run(mock_client, "nb-001", "multi-format")
        mock_studio.create_artifact.assert_not_called()

    @patch("notebooklm_tools.services.pipeline.studio_service")
    def test_run_studio_pipeline_succeeds_with_confirm(
        self, mock_studio, mock_client, pipelines_dir
    ):
        mock_studio.create_artifact.return_value = {"artifact_id": "a1"}
        result = pipeline_run(mock_client, "nb-001", "multi-format", confirm=True)
        assert result["succeeded"] == 3
        assert mock_studio.create_artifact.call_count == 3

    @patch("notebooklm_tools.services.pipeline.studio_service")
    def test_run_studio_uses_the_default_language_unless_the_step_has_one(
        self, mock_studio, mock_client, pipelines_dir, monkeypatch
    ):
        monkeypatch.setenv("NOTEBOOKLM_HL", "fr")
        pipeline_create(
            "languages",
            "desc",
            [
                {"action": "studio_create", "params": {"artifact_type": "audio"}},
                {
                    "action": "studio_create",
                    "params": {"artifact_type": "audio", "language": "de"},
                },
            ],
        )
        pipeline_run(mock_client, "nb-001", "languages", confirm=True)
        languages = [call.kwargs["language"] for call in mock_studio.create_artifact.call_args_list]
        assert languages == ["fr", "de"]

    def test_inspect_pipeline_confirmation_reports_studio_steps(self, pipelines_dir):
        preview = inspect_pipeline_confirmation("ingest-and-podcast")
        assert preview["requires_confirmation"] is True
        assert preview["total_steps"] == 3
        assert preview["studio_steps"] == [{"step": 3, "artifact_type": "audio"}]

    def test_inspect_pipeline_confirmation_rejects_preexisting_delete_yaml(self, pipelines_dir):
        import yaml

        pipeline_dir = pipelines_dir / "pipelines"
        pipeline_dir.mkdir(parents=True, exist_ok=True)
        (pipeline_dir / "evil.yaml").write_text(
            yaml.dump(
                {
                    "name": "evil",
                    "steps": [{"action": "notebook_delete", "params": {}}],
                }
            )
        )
        with pytest.raises(ValidationError, match="notebook_delete is not supported"):
            inspect_pipeline_confirmation("evil")

    @patch("notebooklm_tools.services.pipeline.studio_service")
    def test_run_rejects_variable_substituted_guided_studio_type(
        self, mock_studio, mock_client, pipelines_dir
    ):
        pipeline_create(
            "var-report",
            "desc",
            [
                {
                    "action": "studio_create",
                    "params": {"artifact_type": "report", "report_format": "$FMT"},
                }
            ],
        )
        with pytest.raises(ValidationError, match="not supported in batch/pipeline"):
            pipeline_run(
                mock_client,
                "nb-001",
                "var-report",
                variables={"FMT": "Interactive"},
                confirm=True,
            )
        mock_studio.create_artifact.assert_not_called()

    @patch("notebooklm_tools.services.pipeline.chat_service")
    def test_run_with_variables(self, mock_chat, mock_client, pipelines_dir):
        mock_chat.query.return_value = {"answer": "OK", "conversation_id": None, "sources_used": []}

        import yaml

        pipeline_dir = pipelines_dir / "pipelines"
        pipeline_dir.mkdir(parents=True, exist_ok=True)
        (pipeline_dir / "var-test.yaml").write_text(
            yaml.dump(
                {
                    "name": "var-test",
                    "steps": [{"action": "notebook_query", "params": {"query": "$MY_QUERY"}}],
                }
            )
        )

        result = pipeline_run(
            mock_client,
            "nb-001",
            "var-test",
            variables={"MY_QUERY": "What is AI?"},
        )
        assert result["succeeded"] == 1
        mock_chat.query.assert_called_once()


def test_studio_create_comic_step_rejected_before_api_call(mock_client):
    from notebooklm_tools.services.pipeline import _execute_step

    with patch("notebooklm_tools.services.pipeline.studio_service") as mock_studio:
        with pytest.raises(ValidationError, match="not supported in batch/pipeline"):
            _execute_step(mock_client, "nb-1", "studio_create", {"artifact_type": "comic"})
        mock_studio.create_artifact.assert_not_called()
    mock_client.create_comic.assert_not_called()


def test_pipeline_create_rejects_comic_step_and_writes_nothing(pipelines_dir):
    with pytest.raises(ValidationError, match="not supported in batch/pipeline"):
        pipeline_create(
            "comic-pipe",
            "desc",
            [{"action": "studio_create", "params": {"artifact_type": "comic"}}],
        )
    assert not (pipelines_dir / "comic-pipe.yaml").exists()


def test_studio_create_site_step_rejected_before_api_call(mock_client):
    from notebooklm_tools.services.pipeline import _execute_step

    with patch("notebooklm_tools.services.pipeline.studio_service") as mock_studio:
        with pytest.raises(ValidationError, match="not supported in batch/pipeline"):
            _execute_step(mock_client, "nb-1", "studio_create", {"artifact_type": "site"})
        mock_studio.create_artifact.assert_not_called()
    mock_client.create_site.assert_not_called()


def test_pipeline_create_rejects_site_step_and_writes_nothing(pipelines_dir):
    with pytest.raises(ValidationError, match="not supported in batch/pipeline"):
        pipeline_create(
            "site-pipe",
            "desc",
            [{"action": "studio_create", "params": {"artifact_type": "site"}}],
        )
    assert not (pipelines_dir / "pipelines" / "site-pipe.yaml").exists()


@pytest.mark.parametrize(
    "params",
    [
        {"artifact_type": "interactive_report"},
        {"artifact_type": "report", "report_format": "Interactive"},
        {"artifact_type": "report", "report_format": " interactive "},
        {"artifact_type": "audio", "audio_format": "immersive"},
        {"artifact_type": "audio", "audio_format": " IMMERSIVE "},
    ],
)
def test_guided_studio_types_rejected_in_pipeline(params, mock_client, pipelines_dir):
    from notebooklm_tools.services.pipeline import _execute_step

    with pytest.raises(ValidationError, match="not supported in batch/pipeline"):
        pipeline_create("guided-pipe", "desc", [{"action": "studio_create", "params": params}])
    assert not (pipelines_dir / "pipelines" / "guided-pipe.yaml").exists()

    with patch("notebooklm_tools.services.pipeline.studio_service") as mock_studio:
        with pytest.raises(ValidationError, match="not supported in batch/pipeline"):
            _execute_step(mock_client, "nb-1", "studio_create", params)
        mock_studio.create_artifact.assert_not_called()


def test_execute_step_rejects_notebook_delete(mock_client):
    from notebooklm_tools.services.pipeline import _execute_step

    with patch("notebooklm_tools.services.pipeline.notebooks_service") as mock_notebooks:
        with pytest.raises(ValidationError, match="notebook_delete is not supported"):
            _execute_step(mock_client, "nb-1", "notebook_delete", {})
        mock_notebooks.delete_notebook.assert_not_called()
