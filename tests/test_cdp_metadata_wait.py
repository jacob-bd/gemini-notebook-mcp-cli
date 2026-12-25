import pytest

from notebooklm_tools.utils import cdp

AUTHENTICATED_COOKIES = [
    {"name": name, "value": "signed-in", "domain": ".google.com", "path": "/"}
    for name in ("SID", "HSID", "SSID", "APISID", "SAPISID")
]

PARTIAL_HTML = '{"FdrFJe":"456","SNlM0e":"real-csrf"}'
FULL_HTML = (
    '{"FdrFJe":"456","SNlM0e":"real-csrf",'
    '"cfb2h":"boq_labs-tailwind-frontend_20261224",'
    '"oPEP7c":"user@example.com"}'
)


@pytest.fixture
def streamed_browser(monkeypatch):
    state = {"elapsed": 0.0, "html_calls": 0, "sleeps": 0}
    monkeypatch.setattr(cdp.time, "time", lambda: state["elapsed"])

    def fake_sleep(seconds: float) -> None:
        state["elapsed"] += seconds
        state["sleeps"] += 1

    monkeypatch.setattr(cdp.time, "sleep", fake_sleep)
    monkeypatch.setattr(
        cdp,
        "find_or_create_notebooklm_page_by_cdp_url",
        lambda url: {"url": "https://notebook.google.com/", "webSocketDebuggerUrl": "ws://page"},
    )
    monkeypatch.setattr(cdp, "get_current_url", lambda ws: "https://notebook.google.com/")
    monkeypatch.setattr(cdp, "get_page_cookies", lambda ws: AUTHENTICATED_COOKIES)
    return state


def test_waits_for_streamed_email_and_build_label(streamed_browser, monkeypatch):
    def fake_html(ws: str) -> str:
        streamed_browser["html_calls"] += 1
        return PARTIAL_HTML if streamed_browser["html_calls"] == 1 else FULL_HTML

    monkeypatch.setattr(cdp, "get_page_html", fake_html)
    monkeypatch.setattr(cdp, "get_page_ready_state", lambda ws: "loading")

    result = cdp.extract_cookies_from_page("http://127.0.0.1:9223", login_timeout=15)

    assert streamed_browser["html_calls"] == 2
    assert result["csrf_token"] == "real-csrf"
    assert result["session_id"] == "456"
    assert result["email"] == "user@example.com"
    assert result["build_label"] == "boq_labs-tailwind-frontend_20261224"


def test_breaks_immediately_when_page_complete_without_email(streamed_browser, monkeypatch):
    monkeypatch.setattr(cdp, "get_page_html", lambda ws: PARTIAL_HTML)
    monkeypatch.setattr(cdp, "get_page_ready_state", lambda ws: "complete")

    result = cdp.extract_cookies_from_page("http://127.0.0.1:9223", login_timeout=30)

    assert streamed_browser["sleeps"] == 0
    assert result["csrf_token"] == "real-csrf"
    assert result["email"] == ""
    assert result["build_label"] == ""


def test_noninteractive_mode_returns_partial_snapshot_without_waiting(
    streamed_browser, monkeypatch
):
    monkeypatch.setattr(cdp, "get_page_html", lambda ws: PARTIAL_HTML)
    monkeypatch.setattr(cdp, "get_page_ready_state", lambda ws: "loading")

    result = cdp.extract_cookies_from_page(
        "http://127.0.0.1:9223", wait_for_login=False, login_timeout=30
    )

    assert streamed_browser["sleeps"] == 0
    assert result["csrf_token"] == "real-csrf"
    assert result["session_id"] == "456"


def test_rereads_html_when_page_completes_mid_poll(streamed_browser, monkeypatch):
    def fake_html(ws: str) -> str:
        streamed_browser["html_calls"] += 1
        return PARTIAL_HTML if streamed_browser["html_calls"] == 1 else FULL_HTML

    monkeypatch.setattr(cdp, "get_page_html", fake_html)
    monkeypatch.setattr(cdp, "get_page_ready_state", lambda ws: "complete")

    result = cdp.extract_cookies_from_page("http://127.0.0.1:9223", login_timeout=30)

    assert streamed_browser["sleeps"] == 0
    assert streamed_browser["html_calls"] == 2
    assert result["csrf_token"] == "real-csrf"
    assert result["email"] == "user@example.com"
    assert result["build_label"] == "boq_labs-tailwind-frontend_20261224"


def test_complete_reread_keeps_valid_snapshot_if_final_html_loses_csrf(
    streamed_browser, monkeypatch
):
    def fake_html(ws: str) -> str:
        streamed_browser["html_calls"] += 1
        return PARTIAL_HTML if streamed_browser["html_calls"] == 1 else "<html></html>"

    monkeypatch.setattr(cdp, "get_page_html", fake_html)
    monkeypatch.setattr(cdp, "get_page_ready_state", lambda ws: "complete")

    result = cdp.extract_cookies_from_page("http://127.0.0.1:9223", login_timeout=30)

    assert streamed_browser["sleeps"] == 0
    assert result["csrf_token"] == "real-csrf"
    assert result["session_id"] == "456"


