"""The legal texts of realmsgos.org. None is in the code: a controller sets each one, and may change it without a release.

``terms`` and ``privacy`` are pages, and ``developer`` is what people accept before they ask for a license or publish.
The site reads them with ``get_legal_text`` and draws its ``blocks``.

The platform's realm registry keeps its own copy of the first two for gos.earth, with this same code (gos-as-a-service,
``core/legal_texts.py``), so one text reads the same on both sites.

A text is what Google Docs gives with "Copy as Markdown": ``# `` and the title on the first line, ``## `` before a
heading, ``**bold**``, ``[words](https://…)``. A line that starts with ``☐ `` is the box to tick, which only the
Developer Terms have. Any other line is a paragraph.

Every version stays with its date, so that anyone can see which text applied on a day.
"""

import json

DOCS = ("terms", "privacy", "developer")
WITH_A_BOX = ("developer",)
MAX_BYTES = 60_000  # of one text, in UTF-8: the map's max_value_size (main.py)
LINKS = ("https://", "mailto:")
KINDS = (("# ", "title"), ("## ", "heading"), ("☐ ", "box"), ("- [ ] ", "box"), ("Button: ", "button"))
ESCAPED = "\\`*_{}[]()<>#+-.!~|&="

_texts = None


def init_legal_texts(storage) -> None:
    """Use *storage* (a StableBTreeMap[str, str] on the canister): ``<doc>`` holds the seconds each version was set at,
    as a JSON list, and ``<doc>:<n>`` the text of version n, from 1."""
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


def _dates(doc: str) -> list:
    return json.loads(_texts.get(doc) or "[]")


def set_legal_text(doc: str, text: str, now: int) -> dict:
    """Make *text* the next version of *doc*; the text it already has changes nothing. Raises ValueError before anything
    is stored."""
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
    dates = _dates(doc)
    if not dates or _texts.get(f"{doc}:{len(dates)}") != text:
        dates.append(now)
        _texts.insert(f"{doc}:{len(dates)}", text)
        _texts.insert(doc, json.dumps(dates))
    return {"doc": doc, "version": len(dates), "set_at": dates[-1]}


def get_legal_text(doc: str, version=None) -> dict:
    """*doc* as of *version*, the latest unless given: its ``text``, the same as ``blocks`` to draw, and in ``versions``
    the second each one was set at. Version 0, with no text, says that none was set."""
    if doc not in DOCS:
        raise ValueError(f"doc is one of {', '.join(DOCS)}")
    dates = _dates(doc)
    version = len(dates) if version is None else version
    if type(version) is not int or not 0 <= version <= len(dates):
        raise ValueError(f"{doc} has no version {version}")
    text = _texts.get(f"{doc}:{version}") or ""
    return {"doc": doc, "version": version, "text": text, "blocks": blocks(text), "versions": dates}
