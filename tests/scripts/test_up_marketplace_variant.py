"""scripts/up.sh builds the marketplace page's test variant on a local up only.

A release build of the page allows no localhost in its browser policy, so a local up needs the test variant; that
variant also has the test sign-in, so every other environment builds the release page, also when the shell that runs
up.sh exports MARKETPLACE_BUILD_VARIANT=test. The choice is one line of the script, run here as bash runs it; the build
line passes what it chose, and nothing else."""

import pathlib
import subprocess

import pytest

UP = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "up.sh"
TEXT = UP.read_text()


def choice_line():
    lines = [line.strip() for line in TEXT.splitlines() if "MARKETPLACE_VARIANT=test" in line]
    assert len(lines) == 1, lines
    return lines[0]


def variant(env, exported=None):
    """What the build of the marketplace page gets as MARKETPLACE_BUILD_VARIANT for ``env``."""
    script = f'ENV={env}\n{choice_line()}\nMARKETPLACE_BUILD_VARIANT="$MARKETPLACE_VARIANT" ' \
             'bash -c \'printf "%s" "$MARKETPLACE_BUILD_VARIANT"\''
    extra = {"MARKETPLACE_BUILD_VARIANT": exported} if exported is not None else {}
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True,
                          env={"PATH": "/usr/bin:/bin", **extra}).stdout


def test_a_local_up_builds_the_test_variant():
    assert variant("local") == "test"


@pytest.mark.parametrize("env", ["staging", "test", "demo", "production"])
@pytest.mark.parametrize("exported", [None, "test"])
def test_every_other_environment_builds_the_release_page_whatever_the_shell_exports(env, exported):
    assert variant(env, exported) == ""


def test_the_build_line_passes_the_choice_and_is_the_only_build_of_the_page():
    builds = [line for line in TEXT.splitlines() if "src/marketplace_frontend &&" in line and "npm run build" in line]
    assert builds == ['   (cd src/marketplace_frontend && MARKETPLACE_BUILD_VARIANT="$MARKETPLACE_VARIANT" npm run build '
                      '&& test -f dist/index.html))']
    assert TEXT.count("MARKETPLACE_BUILD_VARIANT=") == 2  # the build line and the words of its "say"
