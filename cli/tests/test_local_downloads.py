"""`realms local` asks GitHub again when it is busy, and at once gives up on what another try cannot change."""
import io
import urllib.error

import pytest

from realms.cli.commands import local

URL = "https://raw.githubusercontent.com/o/r/v1/core-extensions.json"


def http(code):
    return urllib.error.HTTPError(URL, code, "Backend.max_conn reached", {}, None)


@pytest.fixture
def github(monkeypatch):
    replies, waits = [], []

    def urlopen(req, timeout):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply)

    monkeypatch.setattr(local.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(local.time, "sleep", waits.append)
    return replies, waits


def test_a_busy_github_is_asked_again(github):
    replies, waits = github
    replies += [http(503), urllib.error.URLError("Connection refused"), b"ok"]
    assert local._github_get(URL) == b"ok" and waits == [5, 20]


@pytest.mark.parametrize("errors, waited", [([http(404)], []), ([http(503)] * 3, [5, 20])])
def test_a_missing_file_fails_at_once_and_a_github_that_stays_busy_at_the_third_try(github, errors, waited):
    replies, waits = github
    replies += errors
    with pytest.raises(urllib.error.HTTPError):
        local._github_get(URL)
    assert waits == waited and not replies


def test_the_latest_release_and_the_files_of_a_release_are_asked_for_again_too(github, tmp_path):
    replies, waits = github
    replies += [http(502), b'{"tag_name": "v1"}', http(502), b"wasm"]
    assert local.latest_release_tag("o/r") == "v1"
    assert local._download(URL, tmp_path / "a" / "b.wasm").read_bytes() == b"wasm" and waits == [5, 5]
