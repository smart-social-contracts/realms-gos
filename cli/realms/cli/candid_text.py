"""Candid text, as `icp canister call` prints a reply, read into Python values.

icp prints replies in Candid text only. ``parse_reply`` gives records as dicts,
variants as one-key dicts, vec as lists, opt as a list of zero or one value,
numbers as int (or float), text and principals as str, blobs as bytes, null as
None.
"""

import re

_TOKEN = re.compile(
    r"""\s*(?:
      (?P<string>"(?:[^"\\]|\\.)*")
    | (?P<number>[+-]?(?:0x[0-9a-fA-F_]+|[0-9][0-9_]*(?:\.[0-9_]+)?(?:[eE][+-]?[0-9]+)?))
    | (?P<word>[A-Za-z_][A-Za-z0-9_]*)
    | (?P<punct>[{}();,=:])
    )""",
    re.X,
)
_ESCAPE = re.compile(r"\\(u\{[0-9a-fA-F_]+\}|[0-9a-fA-F]{2}|.)", re.S)
_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "'": "'", "\\": "\\"}


def _tokens(text):
    pos, out = 0, []
    while pos < len(text):
        if text[pos:].strip() == "":
            break
        m = _TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"cannot read Candid text at {text[pos:pos + 40]!r}")
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        pos = m.end()
    return out


def _string_bytes(literal):
    """The bytes a Candid string literal stands for (blobs use \\xx escapes)."""
    out = bytearray()
    body = literal[1:-1]
    i = 0
    while i < len(body):
        m = _ESCAPE.match(body, i)
        if not m:
            out += body[i].encode("utf-8")
            i += 1
            continue
        esc = m.group(1)
        if esc.startswith("u{"):
            out += chr(int(esc[2:-1].replace("_", ""), 16)).encode("utf-8")
        elif len(esc) == 2:
            out.append(int(esc, 16))
        else:
            out += _SIMPLE_ESCAPES.get(esc, esc).encode("utf-8")
        i = m.end()
    return bytes(out)


class _Parser:
    def __init__(self, text):
        self.toks = _tokens(text)
        self.i = 0

    def peek(self, value=None):
        if self.i >= len(self.toks):
            return None
        tok = self.toks[self.i]
        return tok if value is None or tok[1] == value else None

    def take(self, value=None):
        tok = self.peek()
        if tok is None or (value is not None and tok[1] != value):
            raise ValueError(f"expected {value!r}, found {tok!r}")
        self.i += 1
        return tok

    def args(self):
        self.take("(")
        values = []
        while not self.peek(")"):
            values.append(self.value())
            if self.peek(","):
                self.take(",")
        self.take(")")
        return values

    def value(self):
        kind, tok = self.take()
        if kind == "number":
            v = self._number(tok)
        elif kind == "string":
            v = _string_bytes(tok).decode("utf-8", errors="replace")
        elif tok in ("true", "false"):
            v = tok == "true"
        elif tok == "null":
            v = None
        elif tok == "opt":
            v = [self.value()]
        elif tok == "vec":
            v = self._vec()
        elif tok == "record":
            v = self._record()
        elif tok == "variant":
            v = self._variant()
        elif tok == "principal":
            v = _string_bytes(self.take()[1]).decode()
        elif tok == "blob":
            v = _string_bytes(self.take()[1])
        elif tok == "(":
            self.i -= 1
            v = self.args()
        else:
            raise ValueError(f"unexpected {tok!r} in Candid text")
        if self.peek(":"):  # a type annotation, as in `5 : nat`
            self.take(":")
            self.take()
        return v

    @staticmethod
    def _number(tok):
        clean = tok.replace("_", "")
        if clean.lower().startswith(("0x", "+0x", "-0x")):
            return int(clean, 16)
        return float(clean) if any(c in clean for c in ".eE") else int(clean)

    def _vec(self):
        self.take("{")
        items = []
        while not self.peek("}"):
            items.append(self.value())
            if self.peek(";"):
                self.take(";")
        self.take("}")
        return items

    def _field(self, position):
        """(name, value) of one field; a field without a name is positional."""
        kind, tok = self.peek()
        nxt = self.toks[self.i + 1][1] if self.i + 1 < len(self.toks) else None
        if kind in ("word", "number", "string") and nxt == "=":
            self.take()
            self.take("=")
            name = (
                _string_bytes(tok).decode()
                if kind == "string"
                else tok.replace("_", "") if kind == "number" else tok
            )
            return name, self.value()
        return str(position), self.value()

    def _record(self):
        self.take("{")
        fields, position = {}, 0
        while not self.peek("}"):
            name, val = self._field(position)
            fields[name] = val
            position += 1
            if self.peek(";"):
                self.take(";")
        self.take("}")
        return fields

    def _variant(self):
        self.take("{")
        kind, tok = self.peek()
        if self.i + 1 < len(self.toks) and self.toks[self.i + 1][1] == "=":
            name, val = self._field(0)
        else:  # `variant { Tag }` carries null
            self.take()
            name, val = tok, None
        if self.peek(";"):
            self.take(";")
        self.take("}")
        return {name: val}


def parse_reply(text):
    """The value of a one-value reply, or the list of values of a longer one."""
    values = _Parser(text.strip()).args()
    return values[0] if len(values) == 1 else values
