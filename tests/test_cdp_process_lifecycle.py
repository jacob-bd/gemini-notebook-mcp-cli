"""Tests for Chrome subprocess pipe handling, startup diagnostics, and reaping."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from notebooklm_tools.utils import cdp


def test_launch_chrome_process_does_not_deadlock_on_large_output(tmp_path):
    """Chrome writing >64 KiB to stdout/stderr must not deadlock on unread pipes."""
    real_popen = subprocess.Popen
    child_code = (
        "import sys; "
        "sys.stdout.write('o' * 131072); sys.stdout.flush(); "
        "sys.stderr.write('e' * 131072); "
        "sys.stderr.write('\\nfinal startup error\\n'); sys.stderr.flush(); "
        "sys.exit(1)"
    )

    def fake_popen(_args, **kwargs):
        return real_popen(
            [sys.executable, "-c", child_code],
            stdout=kwargs.get("stdout"),
            stderr=kwargs.get("stderr"),
        )

    with (
        patch.object(cdp, "get_chrome_path", return_value="/fake/chrome"),
        patch.object(cdp, "_get_profile_dir_for_launch", return_value=tmp_path),
        patch.object(cdp.subprocess, "Popen", side_effect=fake_popen),
    ):
        proc = cdp.launch_chrome_process(port=9222, headless=True, profile_name="default")

    assert proc is not None
    try:
        assert proc.wait(timeout=3) == 1
        summary = cdp._summarize_browser_startup_failure(proc)
        assert summary == "Exit code 1: final startup error"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3)
        cdp._close_process_streams(proc)


def test_summarize_startup_failure_does_not_block_on_inherited_grandchild_stderr(tmp_path):
    """Startup-failure summary must return immediately even if a grandchild holds stderr open."""
    real_popen = subprocess.Popen
    child_code = (
        "import subprocess, sys; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(2.5)'], "
        "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=sys.stderr, close_fds=False); "
        "sys.stderr.write('handed off to existing Chrome\\n'); sys.stderr.flush(); "
        "sys.exit(1)"
    )

    def fake_popen(_args, **kwargs):
        return real_popen(
            [sys.executable, "-c", child_code],
            stdout=kwargs.get("stdout"),
            stderr=kwargs.get("stderr"),
        )

    with (
        patch.object(cdp, "get_chrome_path", return_value="/fake/chrome"),
        patch.object(cdp, "_get_profile_dir_for_launch", return_value=tmp_path),
        patch.object(cdp.subprocess, "Popen", side_effect=fake_popen),
    ):
        proc = cdp.launch_chrome_process(port=9222, headless=False, profile_name="default")

    assert proc is not None
    try:
        assert proc.wait(timeout=3) == 1
        t0 = time.monotonic()
        summary = cdp._summarize_browser_startup_failure(proc)
        elapsed = time.monotonic() - t0
        assert summary == "Exit code 1: handed off to existing Chrome"
        assert elapsed < 1.0, f"_summarize_browser_startup_failure blocked for {elapsed:.2f}s"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3)
        cdp._close_process_streams(proc)


def test_terminate_chrome_reaps_after_kill_and_closes_stderr_capture(monkeypatch):
    """terminate_chrome must reap after kill() and close attached stdio/stderr handles."""
    proc = MagicMock()
    proc.wait.side_effect = [
        subprocess.TimeoutExpired(cmd="chrome", timeout=5),
        subprocess.TimeoutExpired(cmd="chrome", timeout=5),
        0,
    ]
    proc._nlm_stderr_capture = MagicMock()
    capture = proc._nlm_stderr_capture
    monkeypatch.setattr(cdp, "_cached_ws_url", None)
    monkeypatch.setattr(cdp, "_chrome_port", None)
    assert cdp.terminate_chrome(proc, port=None) is True

    proc.kill.assert_called_once()
    assert proc.wait.call_count == 3
    capture.close.assert_called_once()
    proc.stderr.close.assert_called_once()
    assert proc._nlm_stderr_capture is None


def test_launch_chrome_process_does_not_start_a_reader_on_popen_error(tmp_path):
    with (
        patch.object(cdp, "get_chrome_path", return_value="/fake/chrome"),
        patch.object(cdp, "_get_profile_dir_for_launch", return_value=tmp_path),
        patch.object(cdp.subprocess, "Popen", side_effect=OSError("exec failed")),
        patch.object(cdp, "_ChromeStderrCapture") as capture,
    ):
        assert cdp.launch_chrome_process(port=9222, headless=True, profile_name="default") is None

    capture.assert_not_called()


def test_launch_chrome_keeps_bounded_stderr_without_a_temp_file(tmp_path):
    real_popen = subprocess.Popen
    child_code = (
        "import sys; "
        "sys.stderr.buffer.write(b'a' * 983040 + b'x' * 65536); "
        "sys.stderr.flush(); sys.exit(1)"
    )

    def fake_popen(_args, **kwargs):
        return real_popen([sys.executable, "-c", child_code], **kwargs)

    with (
        patch.object(cdp, "get_chrome_path", return_value="/fake/chrome"),
        patch.object(cdp, "_get_profile_dir_for_launch", return_value=tmp_path),
        patch.object(cdp.subprocess, "Popen", side_effect=fake_popen),
        patch.object(tempfile, "TemporaryFile", wraps=tempfile.TemporaryFile) as make_temp_file,
    ):
        proc = cdp.launch_chrome_process(headless=True)

    assert proc is not None
    try:
        assert proc.wait(timeout=3) == 1
        assert cdp._summarize_browser_startup_failure(proc) == "Exit code 1: " + "x" * 65536
        make_temp_file.assert_not_called()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3)
        cdp._close_process_streams(proc)


def test_stderr_capture_finishes_when_a_writer_never_stops(monkeypatch):
    reading = threading.Event()
    stop_writing = threading.Event()

    def read_forever(_fd):
        def read(size):
            reading.set()
            return b"" if stop_writing.is_set() else b"x" * size

        return read

    monkeypatch.setattr(cdp, "_stderr_pipe_reader", read_forever)
    with tempfile.TemporaryFile() as stream:
        capture = cdp._ChromeStderrCapture(stream)
        captured = []
        finish = threading.Thread(target=lambda: captured.append(capture.finish()))
        try:
            assert reading.wait(timeout=3)
            finish.start()
            finish.join(timeout=3)
            assert captured == [b"x" * 65536]
            assert stream.closed
        finally:
            stop_writing.set()
            capture.close()
            if finish.ident is not None:
                finish.join()


def test_windows_stderr_reader_reads_only_available_bytes():
    peek = MagicMock(side_effect=[(0, 0), (4, 0)])
    windows_modules = {
        "_winapi": SimpleNamespace(PeekNamedPipe=peek),
        "msvcrt": SimpleNamespace(get_osfhandle=lambda _fd: 123),
    }
    with (
        patch.object(cdp, "sys", SimpleNamespace(platform="win32")),
        patch.dict(sys.modules, windows_modules),
        patch.object(cdp.os, "read", return_value=b"line") as read,
    ):
        read_available = cdp._stderr_pipe_reader(7)
        assert read_available(8192) is None
        read.assert_not_called()
        assert read_available(8192) == b"line"
        read.assert_called_once_with(7, 4)


def test_windows_stderr_capture_closes_on_broken_pipe():
    peek = MagicMock(side_effect=[(4, 0), BrokenPipeError(109, "The pipe has been ended")])
    windows_modules = {
        "_winapi": SimpleNamespace(PeekNamedPipe=peek),
        "msvcrt": SimpleNamespace(get_osfhandle=lambda _fd: 123),
    }
    with (
        tempfile.TemporaryFile() as stream,
        patch.object(cdp, "sys", SimpleNamespace(platform="win32")),
        patch.dict(sys.modules, windows_modules),
        patch.object(cdp, "os", SimpleNamespace(read=lambda _fd, _size: b"line")),
    ):
        capture = cdp._ChromeStderrCapture(stream)
        try:
            capture._thread.join(timeout=3)
            assert stream.closed
            assert capture.finish() == b"line"
        finally:
            capture.close()