def test_grace_period_expires_and_returns_partial_snapshot(streamed_browser, monkeypatch):
    monkeypatch.setattr(cdp, "get_page_html", lambda ws: PARTIAL_HTML)
    monkeypatch.setattr(cdp, "get_page_ready_state", lambda ws: "loading")

    result = cdp.extract_cookies_from_page("http://127.0.0.1:9223", login_timeout=300)

    assert streamed_browser["elapsed"] == cdp._METADATA_GRACE_SECONDS
    assert result["csrf_token"] == "real-csrf"
    assert result["session_id"] == "456"
    assert result["email"] == ""
    assert result["build_label"] == ""


def test_grace_period_still_applies_when_cdp_fails_after_auth(streamed_browser, monkeypatch):
    def fake_url(ws: str) -> str:
        if streamed_browser["elapsed"] > 0:
            raise RuntimeError("browser closed")
        return "https://notebook.google.com/"

    def failing_ready_state(ws: str) -> str:
        raise RuntimeError("Runtime.evaluate failed")

    monkeypatch.setattr(cdp, "get_current_url", fake_url)
    monkeypatch.setattr(cdp, "get_page_html", lambda ws: PARTIAL_HTML)
    monkeypatch.setattr(cdp, "get_page_ready_state", failing_ready_state)

    result = cdp.extract_cookies_from_page("http://127.0.0.1:9223", login_timeout=300)

    assert streamed_browser["elapsed"] == cdp._METADATA_GRACE_SECONDS
    assert result["csrf_token"] == "real-csrf"
    assert result["session_id"] == "456"


def test_login_timeout_returns_saved_snapshot_before_grace_period_ends(
    streamed_browser, monkeypatch
):
    ready_state_calls = 0

    def fake_ready_state(ws: str) -> str:
        nonlocal ready_state_calls
        ready_state_calls += 1
        return "loading"

    monkeypatch.setattr(
        cdp,
        "get_page_html",
        lambda ws: PARTIAL_HTML if streamed_browser["elapsed"] >= 11.0 else "<html></html>",
    )
    monkeypatch.setattr(cdp, "get_page_ready_state", fake_ready_state)

    result = cdp.extract_cookies_from_page("http://127.0.0.1:9223", login_timeout=12)

    assert streamed_browser["elapsed"] == 12.0
    assert ready_state_calls == 2  # Called at t=11.0 and t=11.5, skipped at t=12.0 timeout
    assert result["csrf_token"] == "real-csrf"
    assert result["session_id"] == "456"


def test_complete_reread_rejects_redirect_to_non_notebooklm_host(streamed_browser, monkeypatch):
    url_calls = 0

    def fake_url(ws: str) -> str:
        nonlocal url_calls
        url_calls += 1
        return "https://notebook.google.com/" if url_calls == 1 else "https://accounts.google.com/"

    def fake_html(ws: str) -> str:
        streamed_browser["html_calls"] += 1
        return (
            PARTIAL_HTML
            if streamed_browser["html_calls"] == 1
            else '{"SNlM0e":"accounts-csrf","oPEP7c":"other@example.com","cfb2h":"accounts-bl"}'
        )

    monkeypatch.setattr(cdp, "get_current_url", fake_url)
    monkeypatch.setattr(cdp, "get_page_html", fake_html)
    monkeypatch.setattr(cdp, "get_page_ready_state", lambda ws: "complete")

    result = cdp.extract_cookies_from_page("http://127.0.0.1:9223", login_timeout=30)

    assert streamed_browser["sleeps"] == 0
    assert url_calls == 2
    assert streamed_browser["html_calls"] == 1
    assert result["csrf_token"] == "real-csrf"
    assert result["base_host"] == "notebook.google.com"
    assert result["email"] == ""


@pytest.mark.parametrize(
    "half_html",
    [
        '{"FdrFJe":"456","SNlM0e":"real-csrf","oPEP7c":"user@example.com"}',
        '{"FdrFJe":"456","SNlM0e":"real-csrf","cfb2h":"boq_labs-tailwind-frontend_20261224"}',
    ],
)
def test_waits_when_only_one_metadata_field_has_arrived(streamed_browser, monkeypatch, half_html):
    def fake_html(ws: str) -> str:
        streamed_browser["html_calls"] += 1
        return half_html if streamed_browser["html_calls"] == 1 else FULL_HTML

    monkeypatch.setattr(cdp, "get_page_html", fake_html)
    monkeypatch.setattr(cdp, "get_page_ready_state", lambda ws: "loading")

    result = cdp.extract_cookies_from_page("http://127.0.0.1:9223", login_timeout=15)

    assert streamed_browser["html_calls"] == 2
    assert result["email"] == "user@example.com"
    assert result["build_label"] == "boq_labs-tailwind-frontend_20261224"


@pytest.mark.parametrize(
    ("raw_response", "expected"),
    [
        ({"result": {"value": "complete"}}, "complete"),
        ({"result": {"value": 123}}, ""),
        ({"result": None}, ""),
        ({}, ""),
    ],
)
def test_get_page_ready_state_handles_cdp_responses(monkeypatch, raw_response, expected):
    calls: list[tuple[str, float]] = []

    def fake_execute(ws_url, method, params=None, **kwargs):
        calls.append((method, kwargs["response_timeout"]))
        return {} if method == "Runtime.enable" else raw_response

    monkeypatch.setattr(cdp, "execute_cdp_command", fake_execute)

    assert cdp.get_page_ready_state("ws://page") == expected
    assert calls == [("Runtime.enable", 5.0), ("Runtime.evaluate", 5.0)]
