"""Regression tests for NotebookLM base-URL host resolution (issue #269).

Google is rolling out a rebrand of NotebookLM to "Gemini Notebook" at
notebook.google.com. Accounts migrated to the new host need:

1. `get_base_url()` to accept notebook.google.com via NOTEBOOKLM_BASE_URL.
2. `get_base_url()` to prefer a persisted per-profile `base_host` (the host
   the browser was last signed in on) over the hardcoded default, without
   overriding an explicit NOTEBOOKLM_BASE_URL.
3. BaseClient (and NotebookLMClient) to route requests to that host when
   constructed with `base_host=...`.
"""

import pytest

from notebooklm_tools.utils.config import _ALLOWED_BASE_HOSTS, get_base_url, get_notebook_url


class TestGetBaseUrlPrecedence:
    def test_default_when_nothing_set(self, monkeypatch):
        monkeypatch.delenv("NOTEBOOKLM_BASE_URL", raising=False)
        assert get_base_url() == "https://notebooklm.google.com"

    def test_profile_host_used_when_no_env_override(self, monkeypatch):
        monkeypatch.delenv("NOTEBOOKLM_BASE_URL", raising=False)
        assert get_base_url("notebook.google.com") == "https://notebook.google.com"

    def test_notebook_url_uses_profile_host(self, monkeypatch):
        monkeypatch.delenv("NOTEBOOKLM_BASE_URL", raising=False)
        assert get_notebook_url("nb-1", profile_host="notebook.google.com") == (
            "https://notebook.google.com/notebook/nb-1"
        )

    def test_env_override_wins_over_profile_host(self, monkeypatch):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://notebooklm.cloud.google.com")
        assert get_base_url("notebook.google.com") == "https://notebooklm.cloud.google.com"

    def test_unknown_profile_host_falls_back_to_default(self, monkeypatch):
        monkeypatch.delenv("NOTEBOOKLM_BASE_URL", raising=False)
        assert get_base_url("evil.example.com") == "https://notebooklm.google.com"

    def test_empty_profile_host_falls_back_to_default(self, monkeypatch):
        monkeypatch.delenv("NOTEBOOKLM_BASE_URL", raising=False)
        assert get_base_url("") == "https://notebooklm.google.com"
        assert get_base_url(None) == "https://notebooklm.google.com"

    def test_env_override_accepts_new_rebrand_host(self, monkeypatch):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://notebook.google.com")
        assert get_base_url() == "https://notebook.google.com"

    def test_env_override_rejects_unknown_host(self, monkeypatch):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://evil.example.com")
        with pytest.raises(ValueError, match="must use https and one of"):
            get_base_url()

    def test_allowed_hosts_include_rebrand_host(self):
        assert "notebook.google.com" in _ALLOWED_BASE_HOSTS
        assert "notebooklm.google.com" in _ALLOWED_BASE_HOSTS

    @pytest.mark.parametrize(
        "bad_url",
        [
            "https://user:secret@notebooklm.google.com",
            "https://user@notebooklm.google.com",
        ],
    )
    def test_env_override_rejects_userinfo(self, monkeypatch, bad_url):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", bad_url)
        with pytest.raises(ValueError):
            get_base_url()

    def test_env_override_rejects_non_443_port(self, monkeypatch):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://notebooklm.google.com:8443")
        with pytest.raises(ValueError):
            get_base_url()

    def test_env_override_accepts_default_443_port(self, monkeypatch):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://notebooklm.google.com:443")
        assert get_base_url() == "https://notebooklm.google.com"

    @pytest.mark.parametrize(
        "bad_url",
        [
            "https://notebooklm.google.com/extra",
            "https://notebooklm.google.com?a=1",
            "https://notebooklm.google.com#frag",
        ],
    )
    def test_env_override_rejects_extra_uri_components(self, monkeypatch, bad_url):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", bad_url)
        with pytest.raises(ValueError):
            get_base_url()

    def test_env_override_accepts_trailing_slash(self, monkeypatch):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://notebooklm.google.com/")
        assert get_base_url() == "https://notebooklm.google.com"

    def test_env_override_normalizes_uppercase_hostname(self, monkeypatch):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://NOTEBOOKLM.GOOGLE.COM")
        assert get_base_url() == "https://notebooklm.google.com"


