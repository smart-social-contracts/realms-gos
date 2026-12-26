"""What a file registry's approval names since it records one only for a package digest: the digest of the files a
realm's install takes, computed by the registry over the files it holds (docs/architecture/trust-and-registry.md)."""

import importlib.util
import json
import pathlib

_PATH = pathlib.Path(__file__).resolve().parents[2] / "cli" / "realms" / "cli" / "package_digest.py"
_spec = importlib.util.spec_from_file_location("registry_digest_cli", _PATH)
_cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_cli)


def digest_held(files):
    """The package digest of a namespace holding ``files`` (path → text or bytes), over the files an install takes."""
    data = {path: (value.encode() if isinstance(value, str) else value) for path, value in files.items()}
    manifest = json.loads(data["manifest.json"])
    return _cli.package_digest({path: body for path, body in data.items() if _cli.taken(path, manifest)})


def approved_for(approval, files):
    """``approval`` as the registry answers it for a namespace holding ``files``: an approval names the digest of those
    files, unless the test gave it one."""
    if not isinstance(approval, dict) or not approval.get("approved") or "digest" in approval:
        return approval
    try:
        return {**approval, "digest": digest_held(files)}
    except (ValueError, TypeError, KeyError, RecursionError, UnicodeError):
        return approval  # a package no registry would hash (a test of what the install refuses): no digest to name


def approves(approval, files):
    """A ``get_namespace_approval_icc`` handler: ``approval`` for what the namespace holds when it is asked, ``files()``
    (a registry that approved the files it holds now)."""
    return lambda _arg: approved_for(approval, files())


def read_whole(get_file_chunk, namespace, path, most=5000):
    """The bytes a registry answering ``get_file_chunk`` (a reply, or a function of the request) holds at ``path``, read
    chunk by chunk as the realm reads them, to its ``eof`` or an empty chunk; None for a file that does not end within
    ``most`` chunks."""
    import base64

    data = b""
    for _ in range(most):
        arg = json.dumps({"namespace": namespace, "path": path, "offset": len(data)})
        reply = get_file_chunk(arg) if callable(get_file_chunk) else get_file_chunk
        if not isinstance(reply, dict) or "content_b64" not in reply:
            return None
        chunk = base64.b64decode(reply["content_b64"])
        data += chunk
        if reply.get("eof") or not chunk:
            return data
    return None
