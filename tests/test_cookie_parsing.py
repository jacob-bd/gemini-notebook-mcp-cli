"""Tests for cookie parsing from files (Netscape format support)."""

import json
import os
import tempfile
from pathlib import Path

import pytest

from notebooklm_tools.core.exceptions import AuthenticationError
from notebooklm_tools.utils.browser import parse_cookies_from_file

# --- JSON format ---


def test_parse_json_dict():
    """JSON dict format: {"name": "value"}."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump({"SID": "abc123", "HSID": "def456"}, f)
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert result == {"SID": "abc123", "HSID": "def456"}
    finally:
        Path(path).unlink(missing_ok=True)


# --- Netscape format ---

SAMPLE_NETSCAPE = """# Netscape HTTP Cookie File
# https://curl.haxx.se/rfc/cookie_spec.html
# This is a generated file! Do not edit.

.google.com\tTRUE\t/\tFALSE\t1788094158\tSEARCH_SAMESITE\tCgQIo6AB
.google.com\tTRUE\t/\tTRUE\t1788094158\t__Secure-BUCKET\tCMID
.google.com\tTRUE\t/\tFALSE\t1812953356\tSID\tsid-value-123
.google.com\tTRUE\t/\tTRUE\t1812953356\tHSID\tA1SAks--UQ
.google.com\tTRUE\t/\tTRUE\t1812953356\tSSID\tAYOTqrMe
.google.com\tTRUE\t/\tFALSE\t1812953356\tAPISID\tapi-value-789
.google.com\tTRUE\t/\tTRUE\t1812953356\tSAPISID\tsapi-value-000
notebooklm.google.com\tFALSE\t/\tTRUE\t1814162423\tOSID\tosid-value-111
"""


def test_parse_netscape_format():
    """Netscape cookie file with tab-separated fields."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(SAMPLE_NETSCAPE)
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert result["SID"] == "sid-value-123"
        assert result["HSID"] == "A1SAks--UQ"
        assert result["SSID"] == "AYOTqrMe"
        assert result["APISID"] == "api-value-789"
        assert result["SAPISID"] == "sapi-value-000"
        assert result["OSID"] == "osid-value-111"
        assert result["SEARCH_SAMESITE"] == "CgQIo6AB"
        assert result["__Secure-BUCKET"] == "CMID"
        assert len(result) == 8
    finally:
        Path(path).unlink(missing_ok=True)


def test_netscape_passes_validation():
    """Netscape cookies should pass validate_notebooklm_cookies."""
    from notebooklm_tools.utils.browser import validate_notebooklm_cookies

    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(SAMPLE_NETSCAPE)
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert validate_notebooklm_cookies(result) is True
    finally:
        Path(path).unlink(missing_ok=True)


def test_netscape_skips_blank_and_comments():
    """Blank lines and comments starting with # are skipped."""
    content = """# Header comment
# Another comment

.google.com\tTRUE\t/\tTRUE\t1\tMYCOOKIE\tmyvalue

"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(content)
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert result == {"MYCOOKIE": "myvalue"}
    finally:
        Path(path).unlink(missing_ok=True)


def test_non_netscape_tab_content_ignored():
    """Content with tabs but not 7+ fields per line falls through."""
    content = "just\ta\tfew\tfields\nnot\tenough"
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(content)
        path = f.name
    try:
        with pytest.raises(AuthenticationError, match="Could not parse cookies"):
            parse_cookies_from_file(path)
    finally:
        Path(path).unlink(missing_ok=True)


# --- Cookie header format (existing, ensure not broken) ---


def test_parse_cookie_header():
    """Standard Cookie header format."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write("Cookie: SID=abc; HSID=def; SSID=ghi")
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert result == {"SID": "abc", "HSID": "def", "SSID": "ghi"}
    finally:
        Path(path).unlink(missing_ok=True)


