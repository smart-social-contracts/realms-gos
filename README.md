<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="src/realm_frontend/static/images/logo_horizontal_white.svg">
    <img alt="Realms" src="src/realm_frontend/static/images/logo_horizontal.svg" width="280">
  </picture>
</p>

# Realms GOS

[Realms GOS](https://realmsgos.org) is a Governance Operating System on the
[Internet Computer](https://internetcomputer.org), designed for communities, from local to
global, to run their government and public administration transparently and verifiably.

Each community runs as a **realm**: its members, departments, votes, treasury, land registry,
licences and courts, held on-chain. Its laws are written as code (**codices**) and its services
come as **extensions** it can add or remove. Every action, from a click in the web app to a passed
proposal, goes through the same permission rules and is logged. A large realm splits into
**quarters** under a capital, and separate realms can link to each other. Realms GOS complies with
the [Generalized Global Governance (GGG)](https://github.com/smart-social-contracts/ggg) standard,
which describes what a GOS does rather than how, so any GGG-compliant system or tool works with it
out of the box.

## Try it

You need Python 3.8+ with [pipx](https://pipx.pypa.io/), and Node.js 22+ with npm (`realms local`
installs [icp-cli](https://github.com/dfinity/icp-cli) through npm the first time). The PyPI
package is `realms-gos`; the package named `realms` is unrelated.

```bash
pipx install --pip-args=--pre realms-gos
realms local start --codex agora    # a realm governed by Agora, on your machine
```

It ends with an address to open and an invitation code that joins one person as an administrator, within a day.
`--codex` takes any [first-party codex](https://github.com/smart-social-contracts/realms-codices) or a folder of your
own. The realm's founder is the local identity, which controls its canisters and counts for nobody in its departments:
`--founder <principal>` names another, as [Getting started](docs/getting-started.md) explains.
[Getting started](docs/getting-started.md) goes on from there, also with a realm you set up step by step.

## Documentation

All documentation is in [`docs/`](docs/README.md):

| | |
|---|---|
| [Architecture](docs/architecture/README.md) | Canisters, operations, authorization, sandboxing, governance, federation, trust |
| [Design choices](docs/architecture/design-choices.md) | The criteria behind the design |
| [GGG](docs/ggg/README.md) | The standard: every entity, operation and rule |
| [Extensions](docs/extensions/README.md) | Build, test and publish an extension |
| [Codices](docs/codices/README.md) | Build, test and publish a codex |
| [Deployment](docs/deployment/README.md) | Releases and the product orchestra |
| [A mundus on your machine](docs/development/mundus.md) | The portal, several linked realms, quarters and simulated people, locally |
| [Contributing](docs/development/contributing.md) | Rules, layout and [testing](docs/development/testing.md) |
| [Glossary](docs/glossary.md) | The terms these pages use |

## Repository

| Path | What |
|---|---|
| [`src/realm_backend`](src/realm_backend) | The realm (Python on [Basilisk](https://github.com/smart-social-contracts/basilisk)) |
| [`src/realm_frontend`](src/realm_frontend) | The realm's web app (SvelteKit) |
| [`src/marketplace_*`](src) | The marketplace canisters |
| [`cli/`](cli) | The `realms` CLI (`realms-gos` on PyPI) |
| [`packages/`](packages) | npm packages for extension UIs |
| [`extensions/`](https://github.com/smart-social-contracts/realms-extensions), [`codices/`](https://github.com/smart-social-contracts/realms-codices) | First-party extensions and codices (submodules) |
| [`ggg/`](https://github.com/smart-social-contracts/ggg) | The GGG standard (submodule) |
| [`tests/ggg`](tests/ggg) | The backend's tests |

Realms that people create are deployed by
[gos-as-a-service](https://github.com/smart-social-contracts/gos-as-a-service); the product
canisters by [Casals](https://github.com/smart-social-contracts/Casals).

## License

[MIT](LICENSE)
