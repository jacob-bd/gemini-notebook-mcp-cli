"""Tests for batch service — batch operations across notebooks."""

from unittest.mock import MagicMock, patch

import pytest

from notebooklm_tools.services.batch import (
    batch_add_source,
    batch_create,
    batch_delete,
    batch_query,
    batch_studio,
)
from notebooklm_tools.services.errors import ValidationError


@pytest.fixture
def mock_client():
    """Create a mock NotebookLMClient."""
    client = MagicMock()
    client.list_notebooks.return_value = [
        MagicMock(
            id="nb-001",
            title="AI Research",
            source_count=3,
            url="",
            ownership="owned",
            is_shared=False,
            is_owned=True,
            created_at=None,
            modified_at=None,
        ),
        MagicMock(
            id="nb-002",
            title="Dev Tools",
            source_count=2,
            url="",
            ownership="owned",
            is_shared=False,
            is_owned=True,
            created_at=None,
            modified_at=None,
        ),
    ]
    client.query.return_value = {"answer": "OK", "conversation_id": None, "sources_used": []}
    return client


class TestBatchQuery:
    def test_query_all(self, mock_client):
        result = batch_query(mock_client, "test", all_notebooks=True)
        assert result["operation"] == "batch_query"
        assert result["total"] == 2
        assert result["succeeded"] == 2

    def test_query_by_name(self, mock_client):
        result = batch_query(mock_client, "test", notebook_names=["AI Research"])
        assert result["total"] == 1

    def test_empty_query_raises(self, mock_client):
        with pytest.raises(ValidationError):
            batch_query(mock_client, "")

    def test_partial_failure(self, mock_client):
        call_count = [0]

        def side_effect(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] == 1:
                raise Exception("Failed")
            return {"answer": "OK", "conversation_id": None, "sources_used": []}

        mock_client.query.side_effect = side_effect
        result = batch_query(mock_client, "test", all_notebooks=True)
        assert result["succeeded"] == 1
        assert result["failed"] == 1


class TestBatchAddSource:
    def test_add_source_all(self, mock_client):
        with patch("notebooklm_tools.services.batch.sources_service") as mock_src:
            mock_src.add_source.return_value = {"source_id": "src-1", "message": "Added"}
            result = batch_add_source(mock_client, "https://example.com", all_notebooks=True)
            assert result["total"] == 2
            assert result["succeeded"] == 2

    def test_empty_url_raises(self, mock_client):
        with pytest.raises(ValidationError):
            batch_add_source(mock_client, "")


class TestBatchCreate:
    def test_create_multiple(self, mock_client):
        mock_nb = MagicMock()
        mock_nb.id = "new-1"
        mock_nb.title = "Project A"
        mock_nb.url = "https://notebooklm.google.com/notebook/new-1"
        mock_client.create_notebook.return_value = mock_nb

        result = batch_create(mock_client, ["Project A", "Project B"])
        assert result["total"] == 2
        assert result["operation"] == "batch_create"

    def test_empty_titles_raises(self, mock_client):
        with pytest.raises(ValidationError):
            batch_create(mock_client, [])


class TestBatchDelete:
    def test_delete_requires_confirm(self, mock_client):
        with pytest.raises(ValidationError):
            batch_delete(mock_client, notebook_names=["AI Research"], confirm=False)

    def test_delete_with_confirm(self, mock_client):
        mock_client.delete_notebook.return_value = True
        result = batch_delete(mock_client, notebook_names=["AI Research"], confirm=True)
        assert result["total"] == 1


class TestBatchStudio:
    def test_studio_requires_confirm(self, mock_client):
        with patch("notebooklm_tools.services.batch.studio_service") as mock_studio:
            with pytest.raises(ValidationError, match="confirm=True"):
                batch_studio(mock_client, "audio", all_notebooks=True, confirm=False)
            mock_studio.create_artifact.assert_not_called()
        mock_client.list_notebooks.assert_not_called()

    def test_studio_all(self, mock_client):
        with patch("notebooklm_tools.services.batch.studio_service") as mock_studio:
            mock_studio.create_artifact.return_value = {"artifact_id": "art-1"}
            result = batch_studio(mock_client, "audio", all_notebooks=True, confirm=True)
            assert result["total"] == 2
            assert result["operation"] == "batch_studio"

    def test_no_targets(self, mock_client):
        mock_client.list_notebooks.return_value = []
        result = batch_studio(mock_client, "audio", all_notebooks=True, confirm=True)
        assert result["total"] == 0


@pytest.mark.parametrize("blocked_type", ["comic", "site", "interactive_report"])
def test_studio_rejects_guided_types_before_any_api_call(mock_client, blocked_type):
    with patch("notebooklm_tools.services.batch.studio_service") as mock_studio:
        with pytest.raises(ValidationError, match="not supported in batch/pipeline"):
            batch_studio(mock_client, blocked_type, all_notebooks=True, confirm=False)
        mock_studio.create_artifact.assert_not_called()
    mock_client.list_notebooks.assert_not_called()


def test_mcp_batch_studio_requires_confirm_without_client():
    from notebooklm_tools.mcp.tools import batch as batch_tool

    with patch("notebooklm_tools.mcp.tools.batch.get_client") as mock_get_client:
        out = batch_tool(action="studio", artifact_type="audio", notebook_names="nb-1")
    assert out["status"] == "confirmation_required"
    assert out["action"] == "studio"
    assert out["artifact_type"] == "audio"
    mock_get_client.assert_not_called()


@pytest.mark.parametrize("blocked_type", ["comic", "site", "interactive_report"])
def test_mcp_batch_studio_rejects_guided_types_before_confirm(blocked_type):
    from notebooklm_tools.mcp.tools import batch as batch_tool

    with patch("notebooklm_tools.mcp.tools.batch.get_client") as mock_get_client:
        out = batch_tool(action="studio", artifact_type=blocked_type, notebook_names="nb-1")
    assert out["status"] == "error"
    assert "not supported in batch/pipeline" in out["error"]
    mock_get_client.assert_not_called()


def test_mcp_batch_studio_with_confirm_executes():
    from notebooklm_tools.mcp.tools import batch as batch_tool

    fake_client = MagicMock()
    with (
        patch("notebooklm_tools.mcp.tools.batch.get_client", return_value=fake_client),
        patch(
            "notebooklm_tools.services.batch.batch_studio",
            return_value={
                "operation": "batch_studio",
                "items": [],
                "total": 0,
                "succeeded": 0,
                "failed": 0,
            },
        ) as mock_batch_studio,
    ):
        out = batch_tool(
            action="studio", artifact_type="audio", notebook_names="nb-1", confirm=True
        )
    assert out["status"] == "success"
    mock_batch_studio.assert_called_once_with(
        fake_client, "audio", ["nb-1"], None, False, confirm=True
    )
