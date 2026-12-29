"""The legal texts of realmsgos.org. None is in the code: a controller sets each one, and may change it without a release.

``terms`` and ``privacy`` are pages, and ``developer`` is what people accept before they ask for a license or publish. The
site reads them with ``get_legal_text`` and draws its ``blocks``. ``join`` is the standard join screen: what people accept
before they join a realm of this marketplace that has none of its own (``realm_backend/core/legal_texts.py``). And the platform's realm registry holds the texts of gos.earth (gos-as-a-service), with
this same code, so one text reads the same everywhere.

A text is what Google Docs gives with "Copy as Markdown": ``# `` and the title on the first line, ``## `` before a
heading, ``**bold**``, ``[words](https://…)``. A line that starts with ``☐ `` is the box to tick, which only the
Developer Terms and the join screen have; there a line ``Button: `` may give the button's words. Any other line is a paragraph.

Only the text in use is kept. Of every change stay the second and the SHA-256 of the text, so that anyone who has a text can
check whether, and from when, it applied.
"""

import hashlib

DOCS = ("terms", "privacy", "developer", "join")
WITH_A_BOX = ("developer", "join")
MAX_BYTES = 60_000  # of one text, in UTF-8: the map's max_value_size (main.py)
LINKS = ("https://", "mailto:")
KINDS = (("# ", "title"), ("## ", "heading"), ("☐ ", "box"), ("- [ ] ", "box"), ("Button: ", "button"))
ESCAPED = "\\`*_{}[]()<>#+-.!~|&="

_texts = None


def init_legal_texts(storage) -> None:
    """Use *storage* (a StableBTreeMap[str, str] on the canister): ``<doc>`` holds the text, ``<doc>:0`` how many times it
    was changed and ``<doc>:<n>`` the second and the SHA-256 of change n, from 1."""
    global _texts
    _texts = storage


def _link(line: str, start: int):
    """The words, the address and the end of the link that starts at *start*, or None."""
    middle = line.find("](", start)
    if middle < 0 or "[" in line[start + 1:middle].replace("\\[", ""):
        return None
    end, depth = middle + 2, 1
    while depth and end < len(line):
        depth, end = depth + {"(": 1, ")": -1}.get(line[end], 0), end + 1
    return None if depth else (line[start + 1:middle], line[middle + 2:end - 1].strip(), end)


def runs(line: str) -> list:
    """*line* as pieces of text: ``{"text", "bold"?: true, "href"?}``. Raises ValueError for a link that is not https or
    an email address."""
    pieces, words, bold, i = [], "", False, 0

    def add(text, **more):
        if text:
            pieces.append({"text": text, **({"bold": True} if bold else {}), **more})

    while i < len(line):
        if line[i] == "\\" and line[i + 1:i + 2] and line[i + 1] in ESCAPED:
            words, i = words + line[i + 1], i + 2
        elif line.startswith("**", i) and (bold or "**" in line[i + 2:]):
            add(words)
            words, bold, i = "", not bold, i + 2
        elif line[i] == "[" and _link(line, i):
            label, href, end = _link(line, i)
            if not href.startswith(LINKS):
                raise ValueError(f"the link of “{label}” must start with https:// or mailto:")
            add(words)
            add(plain(label), href=href)
            words, i = "", end
        else:
            words, i = words + line[i], i + 1
    add(words)
    return pieces


def plain(line: str) -> str:
    return "".join(piece["text"] for piece in runs(line)).strip()


def blocks(text: str) -> list:
    """*text* line by line: ``{"kind": "title" | "heading" | "button", "text"}`` or ``{"kind": "box" | "text", "runs"}``."""
    found = []
    for line in filter(None, (line.strip() for line in text.split("\n"))):
        mark, kind = next(((mark, kind) for mark, kind in KINDS if f"{line} ".startswith(mark)), ("", "text"))
        rest = line[len(mark):]
        found.append({"kind": kind, "runs": runs(rest)} if kind in ("box", "text") else {"kind": kind, "text": plain(rest)})
    return found


def _count(doc: str) -> int:
    return int(_texts.get(f"{doc}:0") or 0)


def _change(doc: str, n: int) -> dict:
    second, digest = _texts.get(f"{doc}:{n}").split()
    return {"set_at": int(second), "sha256": digest}


def last_change(doc: str) -> dict:
    return _change(doc, _count(doc)) if _count(doc) else {}


def set_legal_text(doc: str, text: str, now: int) -> dict:
    """Make *text* the text of *doc*; the one it already has changes nothing. Raises ValueError before anything is
    stored."""
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    found = blocks(text)
    kinds = [block["kind"] for block in found]
    if kinds[:1] != ["title"] or kinds.count("title") > 1:
        raise ValueError('the first line, and no other, is the title and starts with "# ", like "# Terms of Use"')
    if "text" not in kinds:
        raise ValueError("there is no text under the title")
    if kinds.count("box") != (doc in WITH_A_BOX):
        raise ValueError('one line must start with "☐ ": the box to tick' if doc in WITH_A_BOX else
                         'a line starts with "☐ ", but there is no box to tick on this page')
    for block in found:
        words = block.get("text") or "".join(run["text"] for run in block.get("runs", []))
        if block["kind"] in ("title", "box", "button") and not words.strip():
            raise ValueError(f"the {block['kind']} has no words")
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError(f"a text holds at most {MAX_BYTES:,} bytes")
    if _texts.get(doc) != text:
        count = _count(doc) + 1
        _texts.insert(doc, text)
        _texts.insert(f"{doc}:{count}", f"{now} {hashlib.sha256(text.encode('utf-8')).hexdigest()}")
        _texts.insert(f"{doc}:0", str(count))
    return {"doc": doc, **last_change(doc)}


def get_legal_text(doc: str) -> dict:
    """The ``text`` of *doc*, the same as ``blocks`` to draw, and its ``changes``, the oldest first: when each was made
    (``set_at``) and the ``sha256`` of the text from then on. No changes, with no text, says that none was set."""
    if doc not in DOCS:
        raise ValueError(f"doc is one of {', '.join(DOCS)}")
    text = _texts.get(doc) or ""
    return {"doc": doc, "text": text, "blocks": blocks(text), "changes": [_change(doc, n) for n in range(1, _count(doc) + 1)]}
