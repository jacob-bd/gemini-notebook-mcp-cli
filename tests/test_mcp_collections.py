"""Collection tools must accept the null defaults they advertise."""

from unittest.mock import MagicMock

import pytest
from fastmcp import FastMCP

from notebooklm_tools.mcp.tools import collections


@pytest.fixture
def client(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(collections, "get_client", lambda: client)
    return client


async def test_collection_create_accepts_null_notebook_ids(client):
    client.create_collection.return_value = {"id": "col-1", "name": "Reading"}
    mcp = FastMCP("test")
    mcp.tool()(collections.collection_create)

    result = await mcp.call_tool("collection_create", {"name": "Reading", "notebook_ids": None})

    assert result.structured_content["status"] == "success"


@pytest.mark.parametrize(
    ("name", "notebook_ids"),
    [("Renamed", None), (None, ["nb-1"])],
)
async def test_collection_edit_accepts_null_for_unchanged_field(client, name, notebook_ids):
    client.edit_collection.return_value = True
    mcp = FastMCP("test")
    mcp.tool()(collections.collection_edit)

    result = await mcp.call_tool(
        "collection_edit",
        {"collection_id": "col-1", "name": name, "notebook_ids": notebook_ids},
    )

    assert result.structured_content["status"] == "success"
    client.edit_collection.assert_called_once_with("col-1", name, notebook_ids)
