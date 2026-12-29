# Getting started

Run a realm on your machine, install a codex and an extension, and call operations. This takes
about five minutes once the tools are installed.

## Prerequisites

- Python 3.8+ and [pipx](https://pipx.pypa.io/)
- Node.js 22+ with npm (it builds extension UIs, and `realms local` installs
  [icp-cli](https://github.com/dfinity/icp-cli) through npm the first time)

Install the CLI. The PyPI package is `realms-gos`; the `realms` package is unrelated.

```bash
pipx install --pip-args=--pre realms-gos
realms --version
```

To work on the CLI itself, use `pip install -e cli` from a clone instead.

## The short way

```bash
realms local start --codex agora
```

This starts a realm, publishes the codex and the extensions it needs, launches the realm with it, and prints the
address and an invitation code that makes you an administrator: it joins one person, within 24 hours, and is made
while the realm is still in setup. Under `dominion` and `syntropia`, which have no administrators, it makes you a member.
Use the id of any [first-party codex](https://github.com/smart-social-contracts/realms-codices) (`agora`, `dominion`,
`syntropia`), in the version the release has, or the folder of a codex of yours. `realms local invite` makes another code, and
`realms local stop` stops the realm and discards its data. The first start takes longer: it builds the
extensions' pages.

To sign in, the local Internet Identity asks for a *seed index* instead of a passkey: any number, which stands for one
person. Create the identity the first time, and sign in with the same number later.

The realm's founder is the local identity, which controls the local canisters. To name another, such as a test login of
the test variant (`?ti=0`): `realms local start --codex agora --founder <principal>`. A realm starts with its founder,
who decides alone, before the launch and after it, until a codex or the realm says otherwise; the first-party codices
put what the whole realm decides to a vote: of its members in `agora` and `syntropia`, of its Government in `dominion`.
After the launch, `realms local invite` asks the realm, which decides by its own rules; it says so when that takes a vote.

The rest of this page does it step by step, as you do when you write your own packages.

## 1. Start a local realm

```bash
realms local start
```

This starts a local Internet Computer network (icp-cli with PocketIC) and deploys three canisters
from the GitHub release that matches your CLI:

| Canister | Role |
|---|---|
| `realm_backend` | The realm: every operation, all data |
| `realm_frontend` | The web UI (an asset canister) |
| `file_registry` | Where extensions and codices are published before a realm installs them |

It also publishes the core extensions (dashboards, settings, voting, …) to the local registry. The
realm starts in `setup` status, with you (the local identity) as founder. State lives in
`~/.realms/local`.

Useful flags: `--version <tag>` picks another release, `--fresh` wipes the old realm first, and
`--port` changes the gateway port (default 8000).

> `realms local` runs **released** canisters. It needs a release with the current backend API
> (`read` and `run`, described in [operations](architecture/operations.md)); releases up to
> `v0.8.0-rc2` predate it. To try backend changes from your checkout, run the backend tests
> ([testing](development/testing.md)).

## 2. Publish and set up

Publish packages (directories with a `manifest.json`) to the local registry, then run founder
setup with a codex. The [extension guide](extensions/build-test-publish.md) and the
[codex guide](codices/build-test-publish.md) each build a minimal package you can use here.

```bash
realms local publish ./hello ./my_codex            # extensions first, then codices
realms local setup --codex my_codex
```

A codex lists the extensions it needs in `dependencies`; publish those too. `start` already
published the core extensions.

`setup` installs the codex's extensions and the core extensions, runs `codex_install`, sets the
treasury token and launches the realm (status `alpha`). The codex's `init` hook then seeds
departments, positions and courts.

## 3. Call operations

Everything a realm does is an [operation](architecture/operations.md), called by name with JSON
arguments.

```bash
realms local call me                                  # who am I here
realms local call ops_list                            # every operation, its permission and flags
realms local call proposal_list '{"status": "voting"}'
realms local call hello greet '{"name": "Ana"}'       # an extension function (extension_call)
```

The CLI picks `read` (query) or `run` (update) for you, from `ops_list`.

## 4. Open the UI

```bash
realms local status          # prints the realm URL and canister ids
```

Open the URL and sign in with the local Internet Identity. `realms local invite` prints a code to join as an
administrator with, where the codex has administrators. To make someone who has joined already an admin, copy their principal and run:

```bash
realms local add-admin <principal>
```

The frontends sign in with `@icp-sdk/auth`, which needs an Internet Identity with revocable
sessions (II release-2026-09-11 or later). icp-cli's built-in one (`ii: true`), which `realms
local`, `realms mundus` and the e2e scripts use, has them.

## 5. Iterate

After changing an extension, bump `version` in its `manifest.json`, rebuild its UI if it has one,
and publish again with `--install`:

```bash
realms local publish ./hello --install
```

Stop the network with `realms local stop` (its state is discarded).

## Next

- [Architecture](architecture/README.md): what you just deployed
- [Write an extension](extensions/build-test-publish.md)
- [Write a codex](codices/build-test-publish.md)
