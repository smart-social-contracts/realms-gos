# The GitHub workflows

Every workflow's name has three parts: **[product] purpose: details**.

- **Product:** what it is about: `CLI` (the `realms` command), `Extension SDK` (the npm packages for extension UIs),
  `GaaS` (the gos.earth portal, gos-as-a-service), `GOS` (the realm and this repository as a whole), `Marketplace`.
- **Purpose:** one of four words. **Test** runs our code and fails if it is wrong. **Check** looks at something outside
  our code. **Release** builds or uploads a release. **Publish** puts a page online.
- **Details:** what exactly, then when it runs: *per PR*, *daily*, *nightly*, *weekly*.

GitHub lists workflows alphabetically, so each product's workflows sit together in the Actions tab. Times below are
UTC; in winter, Central European Time is one hour later.

## Each workflow

| Name | File | What it does | When it runs |
|---|---|---|---|
| [CLI] Test: onboarding VM, weekly | [`devenv.yml`](../../.github/workflows/devenv.yml) | A fresh Ubuntu desktop in a virtual machine does what a new developer does: `pipx install realms-gos`, `realms local start`, scaffold an extension and a codex, publish them, press a button in the browser. | Mondays 04:17; on a push to `main` that changes `cli/`, `devenv/` or `packages/create-extension/`; after each release (called by "[GOS] Release: 2"). |
| [Extension SDK] Release: npm packages | [`publish-extension-packages.yml`](../../.github/workflows/publish-extension-packages.yml) | Stages `@realmsgos/extension-bridge`, `extension-ui` and `create-extension` on npm. | A push to `main` that changes `packages/`, or a package tag (`extension-ui-v*`, …). |
| [GaaS] Test: E2E sign-up journey, nightly | [`realms-gaas-e2e.yml`](../../.github/workflows/realms-gaas-e2e.yml) | On a local network, in a browser: a visitor signs in on the portal, launches a realm, finishes the setup, members join and vote, the next member lands in a new quarter; then the Alpha invitation gate. | Every night at 02:37. |
| [GOS] Check: submodule pins, daily | [`pin-lag.yml`](../../.github/workflows/pin-lag.yml) | Whether the `ggg`, `extensions` and `codices` submodules lag behind their repositories' `main`. | Every day at 05:30. |
| [GOS] Publish: signature-check page | [`verify-pages.yml`](../../.github/workflows/verify-pages.yml) | Publishes [`docs/verify/index.html`](../verify/index.html) at `smart-social-contracts.github.io/realms-gos/verify/`, the address the QR code on every journal sheet points to. | A push to `main` that changes that page. |
| [GOS] Release: 1 build | [`release.yml`](../../.github/workflows/release.yml) | Builds every release file (realm and marketplace wasms and frontends, the CLI, checksums) and drafts the GitHub release. | A pushed `v*` tag. |
| [GOS] Release: 2 verify, upload to PyPI | [`release-verify.yml`](../../.github/workflows/release-verify.yml) | Checks the signature on the checksums and every file against them, uploads the CLI to PyPI, then runs the onboarding test against it. | When the signed release is published. |
| [GOS] Test: backend unit, per PR | [`tests.yml`](../../.github/workflows/tests.yml) | The Python suites: `tests/ggg`, `tests/backend`, `tests/scripts`, the layered codex library, the sandbox ratchet. Its job `backend` is required. | Every pull request, every push to `main`. |
| [GOS] Test: E2E whole product, per PR | [`realms-e2e.yml`](../../.github/workflows/realms-e2e.yml) | Builds the whole product on a local network with Casals, puts an extension on the marketplace and runs the realm's web app in a browser. | Started by "[GOS] Test: lint, web, CLI, build" after its lint and unit jobs pass; or by hand. |
| [GOS] Test: lint, web, CLI, build, per PR | [`ci-pr.yml`](../../.github/workflows/ci-pr.yml) | Lint; the web app's and the CLI's tests; packs the realm wasm and checks it on PocketIC; then the E2E above. Its jobs `lint`, `unit` and `realm-wasm` are required. | Every pull request. |
| [GOS] Test: smoke, live sites, daily | [`prod-smoke.yml`](../../.github/workflows/prod-smoke.yml) | Opens the production and staging sites in a browser, read-only, and checks that they load and work. | Every day at 05:00. |
| [Marketplace] Test: frontend, per PR | [`marketplace-frontend.yml`](../../.github/workflows/marketplace-frontend.yml) | The marketplace web app's tests, its build and a smoke check of the build. | Pull requests and pushes to `main` that change the marketplace. |

"Dependency Graph" in the same list is GitHub's own (automatic dependency submission, behind the Dependabot alerts),
not a file in this repository.

A pull request can merge only when `backend`, `lint`, `unit` and `realm-wasm` pass (the "Required checks" rule).

## When one is red

| Name | What it means, and what to do |
|---|---|
| [CLI] Test: onboarding | A new developer cannot get started with the released CLI. Read the failing step ("Run the developer onboarding in a fresh VM"); run `devenv/devenv.sh run` locally ([devenv/README.md](../../devenv/README.md)). |
| [Extension SDK] Release | A package did not reach npm. Fix and push again, or run it by hand. |
| [GaaS] Test: E2E sign-up journey | The portal-to-realm journey broke somewhere. The run keeps the browser's screenshots as an artifact; run `scripts/e2e_gaas.sh` locally. |
| [GOS] Check: submodule pins | Opens (or updates) the issue "Submodule pins lag behind main" and closes it when green. Bump the pin in a pull request, or say in the issue why not. |
| [GOS] Publish: signature-check page | The page the journal's QR codes point to may be stale or down. Run it again by hand. |
| [GOS] Release: 1 build | No release files. Fix, then run it by hand with the tag. |
| [GOS] Release: 2 verify | A signature or checksum does not match: nothing goes to PyPI. Run by hand with the tag, it checks again and uploads what PyPI does not have yet. |
| [GOS] Test: per PR (all three) | The pull request broke something; the failing job says what. Run the same suite locally ([Testing](testing.md)). |
| [GOS] Test: smoke, live sites | Opens (or updates) one issue per site, "Live-site smoke is red: production" or "…: staging", and closes it when green. Something on that live site is broken: look at the site. |
| [Marketplace] Test: frontend | The marketplace web app's tests or build broke. |
