"""`realms local` asks GitHub again when it is busy, and at once gives up on what another try cannot change."""
import http.client
import io
import urllib.error

import pytest

from realms.cli.commands import local

URL = "https://raw.githubusercontent.com/o/r/v1/core-extensions.json"


def status(code):
    return urllib.error.HTTPError(URL, code, "Backend.max_conn reached", {}, None)


@pytest.fixture
def github(monkeypatch):
    replies, waits = [], []

    def urlopen(req, timeout):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply) if isinstance(reply, bytes) else reply

    monkeypatch.setattr(local.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(local.time, "sleep", waits.append)
    return replies, waits


class CutOff(io.BytesIO):
    def read(self, *_):
        raise http.client.IncompleteRead(b"o", 1)


@pytest.mark.parametrize("failure", [
    status(503), urllib.error.URLError("refused"), ConnectionResetError("dropped"), TimeoutError("silent"), CutOff()])
def test_a_github_that_is_busy_or_hangs_up_is_asked_again(github, failure):
    replies, waits = github
    replies += [failure, b"ok"]
    assert local._github_get(URL) == b"ok" and waits == [5]


@pytest.mark.parametrize("errors, waited", [([status(404)], []), ([status(503)] * 3, [5, 20])])
def test_a_missing_file_fails_at_once_and_a_github_that_stays_busy_at_the_third_try(github, errors, waited):
    replies, waits = github
    replies += errors
    with pytest.raises(urllib.error.HTTPError):
        local._github_get(URL)
    assert waits == waited and not replies


def test_the_latest_release_and_the_files_of_a_release_are_asked_for_again_too(github, tmp_path):
    replies, waits = github
    replies += [status(502), b'{"tag_name": "v1"}', status(502), b"wasm"]
    assert local.latest_release_tag("o/r") == "v1"
    assert local._download(URL, tmp_path / "a" / "b.wasm").read_bytes() == b"wasm" and waits == [5, 5]
