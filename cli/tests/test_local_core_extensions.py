"""Which core extensions `realms local start` publishes for a release tag.

0.8.0 deleted the realm backend's core/core_extensions.py, which the CLI kept reading, so `realms local start`
failed with HTTP 404 on every release from v0.8.0 to v0.8.3-rc3. The list now comes from the release's
core-extensions.json; a tag before 0.8.0 still has only the Python file.
"""

import io
import json
import urllib.error
from unittest.mock import patch

import pytest
import typer

from realms.cli.commands import local

RAW = f"https://raw.githubusercontent.com/{local.REALMS_REPO}/v9.9.9/"


def _not_found(url):
    return urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))


def _serve(files):
    """A _github_get that answers from ``files`` (url -> bytes) and 404s the rest, recording each url."""
    asked = []

    def get(url):
        asked.append(url)
        if url in files:
            return files[url]
        raise _not_found(url)

    return get, asked


def test_reads_core_extensions_json_at_the_tag():
    listed = {"$comment": "…", "core_extensions": ["voting", "admin_dashboard", "vault"]}
    get, asked = _serve({RAW + "core-extensions.json": json.dumps(listed).encode()})
    with patch.object(local, "_github_get", get):
        assert local.core_extension_ids("v9.9.9") == ["admin_dashboard", "vault", "voting"]
    assert asked == [RAW + "core-extensions.json"]


def test_a_tag_before_0_8_falls_back_to_core_extensions_py():
    source = b'CORE_EXTENSION_IDS = frozenset({"voting", "member_dashboard"})\n'
    get, asked = _serve({RAW + "src/realm_backend/core/core_extensions.py": source})
    with patch.object(local, "_github_get", get):
        assert local.core_extension_ids("v9.9.9") == ["member_dashboard", "voting"]
    assert asked == [RAW + "core-extensions.json", RAW + "src/realm_backend/core/core_extensions.py"]


@pytest.mark.parametrize("body", [{}, {"core_extensions": []}, {"core_extensions": "voting"}, {"core_extensions": [1]}])
def test_a_json_without_a_list_of_names_is_an_error_not_a_fallback(body):
    get, asked = _serve({RAW + "core-extensions.json": json.dumps(body).encode()})
    with patch.object(local, "_github_get", get), pytest.raises(typer.Exit):
        local.core_extension_ids("v9.9.9")
    assert asked == [RAW + "core-extensions.json"]


def test_another_http_error_is_not_taken_for_a_missing_file():
    def get(url):
        raise urllib.error.HTTPError(url, 503, "Service Unavailable", {}, io.BytesIO(b""))

    with patch.object(local, "_github_get", get), pytest.raises(urllib.error.HTTPError):
        local.core_extension_ids("v9.9.9")
