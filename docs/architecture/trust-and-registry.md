# Trust, the file registry and the marketplace

A realm runs code it did not ship with: extensions and codices. This page explains where that code
lives, who vouches for it, and how a realm decides to accept it.

## The pieces

```mermaid
flowchart LR
    Dev[developer] -->|1. listing| MP[marketplace_backend]
    Dev -->|2. upload files| FR[file_registry]
    Rev[reviewer] -->|3. review_package approve, naming the digest| MP
    MP -->|4. stamp approval| FR
    Realm[realm_backend] -->|5. fetch + check approval| FR
```

| Canister | Role |
|---|---|
| [file_registry](https://github.com/smart-social-contracts/file-registry) | Stores package files by **namespace**: `ext/<id>/<version>/…`. It also keeps approval stamps (`get_namespace_approval_icc`). |
| `marketplace_backend` ([`src/marketplace_backend`](../../src/marketplace_backend)) | Listings, developer licences, reviewers. A reviewer's `review_package` stamps the approval onto the registry. |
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

The package can be at any https address, such as a folder of a GitHub repository at a commit. An address is
printable ASCII (0x21 to 0x7E) with no backslash, at most 2,048 characters, and has a host, the part after `https://` up
to the first `/`, `?` or `#`, that is not empty and holds no `@` (no user or password): the same rule for a package's
list, a change list, and the chapters' addresses and mirrors in a change list, and the pages that show an install check
it too, so a voter reads the address the realm fetches. `realms extension
publish` and the marketplace's upload write the list into the file registry;
`realms extension package-files --source-dir ./hello --package-path ./out` writes the package and its list to a folder
and prints the checksum. A call may also name the `extension` or `codex` and its `version`, for its voters: the install
fails when the package is another one.

The realm fetches one file per message in a background job. The call returns `{job}`, and `install_job {job}` tells how it
went. Other bytes than the checksum's are refused, and the extension or codex in use stays as it is. An extension's
job notes the row it replaces when it has fetched the package, and its switch asks the trust policy again and refuses
when the row changed meanwhile: another install of it finished first, or it was uninstalled. Uninstalling an extension
also ends the installs of it that are still running.

The realm's frontend keeps an extension's files by its name and version, under `/ext/<name>/<version>/`, so one name and
version is one set of files. The realm notes which package's files it wrote there first, by its package digest, and
keeps the note when the install fails half way. A package with the name and version of another, but other files, is
then refused, from an address or from the file registry: give it another version, or uninstall the extension. The same
files may go there again, from any list that names them. An extension installed by name is replaced at its version by
other files of the file registry, as a release's list that names another digest for it does (`realms extension
reinstall-by-list`): the row keeps who sees it and its place in the menu, and the old files the new package has not are
deleted. `extension_uninstall` deletes the files of every version of
the extension the realm wrote, also those of an install that failed when no version of it is installed, and forgets
each folder it cleared; it returns `left`, the versions whose files the frontend did not delete, which keep their note
and the reason, and a later refusal says so. Uninstall it again to try once more.

### What the realm reads

A package's list (`realms-package.json`) and a manifest (`manifest.json`) are read by one set of rules, on the realm
(`core.change_list.read_json`, `core.packages.parse`) and on the pages that show an install (realms-extensions
`extensions/_shared/frontend/packages.ts`, `scanJson` and `readPackageList`, commit a694f32), so that a page never shows
a package the realm reads otherwise. Refused, at every depth:

- bytes that are not UTF-8, or that start with a byte order mark, and text that is not JSON;
- a number that is not finite: `NaN`, `Infinity`, `-Infinity`, or one such as `1e400` whose value overflows;
- an object that gives a key twice;
- a lone surrogate, a `\ud800` to `\udfff` escape that is not half of a pair;
- more than 100 levels of objects and arrays, the top one counted as 1.

Of a list, also: a top level that is not an object with `"kind": "realms-gos/package"` and `"format"` written as the
whole number 1 (`1.0`, `1e0` and `true` are refused); more than 300 files; a file whose `path` is not parts joined by
`/`, each not empty, not dots only and of `A-Z a-z 0-9 . _ - @ +`, or is named twice; a `sha256` that is not 64
lowercase hex digits; a `size` that is not a whole number of at least 0, written without a fraction or an exponent; and
a list with no `manifest.json`. A list is at most 65,536 bytes, a manifest 256 KiB. Keys the format does not know, and
finite numbers anywhere else, floats included, are no reason to refuse. The address rule above is the pages' too
(commits f6c5f8b and 5b2eb78).

**The marketplace is the same route with a seal.** The address is the file registry's
(`https://<file_registry>.icp0.io/ext/<id>/<version>/realms-package.json`), and `package_seal {url, checksum}` asks
whether somebody the realm trusts vouches for the package whose list has that checksum. It reads the list and the
manifest that the registry serves there and computes the package digest of the files an install takes, from the hashes
the list gives them (below, "The package digest"). The registry's approval of the namespace must name that digest, and
the namespace must be the package's own (`ext/<id>/<version>`). The install asks the same of the list it fetched, and
checks every file it takes against the list's hash for it, so an approval vouches for exactly the bytes the realm
installs, wherever they are served from: a list cannot lend the approval of the files beside it to other files. The
Package Manager and the voting page show the seal. A realm that requires approval installs no package without it
(below).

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

1. the package digest below is pinned in `trusted_approvers`, or `sha256:<checksum>` is and the package has no
   frontend files (the checksum covers the manifest and the backend only, so it never lets the files the realm serves
   from its own site in). For a package installed from an address, a pin of its list's checksum counts too: the list
   names the hash of every file. Or
2. the registry says the namespace is approved, the approver is one the realm trusts, and the approval names the
   package digest of the files the install takes (the approval's `digest`): computed over the bytes it fetched, or, for
   a package installed from an address, from the hashes its list gives them, each checked against the bytes as they
   arrive. An approval that names another digest, or none, does not count: the files are not the ones reviewed, or
   nobody said which they were. A package installed from an address must also be the namespace's own: its manifest
   names the `ext/<id>/<version>` its address does.

A file the registry vouches for by its path, such as a change list's seal or the release wasm of `realm_upgrade`, counts
only by the hash the registry took of the bytes it holds: its record must say `sha256_source` `"registry"`. A hash
an uploader stated (`"uploader"`) vouches for nothing.

An install refused because its pin covers no frontend files says which package digest to pin instead.

The registry records each approval with the package digest of the files it holds when it records it (file-registry
`set_namespace_approval`). An approver that is not a controller, such as the marketplace, must name the digest the
reviewer saw, and the registry refuses one that is not that digest; a controller may leave it out. A write to the
namespace ends the approval. The same package digests,
computed by a realm's install, the CLI and the file registry, are in `tests/fixtures/package-digest-vectors.json`, a
file both repositories keep, each with a test.

### What a review vouches for

A marketplace review (`review_package {item_kind, item_id, version, digest, approve, notes}`) is of one version of a
listing's package:

- It goes to the marketplace's own file registry, for the namespace of that version: `ext/<id>/<version>` for an
  extension or a codex (where a realm installs both from), `assistant/<id>/<version>` for an assistant. The canister
  and namespace a listing names are kept for old clients and used for nothing else.
- An approval names the package digest the reviewer saw. The marketplace's admin page reads the files from that
  registry and computes it in the browser (`src/marketplace_frontend/src/lib/package-digest.ts`); `realms marketplace
  publish` reads them as a realm does (`package_digest.registry_package_digest`). The registry refuses a digest that is
  not the one of the files it holds.
- After the registry answers, the marketplace reads the listing again and writes its review status, and nothing else,
  only while the listing is still at that version.
- Nobody reviews a listing of their own, controllers included. The marketplace compares
  principals. Off a local replica a Casals commander reviews what the operator publishes, through the conductor, which
  controls the marketplace: `realms marketplace publish --reviews-file <file>` writes the text of that one call. So who
  may have the conductor act on the marketplace may review there ([Content](../deployment/README.md#content)).
  `--reviewer-identity <reviewer>` names a reviewer's key instead, on another machine with `--review-only`.
- `review_packages {"reviews": [{kind, id, version, digest, approve, notes}]}` is `review_package` of each, in one call
  with one JSON text, which is what Casals' conductor sends. One that is refused is named in the answer, and the others go
  through.
- An extension and a codex of one id share `ext/<id>`: one developer holds that id. A listing, an upload or a review
  of an id whose other kind belongs to another developer is refused.

`review_listing` still records a rejection; an approval through it is refused.

### The package digest

An install from the registry also computes the digest of every file it takes, over the bytes it fetched. A hash the
registry reports is never used. An install from an address computes it from the hashes its list gives the files it
takes, and stores no other file of the package. The files are those the install fetches (`core.packages.taken`, the
CLI's `taken` and the file registry's rule):

- **An extension** (`extension_install`): `manifest.json`, `backend/entry.py` when the manifest sets `backend`, and
  every `frontend/**` file (`list_files` names them, or the package's list).
- **A codex** (`codex_install`): `manifest.json` and `backend/hooks.py`, and nothing else, even if the package holds
  frontend files. Its manifest says `"kind": "codex"`, which a codex installed from an address must: the rule that
  takes `backend/hooks.py` is the manifest's.

The digest is `sha256:` followed by the hex SHA-256 of this text:

```
realms-gos/package-digest 1\n
<path>\t<hex SHA-256 of the file's bytes>\n      one line per file, in the order of the paths' UTF-8 bytes
```

The digest has one reading only:

- A path with a control character, an empty, `.` or `..` part, or a leading or trailing slash is refused.
- So is a path listed twice.

An install fetches at most `INSTALL_FILES_MAX` (100) files and `INSTALL_BYTES_MAX` (8,000,000) bytes. An install from an
address refuses a package whose list gives the files it takes more than `INSTALL_BYTES_MAX` bytes in all, once it has
the manifest that says which files those are and before it fetches any other. The bytes are
counted as each chunk arrives. These limits are about five times the largest extension shipped, land_registry: 13
files of about 1.6 MB, most of it maplibre-gl.

The frontend files stay in the install until it is approved. Only then are the same bytes stored in the realm's
frontend, so nothing is written for an install that is refused. The realm decides each file's content type from the
end of its name (`CONTENT_TYPES` in `api/extensions.py`: the types `realms files publish` gives today, with fonts,
icons, source maps and web manifests; anything else is `application/octet-stream`). It never takes the type the
registry lists, because the digest fixes the bytes, not the type they would be served as. A path with a lone
surrogate is refused with the other paths that have no single reading.

The extension's row keeps the digest, and `extension_list` shows it; one installed from an address keeps the digest of
its files too, so that the same files install again from any list, or from the file registry, at their version. A
quarter that its capital furnishes keeps an install task for each extension, version and package, and tries one that
failed again once a day. A codex of the registry keeps it as `digest` in
`codex_status`. A codex sent with the call has none.

Otherwise the install fails with a message such as
`ext/hello/1.0.0 is not approved by the marketplace (unapproved)`.

The change list of a layered codex is not held to this policy: it is one realm's own legislation, checked against the
records of the realms it takes layers from. `package_seal` still tells whether somebody vouches for one.

The install reply's `approved_by` records what vouched for the code: the pin, the approver, or `""`
when the realm requires no approval.

Pins are how a realm runs code the marketplace never saw: a codex installed with
`{"manifest", "source"}` instead of from the registry must be pinned.

### Installing by checksum

`extension_install {extension, version, checksum}` and `codex_install {codex, version, checksum}` name the package
digest the install must find. The install runs only if:

- the fetched files have exactly that digest (otherwise the error names both digests), and
- the manifest inside names that extension or codex and that version.

Naming the digest is an approval of that digest, and of nothing else, in two cases:

- a vote: the replay of a proposal whose action names it (GGG, "Decisions"). `approved_by` is `vote <proposal>`.
- the founder's own call during setup, the authority that decides alone. `approved_by` is `setup`.

Any other call still has to meet the trust policy above: a direct call after the launch under a 1-of-1 policy, a task,
a codex's or an extension's call. A proposal that names a checksum shows it to the voters as "Package checksum".

A quarter its capital grows installs each of the capital's extensions while it is still in setup. Each install names
the digest the capital's row keeps, so the quarter runs exactly the code the capital runs, with approval on. An
extension the capital installed before it kept digests stops the quarter's furnishing with "reinstall <extension>
<version> with its checksum (a vote)". The step runs again at the next look.

For `codex_install`, a `checksum` beside `codex` and `version` is the package's. A `checksum` with a `url`, or without
`codex`, is a change list's, as before.

GGG's `CodexSource.Registry` has no checksum, so `ggg_codex_install` cannot name one yet. In GGG's view of a
proposal, such an action keeps its JSON arguments, so the digest is not lost.

### The list of a release's packages

Each release has `packages.lock.json`: every codex and extension it offers, with the digest a realm's install computes.

```
{"format": "realms-gos/packages-lock 1", "gos_version": "0.8.3",
 "packages": [{"id": "agora", "kind": "codex", "version": "1.0.0", "digest": "sha256:<hex>"}, ...]}
```

- **Building it.** `realms files pack-packages --out packages.tar.gz` writes every package of the checkout, after
  `realms files build` has built the extension bundles. It holds the files a publish uploads, as one deterministic tar
  of `ext/<id>/<version>/<path>`. `realms files lock --version <version> --from-tar packages.tar.gz` computes the list
  from that tar, without building anything. Each id appears once, every package a codex depends on is listed, and the
  version has no leading "v" (`0.8.3`, `main`).
- **In a release.** A job that may only read, with no token in its checkout, builds the bundles (its `npm install`
  runs other people's scripts), the tar and the list. The release job builds no package bundle (it still builds the
  two frontends with `npm ci --ignore-scripts`): it computes the list again from the tar, stops if it differs, and adds `packages-<tag>.tar.gz` and `packages-<tag>.lock.json` to the assets and to
  the signed `checksums-<tag>.txt`.
- **Publishing the packages.** First check `packages-<tag>.tar.gz` and `packages-<tag>.lock.json` against the release's
  signed `checksums-<tag>.txt`: the list alone says nothing about who made it.
  `realms files publish-packages packages.tar.gz --lock packages.lock.json` then publishes them
  exactly as the tar holds them. Before the first upload it checks, in memory, that the tar holds only regular files
  under `ext/<id>/<version>/`, with no absolute path, `..`, link or name twice. It also checks that every listed
  package is there at its listed version and digest, and nothing else. A bundle built again elsewhere may differ byte
  for byte, so a release's packages are published from its tar. `realms files publish --lock` compares every chosen
  package of a checkout with the list before it uploads any.
- **Publishing the list.** `realms files publish-release --version <version> --packages-lock packages.lock.json
  --registry-backend <id>` uploads it to the file registry as `release/<version>/packages.lock.json` and sends its
  sha256 to `publish_version` as `packages_lock_sha256`. The version must be the list's `gos_version`, which is the
  realm's `status` version without its "v". A build published as `main` must be packed with `--version main`. Without
  it, its status says `local-<8 hex digits>`.
- **Who reads it.** `realms new` and the standalone e2e realm read the list of the realm's release from the registry
  where there is one. They install the versions it lists and stop when a package's digest in the registry is not the
  listed one.

## Who decides to install

Trust is necessary, not sufficient. `extension_install` and `codex_install` are **governed**
operations: the click installs at once where the deciding department lets one person decide, and otherwise files a
proposal. The whole realm decides, or, for an extension, the `department` the call names when it handles
`extension.install` (see [Governance](governance-and-delegation.md)). Where that department lets one person decide, that
is somebody who holds `extension.install` through a seat in it; anybody else who holds it only proposes there. After that, `extension_set_access` decides which
profiles and departments see an extension.

## Locally

`realms local start` keeps marketplace approval on. The local file registry has no approval API, so the tool computes
the package digest of each package it publishes itself (the core extensions, and what `realms local publish`
publishes), over the same files the realm will take, and handles them like this:

- **In setup**, it writes the list of the packages it published to the local registry, at
  `release/<the realm's version>/packages.lock.json`, and pins their digests in the realm's trust policy
  (`setup_step trust_policy`), as an installer does. The setup wizard then installs from the list, exactly those
  packages and nothing else. A codex is listed only with every package it depends on: `realms local publish` names a
  missing one before it uploads anything. A local realm that has pins from before the list existed stops the wizard
  with "the list of release … is not in its file registry". Publishing again (`realms local publish`, or rerunning
  `realms local start`) writes the list.
- **Its own installs** (`realms local setup`, `realms local publish --install`) name the digest as their `checksum`.
  In setup the founder's call approves it. After the launch the tool files a realm-wide proposal that names it and
  votes for it as the founder.
- **`realms local start --local-no-approval`** keeps the old behaviour. It turns approval off with a visible
  `setup_step trust_policy`, and the realm then installs any code its registry holds.

`realms new` and `scripts/e2e_standalone_realm.py` install packages they did not publish. They keep approval on too.
Each install names the digest the realm's release lists for the package (`release/<version>/packages.lock.json`),
read and hashed the way the realm will (`registry_package_digest` in `cli/realms/cli/package_digest.py`), and stops
on a difference.

Where the release lists no packages, a digest could only be taken from what the registry holds now, and that says
nothing about who published the package or whether anyone reviewed it: the founder's call would approve it all the
same. So `realms new` stops there, unless the network is local, where the registry holds what its own operator
published, or the operator passes `--install-unlisted`; an install that goes on prints the digest with "digest computed
from what the registry holds, not compared with a release". The e2e script stops too, unless the network is local: there
it writes this checkout's list to the registry first, as `realms local` does, and pins its digests.

Production realms keep the default.
