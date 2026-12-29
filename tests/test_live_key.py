"""The Gemini key: saved encrypted, found in the right order, checked with Google."""

import pytest
import requests

from winaloftlive.live import key as keys

KEY = "AQ.test-key-0123456789-abcdef"


@pytest.fixture(autouse=True)
def no_key_around(monkeypatch):
    monkeypatch.delenv("GEMINI_KEY", raising=False)


def test_a_saved_key_is_encrypted_and_comes_back(tmp_path):
    path = tmp_path / "new" / "key.bin"
    keys.save_key(KEY, path)
    assert KEY.encode() not in path.read_bytes()
    assert keys.load_key(path, tmp_path / ".env") == KEY


def test_a_damaged_key_counts_as_none(tmp_path):
    path = tmp_path / "key.bin"
    path.write_bytes(b"not encrypted by Windows")
    assert keys.load_key(path, tmp_path / ".env") == ""


def test_the_key_the_user_pasted_wins(tmp_path, monkeypatch):
    path, env_file = tmp_path / "key.bin", tmp_path / ".env"
    env_file.write_text("\ufeff# note\nGEMINI_KEY = \"from-file=1\"\n", encoding="utf-8")
    assert keys.load_key(path, env_file) == "from-file=1"
    monkeypatch.setenv("GEMINI_KEY", "from-environment")
    assert keys.load_key(path, env_file) == "from-environment"
    keys.save_key(KEY, path)
    assert keys.load_key(path, env_file) == KEY


def test_the_packaged_app_reads_no_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_KEY=abc", encoding="utf-8")
    monkeypatch.setattr(keys.sys, "frozen", True, raising=False)
    assert keys.load_key(tmp_path / "key.bin", env_file) == ""


@pytest.mark.parametrize("text", ["", "OTHER=x", "GEMINI_KEY=", "GEMINI_KEY=your-key-here"])
def test_an_env_file_without_a_key(text):
    assert keys.parse_key(text) == ""


@pytest.mark.parametrize("text", [KEY, f"  {KEY}\r\n", f'"{KEY}"', f"GEMINI_KEY={KEY}\n"])
def test_what_people_paste(text):
    assert keys.clean_key(text) == KEY


@pytest.mark.parametrize("bad", ["short", "k" * 30 + "é", "k" * 30 + "\x07"])
def test_no_request_for_something_that_is_no_key(monkeypatch, bad):
    monkeypatch.setattr(keys.requests, "get", lambda *a, **k: pytest.fail("asked Google"))
    assert "does not look like" in keys.check_key(bad, "model")


@pytest.mark.parametrize(
    ("status", "words"),
    [(200, ""), (400, "did not accept"), (403, "blocked"), (404, "model-x"), (503, "503")],
)
def test_what_google_says(monkeypatch, status, words):
    def get(url, headers, **_):
        assert KEY not in url and headers == {"x-goog-api-key": KEY}
        response = requests.Response()
        response.status_code = status
        return response

    monkeypatch.setattr(keys.requests, "get", get)
    problem = keys.check_key(KEY, "model-x")
    assert words in problem and bool(problem) == (status != 200)


def test_no_internet(monkeypatch):
    def get(*_, **__):
        raise requests.ConnectionError(KEY)

    monkeypatch.setattr(keys.requests, "get", get)
    assert "internet" in keys.check_key(KEY, "m")
