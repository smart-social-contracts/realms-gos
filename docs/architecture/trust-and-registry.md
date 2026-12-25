# Trust, the file registry and the marketplace

A realm runs code it did not ship with: extensions and codices. This page explains where that code
lives, who vouches for it, and how a realm decides to accept it.

## The pieces

```mermaid
flowchart LR
    Dev[developer] -->|1. listing| MP[marketplace_backend]
    Dev -->|2. upload files| FR[file_registry]
    Rev[reviewer] -->|3. review_listing approve| MP
    MP -->|4. stamp approval| FR
    Realm[realm_backend] -->|5. fetch + check approval| FR
```

| Canister | Role |
|---|---|
| [file_registry](https://github.com/smart-social-contracts/file-registry) | Stores package files by **namespace**: `ext/<id>/<version>/…`. It also keeps approval stamps (`get_namespace_approval_icc`). |
| `marketplace_backend` ([`src/marketplace_backend`](../../src/marketplace_backend)) | Listings, developer licences, reviewers. A reviewer's `review_listing` stamps the approval onto the registry. |
| `realm_backend` | Fetches a package, checks the trust policy, installs it. |

## What a package looks like in the registry

```text
ext/<id>/<version>/
├── manifest.json
├── backend/entry.py               an extension backend (when manifest "backend": true)
├── backend/hooks.py               a codex
├── frontend/dist/index.html, …    an extension UI
├── frontend/i18n/locales/*.json
└── realms-package.json            the list of the files above
```

Extensions and codices share the `ext/` prefix; a codex is the package whose manifest says
`"kind": "codex"`.

## One way to install: an address and a checksum

An extension, a single-file codex and a layered codex install the same way: an https `url` and the `sha256:<hex>`
`checksum` of what is there.

| What | `url` names | Operation |
|---|---|---|
| Extension | its `realms-package.json` | `extension_install {url, checksum}` |
| Single-file codex | its `realms-package.json` | `codex_install {url, checksum}` |
| Layered codex | its change list ([Layered codices](../codices/layered-codex.md)) | `codex_install {url, checksum}` |

`realms-package.json` lists every file of the package beside it, so that one checksum pins them all:

```json
{ "kind": "realms-gos/package", "format": 1,
  "files": [ { "path": "manifest.json", "sha256": "<hex>", "size": 412 },
             { "path": "backend/entry.py", "sha256": "<hex>", "size": 2210 } ] }
```

The package can be at any https address, such as a folder of a GitHub repository at a commit. `realms extension
publish` and the marketplace's upload write the list into the file registry;
`realms extension package-files --source-dir ./hello --package-path ./out` writes the package and its list to a folder
and prints the checksum. A call may also name the `extension` or `codex` and its `version`, for its voters: the install
fails when the package is another one.

The realm fetches one file per message in a background job. The call returns `{job}`, and `install_job {job}` tells how it
went. Other bytes than the checksum's are refused, and the extension or codex in use stays as it is. The realm's frontend
keeps an extension's files by its name and version, so a package with the name and version of an installed one, but other
files, is refused: give it another version, or uninstall the extension first.

**The marketplace is the same route with a seal.** The address is the file registry's
(`https://<file_registry>.icp0.io/ext/<id>/<version>/realms-package.json`), and `package_seal {url, checksum}` asks the
registry whether it holds a list with that checksum there, in a namespace whose approver the realm trusts. The namespace
must also hold every file the list names, with the same checksum, and be the package's own (`ext/<id>/<version>`):
otherwise a list could lend the approval of the files beside it to other files. The Package
Manager and the voting page show the seal. A realm that requires approval installs no package without it (below).

A version published before packages had a list installs by name: `extension_install {extension, version}` or
`codex_install {codex, version}`, read from the realm's file registry. Adding the list to an approved version would void
its approval, so it comes with the next version.

## The trust policy

Each realm sets its own policy, in the `trust_policy` setup step or later with the governed
`realm_configure_trust_policy`:

| Field | Default | Meaning |
|---|---|---|
| `require_marketplace_approval` | `true` | `false` accepts any code (only sensible on a local test realm). |
| `trusted_approvers` | `[]` | Entries `sha256:<hex>` **pin** an exact package. Other entries are **approver principals**. With no approver entries, the realm's marketplace is the approver. |

When the realm installs a package, `trust()` in
[`api/extensions.py`](../../src/realm_backend/api/extensions.py) takes its checksum: for an address, the one of its
list; for a name and version, or code sent with the call,

```python
sha256(json.dumps(manifest, sort_keys=True) + "\n" + source)
```

and accepts it when either:

1. `sha256:<checksum>` is pinned in `trusted_approvers`, or
2. the registry says the namespace is approved, the approver is one the realm trusts, and, for a package, the files its
   list names are the namespace's own.

Otherwise the install fails with a message such as
`ext/hello/1.0.0 is not approved by the marketplace (unapproved)`.

The change list of a layered codex is not held to this policy: it is one realm's own legislation, checked against the
records of the realms it takes layers from. `package_seal` still tells whether somebody vouches for one.

The install reply's `approved_by` records what vouched for the code: the pin, the approver, or `""`
when the realm requires no approval.

Pins are how a realm runs code the marketplace never saw: a codex installed with
`{"manifest", "source"}` instead of from the registry must be pinned.

## Who decides to install

Trust is necessary, not sufficient. `extension_install` and `codex_install` are **governed**
operations: the click installs at once where the deciding department lets one person decide, and otherwise files a
proposal. The whole realm decides, or, for an extension, the `department` the call names when it handles
`extension.install` (see [Governance](governance-and-delegation.md)). Where that department lets one person decide, that
is somebody who holds `extension.install` through a seat in it; anybody else who holds it only proposes there. After that, `extension_set_access` decides which
profiles and departments see an extension.

## Locally

`realms local start` sets `require_marketplace_approval: false` on the local realm, so anything
you publish to the local registry installs without review. Production realms keep the default.