def test_parse_name_value_pairs():
    """Plain name=value pairs separated by semicolons."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write("SID=abc; HSID=def; SSID=ghi")
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert result == {"SID": "abc", "HSID": "def", "SSID": "ghi"}
    finally:
        Path(path).unlink(missing_ok=True)


def test_file_not_found():
    """Missing file raises AuthenticationError."""
    with pytest.raises(AuthenticationError, match="Cookie file not found"):
        parse_cookies_from_file("/tmp/nonexistent_cookie_file_xyz.txt")


# --- Edge cases for Netscape parser (HttpOnly, Empty Values, Values with Tabs) ---


def test_netscape_httponly_cookies():
    """Lines starting with '#HttpOnly_' should be parsed, not skipped as comments."""
    content = (
        "#HttpOnly_.google.com\tTRUE\t/\tTRUE\t1812953356\t__Secure-1PSIDTS\tsecure-value-123\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(content)
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert result == {"__Secure-1PSIDTS": "secure-value-123"}
    finally:
        Path(path).unlink(missing_ok=True)


def test_netscape_mixed_httponly_and_regular():
    """Mix of regular lines and '#HttpOnly_' lines parses successfully."""
    content = (
        ".google.com\tTRUE\t/\tFALSE\t1812953356\tSID\tsid-value\n"
        "#HttpOnly_.google.com\tTRUE\t/\tTRUE\t1812953356\t__Secure-3PSIDTS\tsecure-value\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(content)
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert result == {"SID": "sid-value", "__Secure-3PSIDTS": "secure-value"}
    finally:
        Path(path).unlink(missing_ok=True)


def test_netscape_empty_value_cookie():
    """Cookies with empty values should be parsed with an empty string value."""
    content = ".google.com\tTRUE\t/\tFALSE\t1812953356\tEMPTY_COOKIE\t\n"
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(content)
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert result == {"EMPTY_COOKIE": ""}
    finally:
        Path(path).unlink(missing_ok=True)


def test_netscape_value_with_tabs():
    """Cookie values that contain tabs internally are joined and parsed fully."""
    content = ".google.com\tTRUE\t/\tFALSE\t1812953356\tTAB_COOKIE\tvalue\twith\ttabs\n"
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(content)
        path = f.name
    try:
        result = parse_cookies_from_file(path)
        assert result == {"TAB_COOKIE": "value\twith\ttabs"}
    finally:
        Path(path).unlink(missing_ok=True)


# --- Chrome "Copy as cURL" exports (issue #403) ---


def _parse_cookie_text(text: str) -> dict[str, str]:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        return parse_cookies_from_file(path)
    finally:
        Path(path).unlink(missing_ok=True)


def test_parse_curl_inline_cookie_flag():
    """Multiline Chrome export using -b 'name=value; ...' parses cleanly."""
    content = (
        "curl 'https://notebook.google.com/' \\\n"
        "  -b 'SID=fake-sid; HSID=fake-hsid' \\\n"
        "  -H 'accept: text/html'"
    )
    result = _parse_cookie_text(content)
    assert result == {"SID": "fake-sid", "HSID": "fake-hsid"}


def test_parse_curl_long_inline_cookie_flag():
    """The long --cookie form parses the same as -b."""
    content = "curl 'https://notebook.google.com/' --cookie 'SID=abc; HSID=def'"
    assert _parse_cookie_text(content) == {"SID": "abc", "HSID": "def"}


def test_parse_curl_cookie_flag_equals_form():
    """--cookie=value is a valid cURL form."""
    content = "curl 'https://notebook.google.com/' --cookie='SID=abc; HSID=def'"
    assert _parse_cookie_text(content) == {"SID": "abc", "HSID": "def"}


def test_parse_curl_cookie_file_reference_rejected():
    """-b pointing at a file must fail with an actionable error."""
    content = "curl 'https://notebook.google.com/' -b cookies.txt"
    with pytest.raises(AuthenticationError, match="cURL input"):
        _parse_cookie_text(content)


def test_malformed_cookie_name_rejected():
    """Unrecognized text must not become a garbage cookie key."""
    content = "some pasted text -H 'accept: text/html'"
    with pytest.raises(AuthenticationError, match="Could not parse cookies"):
        _parse_cookie_text(content)


def test_netscape_duplicate_name_prefers_google_domain(tmp_path):
    """The .google.com value wins over another Google-owned domain, as in flatten_cookies."""
    f = tmp_path / "cookies.txt"
    f.write_text(
        "# Netscape HTTP Cookie File\n"
        ".google.com\tTRUE\t/\tTRUE\t0\tSID\tgoogle-val\n"
        ".youtube.com\tTRUE\t/\tTRUE\t0\tSID\tyoutube-val\n",
        encoding="utf-8",
    )
    assert parse_cookies_from_file(f) == {"SID": "google-val"}


def test_json_list_duplicate_name_prefers_google_domain(tmp_path):
    f = tmp_path / "cookies.json"
    f.write_text(
        json.dumps(
            [
                {"name": "SID", "value": "google-val", "domain": ".google.com"},
                {"name": "SID", "value": "youtube-val", "domain": ".youtube.com"},
            ]
        ),
        encoding="utf-8",
    )
    assert parse_cookies_from_file(f) == {"SID": "google-val"}


def test_netscape_google_domain_wins_when_listed_last(tmp_path):
    """Order, #HttpOnly_ prefixes, domain case, and CRLF do not defeat the preference."""
    f = tmp_path / "cookies.txt"
    f.write_text(
        ".youtube.com\tTRUE\t/\tTRUE\t0\tSID\tyoutube-val\r\n"
        "#HttpOnly_.GOOGLE.COM\tTRUE\t/\tTRUE\t0\tSID\tgoogle-val\r\n",
        encoding="utf-8",
    )
    assert parse_cookies_from_file(f) == {"SID": "google-val"}


