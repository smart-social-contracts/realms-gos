# Build, test and publish an extension

From an empty folder to an extension installed in a realm. You need Python 3.10+, Node 22+ and the
CLI (`pip install realms-gos`).

## 1. Scaffold

```bash
realms new extension hello            # or: npm create @realmsgos/extension hello
cd hello
```

You get `manifest.json`, `backend/entry.py` and a Svelte `frontend/`, in the current contract (see
[Status of the contract](README.md#status-of-the-contract)): a `greet(name="")` the page's hello
button calls. The files below are a fuller example, whose `greet` reads the member's nickname through
a declared operation:

```json
{
  "id": "hello",
  "name": "hello",
  "version": "1.0.0",
  "description": "Says hello",
  "profiles": ["member", "admin"],
  "show_in_sidebar": true,
  "sidebar_label": { "en": "Hello" },
  "categories": ["other"],
  "icon": "wand",
  "operations": ["me"],
  "backend": true,
  "runtime": "sandboxed",
  "sdk_version": "1",
  "capabilities": ["call_extension", "notify"],
  "entry_access": { "functions": { "greet": "member" } }
}
```

```python
# backend/entry.py
def greet(name=""):
    if not name:
        me = rpc("me")                    # {"ok": true, "user": {"nickname": ...}, ...}
        name = me["user"].get("nickname") if me["ok"] else ""
    return {"greeting": "Hello, %s!" % (name or "World")}
```

```ts
// in frontend/src/App.svelte
const realm = await createExtensionClient();
const { greeting } = await realm.callExtension('greet', {});
```

## 2. Build the UI

```bash
npm install
npm run build                         # writes frontend/dist/
```

## 3. Test the backend

A backend function is plain Python with one free name, `rpc`. Test it by giving it a fake:

```python
# tests/test_entry.py
import pathlib

def load(replies):
    calls = []
    def rpc(op, **kw):
        calls.append((op, kw))
        return replies[op]
    ns = {"rpc": rpc}
    exec(pathlib.Path("backend/entry.py").read_text(), ns)
    return ns, calls

def test_greet_uses_the_member_nickname():
    ns, calls = load({"me": {"ok": True, "user": {"nickname": "Ana"}}})
    assert ns["greet"]() == {"greeting": "Hello, Ana!"}
    assert [op for op, _ in calls] == ["me"]

def test_greet_takes_a_name():
    ns, calls = load({})
    assert ns["greet"](name="Bob") == {"greeting": "Hello, Bob!"} and calls == []
```

```bash
pytest tests
```

Also check that every operation the backend calls is in `operations`: an undeclared one returns
`{"ok": false, ...}` in a realm.

To test against the real realm logic (Cedar, permissions, sandbox), write a test in realms-gos'
`tests/ggg` the way [`test_extensions.py`](../../tests/ggg/test_extensions.py) does: it serves the
package from a fake registry, installs it and calls it as different members. See
[Testing](../development/testing.md).

## 4. Try it in a local realm

```bash
realms local start                    # once: a local realm, registry and UI
realms local publish ./hello --install
realms local call hello greet '{"name": "Ana"}'
realms local status                   # prints the UI URL; open /extensions/hello
```

`publish` uploads the package to the local file registry; `--install` runs `extension_install`.
The local realm keeps marketplace approval on, and what you publish yourself needs no review: the tool computes the
package's digest over the files the realm will take and names it as the install's `checksum`. In setup the founder's
call approves it; after the launch the tool files a realm-wide proposal that names it and votes for it as the founder
([Locally](../architecture/trust-and-registry.md#locally)). Publish again after each change, with a new `version`. See
[Getting started](../getting-started.md).

> **Note.** `realms local start` deploys the **released** realm that matches your CLI version
> (`--version` picks another tag). Releases after v0.8.0-rc2 run this contract; v0.8.0-rc2 and earlier run the
> [previous contract](README.md#status-of-the-contract).

## 5. Publish for real realms

Production realms install only code that a trusted approver (by default the marketplace) has
approved, or that they pinned by checksum. See
[Trust, the file registry and the marketplace](../architecture/trust-and-registry.md).

1. **Get a developer licence** and **create the listing** in the marketplace UI.
2. **Upload the files** to `ext/hello/1.0.0` in the file registry. The marketplace UI does this
   (its `prepare_upload` makes you a publisher of the namespace). From the CLI:

   ```bash
   realms extension publish --source-dir ./hello --registry <file_registry id> --network ic --identity <you>
   ```

3. **Review.** Another marketplace reviewer (nobody reviews their own listing) approves the version on offer
   (`review_package`), naming the package digest of the files it saw; the registry records the approval only for the
   digest of the files it holds ([What a review vouches for](../architecture/trust-and-registry.md#what-a-review-vouches-for)).
4. **Install.** A realm runs `extension_install {"extension": "hello", "version": "1.0.0"}`, or the Package Manager
   runs it with the address and checksum of the package's `realms-package.json`, which the publish printed. It is
   governed: in a realm with a root policy, this becomes a vote.

A package can also be at another https address, such as a GitHub repository at a commit: write it with
`realms extension package-files --source-dir ./hello --package-path ./out`, commit `./out`, and give the realm the
address of its `realms-package.json` and the checksum printed. A realm that requires approval has to pin that checksum.

A new version is a new namespace (`ext/hello/1.0.1`) and needs its own approval.

## Checklist

- [ ] `operations` lists exactly what the UI and backend call, nothing more.
- [ ] Backend functions take keyword arguments and return plain data.
- [ ] `entry_access.functions` lists every function the UI calls.
- [ ] `frontend/dist/index.html` is built, with relative asset paths.
- [ ] `manifest.json` is at most 65,536 characters (as the realm stores it) and no file of `frontend/` over 1.9 MB:
  the install refuses a larger package, naming the file.
- [ ] `version` is bumped for every publish.
