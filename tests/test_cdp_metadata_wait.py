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