class TestBaseClientHostRouting:
    def test_client_uses_base_host_for_urls(self, monkeypatch):
        from notebooklm_tools.core.client import NotebookLMClient

        monkeypatch.delenv("NOTEBOOKLM_BASE_URL", raising=False)
        client = NotebookLMClient(
            cookies={"SID": "x"}, csrf_token="csrf", base_host="notebook.google.com"
        )
        try:
            assert client._get_base_url() == "https://notebook.google.com"
            assert client._get_batchexecute_url() == (
                "https://notebook.google.com/_/LabsTailwindUi/data/batchexecute"
            )
            assert client._get_upload_url() == "https://notebook.google.com/upload/_/"
        finally:
            client.close()

    def test_client_defaults_to_notebooklm_host(self, monkeypatch):
        from notebooklm_tools.core.client import NotebookLMClient

        monkeypatch.delenv("NOTEBOOKLM_BASE_URL", raising=False)
        client = NotebookLMClient(cookies={"SID": "x"}, csrf_token="csrf")
        try:
            assert client._get_base_url() == "https://notebooklm.google.com"
        finally:
            client.close()

    def test_client_env_override_wins_over_base_host(self, monkeypatch):
        from notebooklm_tools.core.client import NotebookLMClient

        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://notebooklm.cloud.google.com")
        monkeypatch.setenv("NOTEBOOKLM_PROJECT_ID", "project-123")
        client = NotebookLMClient(
            cookies={"SID": "x"}, csrf_token="csrf", base_host="notebook.google.com"
        )
        try:
            assert client._get_base_url() == "https://notebooklm.cloud.google.com"
        finally:
            client.close()

    def test_client_enterprise_vertex_host_routing(self, monkeypatch):
        from notebooklm_tools.core.client import NotebookLMClient

        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://vertexaisearch.cloud.google.com")
        monkeypatch.setenv("NOTEBOOKLM_PROJECT_ID", "project-123")
        client = NotebookLMClient(cookies={"SID": "x"}, csrf_token="csrf")
        try:
            assert client._get_base_url() == "https://vertexaisearch.cloud.google.com"
            assert client._is_enterprise() is True
            assert client._get_batchexecute_url() == (
                "https://vertexaisearch.cloud.google.com/notebooklm/global/_/CloudNotebookLmUi/data/batchexecute"
            )
            assert client._get_upload_url() == (
                "https://vertexaisearch.cloud.google.com/notebooklm/global/upload/_/"
            )
            assert client._get_query_endpoint() == (
                "/notebooklm/global/_/CloudNotebookLmUi/data/google.cloud.notebooklm.v1main.NotebookService/GenerateFreeFormStreamed"
            )
        finally:
            client.close()

    def test_client_enterprise_location_routing(self, monkeypatch):
        from notebooklm_tools.core.client import NotebookLMClient

        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://notebooklm.cloud.google.com")
        monkeypatch.setenv("NOTEBOOKLM_LOCATION", "us")
        monkeypatch.setenv("NOTEBOOKLM_PROJECT_ID", "project-123")
        client = NotebookLMClient(cookies={"SID": "x"}, csrf_token="csrf")
        try:
            assert client._get_enterprise_location() == "us"
            assert client._get_batchexecute_url() == (
                "https://notebooklm.cloud.google.com/us/_/CloudNotebookLmUi/data/batchexecute"
            )
            assert client._get_upload_url() == ("https://notebooklm.cloud.google.com/us/upload/_/")
            assert client._get_query_endpoint() == (
                "/us/_/CloudNotebookLmUi/data/google.cloud.notebooklm.v1main.NotebookService/GenerateFreeFormStreamed"
            )
        finally:
            client.close()

    def test_client_enterprise_explicit_location(self, monkeypatch):
        from notebooklm_tools.core.client import NotebookLMClient

        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://vertexaisearch.cloud.google.com")
        client = NotebookLMClient(
            cookies={"SID": "x"}, csrf_token="csrf", location="eu", project_id="project-123"
        )
        try:
            assert client._get_enterprise_location() == "eu"
            assert client._get_batchexecute_url() == (
                "https://vertexaisearch.cloud.google.com/notebooklm/eu/_/CloudNotebookLmUi/data/batchexecute"
            )
            assert client._get_query_endpoint() == (
                "/notebooklm/eu/_/CloudNotebookLmUi/data/google.cloud.notebooklm.v1main.NotebookService/GenerateFreeFormStreamed"
            )
        finally:
            client.close()

    def test_enterprise_requires_project_id(self, monkeypatch):
        from notebooklm_tools.core.client import NotebookLMClient

        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://notebooklm.cloud.google.com")
        monkeypatch.delenv("NOTEBOOKLM_PROJECT_ID", raising=False)

        with pytest.raises(ValueError, match="NOTEBOOKLM_PROJECT_ID is required"):
            NotebookLMClient(cookies={"SID": "x"}, csrf_token="csrf")

    def test_enterprise_notebook_url_includes_location_and_project(self, monkeypatch):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", "https://notebook.cloud.google.com")
        monkeypatch.setenv("NOTEBOOKLM_LOCATION", "eu")
        monkeypatch.setenv("NOTEBOOKLM_PROJECT_ID", "project-123")

        assert get_notebook_url("nb/123") == (
            "https://notebook.cloud.google.com/eu/notebook/nb%2F123?project=project-123"
        )


@pytest.mark.parametrize("host", sorted(_ALLOWED_BASE_HOSTS))
def test_base_url_accepts_only_canonical_origins(monkeypatch, host):
    for suffix in ("", "/", ":443", ":443/"):
        monkeypatch.setenv("NOTEBOOKLM_BASE_URL", f"  HTTPS://{host.upper()}{suffix}  ")
        assert get_base_url() == f"https://{host}"


@pytest.mark.parametrize(
    "url",
    [
        "https://review-marker@notebook.google.com",
        "https://user:review-marker@notebook.google.com",
        "https://notebook.google.com?key=review-marker",
        "https://notebook.google.com/#review-marker",
        "https://notebook.google.com/review-marker",
        "https://notebook.google.com:review-marker",
        "https://review-marker.invalid",
        "https://notebook.google.com:",
        "https://notebook.google.com:443?",
        "https://notebook.google.com//",
        "https://notebook.\ngoogle.com",
    ],
)
def test_invalid_base_url_is_never_echoed(monkeypatch, url):
    import traceback

    monkeypatch.setenv("NOTEBOOKLM_BASE_URL", url)
    with pytest.raises(ValueError, match="NOTEBOOKLM_BASE_URL") as error:
        get_base_url()
    assert "review-marker" not in "".join(traceback.format_exception(error.value))
