# Realms CLI

Command-line tool for Realms GOS: build extensions and codices, run a realm
locally, and deploy realms to the Internet Computer.

## Installation

The package is **`realms-gos`** (the `realms` package on PyPI is unrelated).
Install it with [pipx](https://pipx.pypa.io/), which gives the CLI its own
environment; on Ubuntu 24.04 and Debian 12, plain `pip install` into the
system Python is refused ("externally-managed-environment").

```bash
sudo apt install pipx            # or see pipx.pypa.io for other systems
pipx ensurepath                  # then open a new terminal
pipx install --pip-args=--pre realms-gos
realms --version
```

`--pre` is needed until 0.7.0 is final: the `realms new extension|codex` and
`realms local` commands below ship in the 0.7.0 release candidates.
No clone of the repository is needed.

Requirements: Python 3.8+ and **Node.js 20+ with npm** (extension frontends
are built with npm; `realms local` installs icp-cli through npm on first use).

## Quick Start: a Realm on Your Machine

```bash
realms local start --codex agora     # a realm governed by Agora: prints its address and an admin invitation code
realms local invite                  # another code (an admin code joins one person, within 24 hours)
realms local stop                    # stop it; its data is lost
```

## Quick Start: an Extension and a Codex on a Local Realm

```bash
realms local start                                   # local network + realm from the matching release
realms new extension my-hello-world                  # scaffold, npm install, build
realms new codex my-hello-codex --extension my_hello_world
realms local publish my-hello-world my-hello-codex   # into the local file registry
realms local setup --codex my_hello_codex            # install codex + extensions, launch
realms local call my_hello_world greet '{}'          # "Hello, World!"
realms local status                                  # realm URL and canister IDs
```

Open the realm URL, sign in with the local Internet Identity, join the realm,
and open **My Hello World**: its **Say hello** button shows `Hello, World!`.

After a change: bump `version` in the extension's `manifest.json`, run
`npm run build` in it, then `realms local publish my-hello-world --install`.
`realms local invite` prints a code that joins as an admin, and `realms local add-admin <principal>`
makes a member an admin; `realms local stop` stops the network.

## Commands

`realms --help` lists every command, and `realms <command> --help` its options. The groups:

| Group | What it does |
|---|---|
| `realms local` | A realm on this machine (icp-cli + PocketIC, release canisters) |
| `realms new` | Scaffold an extension or codex project, or create a live realm |
| `realms mundus` | Several realms, deployed (`deploy`) or on this machine (`up`) |
| `realms files` | Publish extensions, codices, branding and releases to a file registry |
| `realms marketplace` | Publish and transfer marketplace listings, or call the marketplace |
| `realms realm` | Call a realm, show its status, manage its quarters |
| `realms registry` | The realm registry of gos-as-a-service: realms, billing, listings |
| `realms db` | Explore a realm's data |
| `realms legislation` | Check the legislation tree of a layered codex |
| `realms domains` | Custom domains of a Casals sheet |

They call canisters through [icp-cli](https://github.com/dfinity/icp-cli)
(`npm install -g @icp-sdk/icp-cli`). `realms db` still calls dfx until its read path moves too.

## Configuration

For the fleet itself (marketplace, file registry, token, NFT, demo realm) see
`casals.json` and `docs/deployment/README.md`; realm manifests live under `examples/demo/`.

## Development Setup

For contributing to the CLI tool:

```bash
git clone https://github.com/smart-social-contracts/realms-gos
cd realms-gos/cli
python -m venv venv
source venv/bin/activate
pip install -e ".[dev]"
```

### Running Tests

```bash
pytest
```

### Code Formatting

```bash
black realms/
isort realms/
```

## Troubleshooting

### Common Issues

**icp not found**
```bash
npm install -g @icp-sdk/icp-cli
```

### Getting Help

- Show available commands: `realms --help`
- Show subcommand help: `realms realm --help`, `realms mundus --help`, etc.
- Check project status: `realms status`

### Provisioning is not a CLI command

The Realms product orchestra (marketplace, fleet file registry, token, NFT,
demo realm) is declared in the repo-root `casals.json` and deployed with
`casals up` from the Casals repo — see `docs/deployment/README.md`. The `realms` CLI
operates realms that exist; it does not mint or destroy canisters.

## GUI alternative: the Package Manager extension

Most extension and codex management actions exposed by this CLI
(`realms extension registry-install`, `realms extension runtime-install`,
`realms extension runtime-uninstall`, `realms codex install`, ...) are
also available to realm administrators directly from the realm's
frontend, via the `package_manager` extension.

The extension provides three tabs (Installed / Browse / Upload) wired
to the same `install_extension*` / `install_codex*` /
`uninstall_extension` / `uninstall_codex` backend endpoints used by this
CLI. Once a realm has the package_manager extension installed, an admin
no longer needs CLI access to the host machine to add or remove
packages — they can do everything through the browser.

See `docs/extensions/README.md` for how extensions are installed and what they may do.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Submit a pull request

## License

MIT License - see LICENSE file for details.

## Support

- 🐛 [Issue Tracker](https://github.com/smart-social-contracts/realms-gos/issues)
