"""An extension listing's screenshots are paths of files in its package, comma-separated, which the pages fetch from
the listing's registry namespace. Each one is a path the realm takes: no control character, no lone surrogate, and no
empty, '.' or '..' part."""

import pytest

from marketplace_backend.api import config as config_api
from marketplace_backend.api import extensions as ext_api

from .test_extensions import _create as create_extension

NOT_TAKEN = [
    "../voting/1.0.0/x.png",
    "shots/../../other/x.png",
    "/shots/a.png",
    "shots/",
    "shots//a.png",
    "./a.png",
    "shots/./a.png",
    "..",
    "shots/a\tb.png",
    "a.png\nb.png",
    "shots/a.png\r",
    "a\x00.png",
    "a\x1f.png",
    "a\x7f.png",
    "a\x85.png",
    "a\x9f.png",
    "a\ud800.png",
]

TAKEN = [
    "screenshots/01-overview.png",
    "shots/a b.png",
    "shots/été.png",
    "shots/\u202ea.png",
    "a..b.png",
    ".hidden.png",
]


@pytest.mark.parametrize("path", NOT_TAKEN)
def test_a_screenshot_path_is_one_the_realm_takes(as_caller, path):
    as_caller("dev-1")
    for screenshots in (path, f"screenshots/01-overview.png,{path}"):
        r = create_extension(screenshots=screenshots)
        assert r["success"] is False, screenshots
        assert "screenshots" in r["error"]
    assert ext_api.get_extension_details("voting")["success"] is False


def test_an_update_keeps_its_screenshots_when_a_path_is_refused(as_caller):
    as_caller("dev-1")
    assert create_extension(screenshots="shots/a.png")["success"] is True
    r = create_extension(screenshots="shots/a.png,../other/1.0.0/b.png")
    assert r["success"] is False
    assert ext_api.get_extension_details("voting")["extension"]["screenshots"] == "shots/a.png"


@pytest.mark.parametrize("screenshots", [
    "",
    "shots/a.png,shots/b.png",
    "screenshots/01-overview.png, screenshots/02-detail.png",
    "shots/a.png,",
    ",".join(TAKEN),
])
def test_package_paths_are_taken_as_screenshots(as_caller, screenshots):
    as_caller("dev-1")
    r = create_extension(screenshots=screenshots)
    assert r["success"] is True, r
    assert ext_api.get_extension_details("voting")["extension"]["screenshots"] == screenshots


@pytest.mark.parametrize("path", NOT_TAKEN + [""])
def test_file_path_refusal_names_the_field(path):
    assert "screenshots" in config_api.file_path_refusal("screenshots", path)


@pytest.mark.parametrize("path", TAKEN)
def test_file_path_refusal_takes_package_paths(path):
    assert config_api.file_path_refusal("screenshots", path) is None
