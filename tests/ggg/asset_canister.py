"""The realm's frontend asset canister, played by a test. It takes files as core.frontend.store_files writes them, a
batch: ``create_batch``, ``create_chunk`` a file, ``commit_batch`` with the operations that put each file and its
headers in place; and it answers ``delete_asset``. ``stored`` reads back what it was given."""

import fake_chain


def frontend(cid="frontend", **replies):
    """Script ``cid`` as an asset canister that takes every batch; ``replies`` replace an answer, as fake_chain.peer."""
    chunks = []

    def chunk(_arg):
        chunks.append(None)
        return f"(record {{ chunk_id = {len(chunks)} : nat }})"

    answers = {"create_batch": "(record { batch_id = 1 : nat })", "create_chunk": chunk, "commit_batch": "()",
               "delete_asset": "()"}
    return fake_chain.peer(cid, **{**answers, **replies})


def stored(peer):
    """The files ``peer`` was given in committed batches, in order: ``{key, content_type, headers, content}``, where
    ``content`` is the Candid text of the bytes (``blob "\\xx…"``) and ``headers`` the Candid text of the headers."""
    chunks = [arg.split("content = ", 1)[1].rsplit(" })", 1)[0] for arg in peer.sent("create_chunk")]
    files = []
    for batch in peer.sent("commit_batch"):
        for created in batch.split("variant { CreateAsset = record { ")[1:]:
            files.append({"key": created.split('key = "', 1)[1].split('"', 1)[0],
                          "content_type": created.split('content_type = "', 1)[1].split('"', 1)[0],
                          "headers": braced(created.split("headers = ", 1)[1]),
                          "content": chunks[len(files)]})
    return files


def braced(text):
    """``text`` up to the brace that closes its first one: ``opt vec { … }``."""
    depth = 0
    for i, ch in enumerate(text):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[:i + 1]
    raise ValueError(f"no closing brace in {text!r}")


def kinds(peer):
    """The kinds of operation each committed batch held, in order: ``[["DeleteAsset", …], …]``."""
    return [[op.split(" = record", 1)[0] for op in batch.split("variant { ")[1:]] for batch in peer.sent("commit_batch")]