def test_json_list_google_domain_wins_when_listed_last(tmp_path):
    f = tmp_path / "cookies.json"
    f.write_text(
        json.dumps(
            [
                {"name": "SID", "value": "youtube-val", "domain": ".youtube.com"},
                {"name": "SID", "value": "google-val", "domain": ".google.com"},
            ]
        ),
        encoding="utf-8",
    )
    assert parse_cookies_from_file(f) == {"SID": "google-val"}


def test_non_google_duplicate_names_keep_last_value(tmp_path):
    """Without a .google.com value, the established last-wins rule is unchanged."""
    f = tmp_path / "cookies.txt"
    f.write_text(
        ".youtube.com\tTRUE\t/\tTRUE\t0\tSID\tfirst-val\n"
        ".google.com.vn\tTRUE\t/\tTRUE\t0\tSID\tsecond-val\n",
        encoding="utf-8",
    )
    assert parse_cookies_from_file(f) == {"SID": "second-val"}


# --- Cookie string files: comments and multiple lines ---


@pytest.mark.parametrize(
    "text",
    [
        "# my cookies\nSID=abc; HSID=def; SSID=ghi",
        "SID=abc; HSID=def; SSID=ghi\n# end of file",
        "SID=abc; HSID=def;\n  # note\nSSID=ghi",
        "SID=abc;\nHSID=def;\nSSID=ghi",
        "SID=abc\nHSID=def\nSSID=ghi",
        "# note\r\nCookie: SID=abc; HSID=def;\r\nSSID=ghi\r\n",
        "# Example: curl -b 'SID=sample; HSID=sample'\nSID=abc; HSID=def; SSID=ghi",
    ],
)
def test_cookie_string_file_skips_comments_and_reads_every_line(tmp_path, text):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_bytes(text.encode("utf-8"))
    assert parse_cookies_from_file(cookie_file) == {"SID": "abc", "HSID": "def", "SSID": "ghi"}


