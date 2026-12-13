from unittest.mock import patch

import pytest

from notebooklm_tools.core.auth import AuthManager
from notebooklm_tools.core.credential_store import CredentialStore
from notebooklm_tools.mcp.tools.server import server_info
from notebooklm_tools.services.auth_storage import set_storage_mode
from notebooklm_tools.utils import config as cfg


@pytest.fixture(autouse=True)
def setup_env(tmp_path, monkeypatch, fake_credential_store):
    monkeypatch.setenv("NOTEBOOKLM_MCP_CLI_PATH", str(tmp_path / "storage"))
    for var in ("NLM_PROFILE", "NOTEBOOKLM_COOKIES", "NLM_AUTH_STORAGE"):
        monkeypatch.delenv(var, raising=False)
    cfg.set_session_profile(None)
    AuthManager("default").save_profile(cookies={"SID": "d"}, email="d@example.com")
    AuthManager("work").save_profile(cookies={"SID": "w"}, email="w@example.com")
    set_storage_mode(mode="protected", profile_name="work")
    yield
    cfg.set_session_profile(None)


def _info():
    with (
        patch("notebooklm_tools.mcp.tools.server._get_latest_pypi_version", return_value=None),
        patch("notebooklm_tools.mcp.tools.server._check_auth_status", return_value="configured"),
    ):
        return server_info()


def test_server_info_lists_profiles_with_modes_and_active():
    info = _info()
    rows = {p["name"]: p for p in info["profiles"]}
    assert rows["work"]["storage_mode"] == "protected"
    assert rows["default"]["email"] == "d@example.com"
    assert rows["default"]["has_conflict"] is False
    assert info["active_profile"]["profile"] == "default"


def test_server_info_profile_section_never_touches_keystore(monkeypatch):
    def no_keystore(*a, **k):
        raise AssertionError("keystore touched")

    for meth in ("read_credentials", "is_available", "write_credentials"):
        monkeypatch.setattr(CredentialStore, meth, no_keystore)
    assert _info()["status"] == "success"


def test_server_info_has_no_secrets():
    assert "SID" not in repr(_info()["profiles"])


def test_server_info_and_instructions_expose_skill_version_check():
    from notebooklm_tools import __version__
    from notebooklm_tools.mcp.server import mcp

    info = _info()
    assert info["recommended_skill_version"] == __version__
    assert mcp.instructions is not None
    assert __version__ in mcp.instructions
    assert "nlm skill package" in mcp.instructions


def test_multi_profile_create_tools_include_active_profile():
    from notebooklm_tools.mcp.tools._utils import maybe_attach_active_profile_note

    create_res = {"status": "success", "notebook_id": "nb-1"}
    maybe_attach_active_profile_note(create_res, "notebook_create")
    assert create_res["active_profile"] == "default"
    assert "active_profile_note" not in create_res

    studio_res = {"status": "success", "artifact_id": "art-1"}
    maybe_attach_active_profile_note(studio_res, "studio_create")
    assert studio_res["active_profile"] == "default"

    read_res = {"status": "success", "notebooks": []}
    maybe_attach_active_profile_note(read_res, "notebook_list")
    assert "active_profile" not in read_res
