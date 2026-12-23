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
| [CLI] Test: onboarding VM, per PR, weekly | [`devenv.yml`](../../.github/workflows/devenv.yml) | A fresh Ubuntu desktop in a virtual machine does what a new developer does: install the realms CLI, `realms local start`, scaffold an extension and a codex, publish them, press a button in the browser. | Every pull request and push to `main` (the CLI of the checkout); Mondays 04:17 (`pipx install realms-gos` from PyPI); in a release (called by "[GOS] Release: 1" on the commit, and by "[GOS] Release: 2" with the release's own wheel, before PyPI). |
| [Extension SDK] Release: npm packages | [`publish-extension-packages.yml`](../../.github/workflows/publish-extension-packages.yml) | Stages `@realmsgos/extension-bridge`, `extension-ui` and `create-extension` on npm. | A push to `main` that changes `packages/`, or a package tag (`extension-ui-v*`, …). |
| [GaaS] Test: E2E sign-up journey, nightly | [`realms-gaas-e2e.yml`](../../.github/workflows/realms-gaas-e2e.yml) | On a local network, in a browser: a visitor signs in on the portal, launches a realm, finishes the setup, members join and vote, the next member lands in a new quarter; then the Alpha invitation gate. | Every night at 02:37; in a release (called by "[GOS] Release: 1"). |
| [GOS] Check: submodule pins, daily | [`pin-lag.yml`](../../.github/workflows/pin-lag.yml) | Whether the `ggg`, `extensions` and `codices` submodules lag behind their repositories' `main`. | Every day at 05:30. |
| [GOS] Publish: signature-check page | [`verify-pages.yml`](../../.github/workflows/verify-pages.yml) | Publishes [`docs/verify/index.html`](../verify/index.html) at `smart-social-contracts.github.io/realms-gos/verify/`, the address the QR code on every journal sheet points to. | A push to `main` that changes that page. |
| [GOS] Release: 1 build | [`release.yml`](../../.github/workflows/release.yml) | Runs the four test workflows marked *in a release*, and a check that every submodule pin is a commit on its repository's default branch, on the tagged commit, then builds every release file (realm and marketplace wasms and frontends, the CLI, checksums) and drafts the GitHub release. A final release is built only when they all pass; a release candidate is built anyway, with their results in its draft. | A pushed `v*` tag. |
| [GOS] Release: 2 verify, upload to PyPI | [`release-verify.yml`](../../.github/workflows/release-verify.yml) | Checks the signature on the checksums and every file against them, runs the onboarding test with the release's own wheel, then uploads the CLI to PyPI. A red onboarding keeps a final release off PyPI; a release candidate goes anyway. | When the signed release is published. |
| [GOS] Test: E2E whole product, per PR | [`realms-e2e.yml`](../../.github/workflows/realms-e2e.yml) | Builds the whole product on a local network with Casals, puts an extension on the marketplace and runs the realm's web app in a browser. | Called by "[GOS] Test: lint, backend, web, CLI, build" (its `e2e` job) on every pull request and in a release; or by hand. |
| [GOS] Test: lint, backend, web, CLI, build, per PR | [`ci-pr.yml`](../../.github/workflows/ci-pr.yml) | Lint (`lint`); the Python suites, `tests/ggg`, `tests/backend`, `tests/scripts`, the layered codex library and the sandbox ratchet, with the backend's coverage floors (`backend`); the CLI's and the web app's tests with their coverage floors and the svelte-check ratchet (`unit`); packs the realm wasm and checks it on PocketIC (`realm-wasm`); then the E2E above (`e2e`). | Every pull request and push to `main` (lint, backend and unit only on a push); in a release (called by "[GOS] Release: 1"). |
| [GOS] Test: smoke, live sites, daily | [`prod-smoke.yml`](../../.github/workflows/prod-smoke.yml) | Opens the production and staging sites in a browser, read-only, and checks that they load and work. | Every day at 05:00. |
| [Marketplace] Test: frontend, per PR | [`marketplace-frontend.yml`](../../.github/workflows/marketplace-frontend.yml) | The marketplace web app's tests, its build and a smoke check of the build. | Pull requests and pushes to `main` that change the marketplace; in a release (called by "[GOS] Release: 1"). |

"Dependency Graph" in the same list is GitHub's own (automatic dependency submission, behind the Dependabot alerts),
not a file in this repository.

A pull request can merge only when `backend`, `lint`, `unit` and `realm-wasm` pass (the "Required checks" rule), all
four jobs of "[GOS] Test: lint, backend, web, CLI, build". The rule matches them by job name: renaming a workflow is
safe, renaming one of those jobs is not.

Five workflows compare `github.workflow` with their own name, to tell their own runs from those inside a release
(`tests/scripts/test_workflow_names.py` checks the two agree). Rename a workflow and that string changes with it.

## When one is red

| Name | What it means, and what to do |
|---|---|
| [CLI] Test: onboarding | A new developer cannot get started with this CLI (on a pull request) or the released one. Read the failing step ("Run the developer onboarding in a fresh VM"); run `devenv/devenv.sh run` locally ([devenv/README.md](../../devenv/README.md)). |
| [Extension SDK] Release | A package did not reach npm. Fix and push again, or run it by hand. |
| [GaaS] Test: E2E sign-up journey | The portal-to-realm journey broke somewhere. The run keeps the browser's screenshots as an artifact; run `scripts/e2e_gaas.sh` locally. |
| [GOS] Check: submodule pins | Opens (or updates) the issue "Submodule pins lag behind main" and closes it when green. Bump the pin in a pull request, or say in the issue why not. |
| [GOS] Publish: signature-check page | The page the journal's QR codes point to may be stale or down. Run it again by hand. |
| [GOS] Release: 1 build | No release files. If a test failed on a final tag, the gate job says which: re-run the failed jobs, or fix it and tag again ([Deployment](../deployment/README.md)). Otherwise fix, then run it by hand with the tag. |
| [GOS] Release: 2 verify | A signature or checksum does not match: nothing goes to PyPI. Run by hand with the tag, it checks again and uploads what PyPI does not have yet. |
| [GOS] Test: per PR (both) | The pull request broke something; the failing job says what. Run the same suite locally ([Testing](testing.md)). |
| [GOS] Test: smoke, live sites | Opens (or updates) one issue per site, "Live-site smoke is red: production" or "…: staging", and closes it when green. Something on that live site is broken: look at the site. |
| [Marketplace] Test: frontend | The marketplace web app's tests or build broke. |
