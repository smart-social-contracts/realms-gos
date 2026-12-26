"""release-verify.yml's PyPI job checks, just before it uploads, that the CLI files it is about to upload are the ones
the release's checksum file lists, with that file's signature by the release key checked again."""

import re
from pathlib import Path

VERIFY = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "release-verify.yml"


def pypi_steps():
    lines = VERIFY.read_text().splitlines()
    start = lines.index("  pypi:")
    end = next((i for i in range(start + 1, len(lines)) if re.fullmatch(r"  [\w-]+:\s*", lines[i])), len(lines))
    found, current = [], None
    for line in lines[start:end]:
        if line.startswith("      - "):
            current = [line]
            found.append(current)
        elif current is not None:
            current.append(line)
    return ["\n".join(step) for step in found]


def test_the_upload_comes_right_after_the_check_of_its_files_against_the_signed_list():
    steps = pypi_steps()
    upload = next(i for i, s in enumerate(steps) if "pypa/gh-action-pypi-publish@" in s)
    check = steps[upload - 1]
    assert "sha256sum --check --strict" in check and "cd dist" in check
    assert "GOODSIG" in check and "VALIDSIG" in check and "6B7B038DEB77849F1F615E67CA38831314D6AA09" in check
    assert "does not hold exactly" in check  # nothing in dist/ but the listed files
    key = next(s for s in steps[:upload] if "repository: smart-social-contracts/.github" in s)
    assert re.search(r"ref: [0-9a-f]{40}\b", key) and "persist-credentials: false" in key