def test_cookie_string_file_keeps_hash_inside_a_value(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("SID=a#b; HSID=c", encoding="utf-8")
    assert parse_cookies_from_file(cookie_file) == {"SID": "a#b", "HSID": "c"}


@pytest.mark.parametrize(
    "cookie_argument", ["-b '#probe=abc; SID=def'", "-H 'Cookie: #probe=abc; SID=def'"]
)
def test_curl_file_keeps_hash_at_start_of_cookie_name(tmp_path, cookie_argument):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(f"curl https://example.invalid {cookie_argument}", encoding="utf-8")
    assert parse_cookies_from_file(cookie_file) == {"#probe": "abc", "SID": "def"}


def test_cookie_string_file_with_only_comments_is_rejected(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# nothing here\n", encoding="utf-8")
    with pytest.raises(AuthenticationError):
        parse_cookies_from_file(cookie_file)


def _windows_curl(argument: str) -> str:
    """Shape of Chrome's "Copy as cURL (cmd)" export, as DevTools writes it."""
    return (
        'curl ^"https://notebooklm.google.com/^" ^\n'
        '  -H ^"accept: text/html^" ^\n'
        f"  {argument} ^\n"
        '  -H ^"user-agent: Mozilla/5.0 ^(Windows NT 10.0^)^"'
    )


def test_parse_windows_curl_inline_cookie_flag(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(_windows_curl('-b ^"SID=abc; HSID=def^"'), encoding="utf-8")
    assert parse_cookies_from_file(cookie_file) == {"SID": "abc", "HSID": "def"}


def test_parse_windows_curl_cookie_header(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(_windows_curl('-H ^"cookie: SID=abc; HSID=def^"'), encoding="utf-8")
    assert parse_cookies_from_file(cookie_file) == {"SID": "abc", "HSID": "def"}


def test_parse_windows_curl_unescapes_percent_and_quote(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(
        _windows_curl('-b ^"SID=a^%^2Fb; HSID=x^"^"y^"'), encoding="utf-8", newline=""
    )
    assert parse_cookies_from_file(cookie_file) == {"SID": "a%2Fb", "HSID": 'x"y'}


def test_parse_double_quoted_curl_preserves_trailing_caret(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text('curl "https://example.org/" -b "SID=abc^"', encoding="utf-8")
    assert parse_cookies_from_file(cookie_file) == {"SID": "abc^"}


def test_windows_curl_cookie_file_keeps_actionable_hint(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(_windows_curl('-b ^"cookies.txt^"'), encoding="utf-8")
    with pytest.raises(AuthenticationError) as error:
        parse_cookies_from_file(cookie_file)
    assert "points at a cookie file" in error.value.hint


# --- Unreadable / unusual files ---


def test_directory_raises_authentication_error(tmp_path):
    """A directory path gives a clean error, not IsADirectoryError."""
    with pytest.raises(AuthenticationError, match="is a directory"):
        parse_cookies_from_file(tmp_path)


@pytest.mark.skipif(not Path("/dev/fd").is_dir(), reason="needs /dev/fd")
def test_pipe_path_is_read():
    """A pipe such as --file <(pbpaste) or /dev/stdin is read, not rejected."""
    read_fd, write_fd = os.pipe()
    try:
        os.write(write_fd, b"SID=1; HSID=2")
        os.close(write_fd)
        write_fd = None
        assert parse_cookies_from_file(f"/dev/fd/{read_fd}") == {"SID": "1", "HSID": "2"}
    finally:
        if write_fd is not None:
            os.close(write_fd)
        os.close(read_fd)


def test_binary_file_raises_authentication_error(tmp_path):
    """Non-UTF-8 content gives a clean error, not UnicodeDecodeError."""
    path = tmp_path / "bin.txt"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(AuthenticationError, match="not valid UTF-8"):
        parse_cookies_from_file(path)


def test_utf8_bom_cookie_header(tmp_path):
    """A UTF-8 BOM (e.g. from Notepad) does not corrupt the first name."""
    path = tmp_path / "cookies.txt"
    path.write_bytes(b"\xef\xbb\xbfSID=1; HSID=2")
    assert parse_cookies_from_file(path) == {"SID": "1", "HSID": "2"}


def test_utf8_bom_json(tmp_path):
    """A BOM before JSON content still parses."""
    path = tmp_path / "cookies.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"SID": "1"}).encode())
    assert parse_cookies_from_file(path) == {"SID": "1"}


def test_unreadable_file_raises_authentication_error(tmp_path, monkeypatch):
    """An OSError while reading gives a clean error, not a raw traceback."""
    path = tmp_path / "cookies.txt"
    path.write_text("SID=1")

    def deny(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_text", deny)
    with pytest.raises(AuthenticationError, match="Permission denied"):
        parse_cookies_from_file(path)
