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

Each test blocks something: a merge or a release. Only `daily.yml` blocks nothing, because what it checks changes
without a commit of ours.

| Name | File | What it does | When it runs |
|---|---|---|---|
| [Extension SDK] Release: npm packages | [`publish-extension-packages.yml`](../../.github/workflows/publish-extension-packages.yml) | Stages `@realmsgos/extension-bridge`, `extension-ui` and `create-extension` on npm. | A push to `main` that changes `packages/`, or a package tag (`extension-ui-v*`, …). |
| [GOS] Check: live sites, PyPI, journey, daily | [`daily.yml`](../../.github/workflows/daily.yml) | Opens the production and staging sites in a browser, read-only (`smoke`); installs `realms-gos` from PyPI in a fresh VM and runs the developer onboarding (`install`); runs the gos.earth journey on `main` (`journey`): a visitor signs in on the portal, launches a realm, finishes the setup, members join and vote, the next member lands in a new quarter, then the Alpha invitation gate. | Every day at 05:00; or by hand. |
| [GOS] Publish: signature-check page | [`verify-pages.yml`](../../.github/workflows/verify-pages.yml) | Publishes [`docs/verify/index.html`](../verify/index.html) at `smart-social-contracts.github.io/realms-gos/verify/`, the address the QR code on every journal sheet points to. | A push to `main` that changes that page. |
| [GOS] Release: 1 build | [`release.yml`](../../.github/workflows/release.yml) | Runs "[GOS] Test: everything, per PR", the gos.earth journey, and a check that every submodule pin is a commit on its repository's default branch, on the tagged commit, then builds every release file (realm and marketplace wasms and frontends, the CLI, checksums) and drafts the GitHub release. A final release is built only when they all pass; a release candidate is built anyway, with their results in its draft. | A pushed `v*` tag. |
| [GOS] Release: 2 verify, upload to PyPI | [`release-verify.yml`](../../.github/workflows/release-verify.yml) | Checks the signature on the checksums and every file against them, runs the onboarding with the release's own wheel, then uploads the CLI to PyPI. A red onboarding keeps a final release off PyPI; a release candidate goes anyway. | When the signed release is published. |
| [GOS] Test: everything, per PR | [`ci-pr.yml`](../../.github/workflows/ci-pr.yml) | All at once: lint (`lint`); the Python suites, `tests/ggg`, `tests/backend`, `tests/scripts`, the layered codex library and the sandbox ratchet, with the backend's coverage floors (`backend`); the CLI's and the web app's tests with their coverage floors and the svelte-check ratchet (`unit`); the realm wasm on PocketIC (`realm-wasm`); the whole product on a local network with Casals and the realm's web app in a browser (`e2e`); the marketplace web app's tests, build and a browser check of the build (`marketplace-unit`, `marketplace-smoke`); the developer onboarding in a fresh VM with this checkout's CLI (`vm`). `test` is green only when all of them are. | Every pull request and push to `main`; in a release (called by "[GOS] Release: 1"). |

The steps that two workflows share are composite actions, which the Actions tab does not list:
[`onboarding-vm`](../../.github/actions/onboarding-vm/action.yml) (the `vm`, `install` and PyPI onboarding) and
[`gaas-journey`](../../.github/actions/gaas-journey/action.yml) (the daily journey and the release's).

"Dependency Graph" in the same list is GitHub's own (automatic dependency submission, behind the Dependabot alerts),
not a file in this repository.

A pull request can merge only when `backend`, `lint`, `unit` and `realm-wasm` pass (the "Required checks" rule). The
rule matches them by job name: renaming a workflow is safe, renaming one of those jobs is not. Requiring `test` instead
makes every job of "[GOS] Test: everything, per PR" block a merge.

`ci-pr.yml` compares `github.workflow` with its own name, to tell its own runs from those inside a release
(`tests/scripts/test_workflow_names.py` checks the two agree). Rename the workflow and that string changes with it.

## When one is red

| Name | What it means, and what to do |
|---|---|
| [Extension SDK] Release | A package did not reach npm. Fix and push again, or run it by hand. |
| [GOS] Check: live sites, PyPI, journey, daily | Each red check opens (or updates) one issue and closes it when green: "Live-site smoke is red: production" or "…: staging" (look at the site), "Install from PyPI is red" (run `devenv/devenv.sh run --cli-source pypi`, [devenv/README.md](../../devenv/README.md)), "GaaS journey e2e is red" (the run keeps the browser's screenshots as an artifact; run `scripts/e2e_gaas.sh` locally). |
| [GOS] Publish: signature-check page | The page the journal's QR codes point to may be stale or down. Run it again by hand. |
| [GOS] Release: 1 build | No release files. If a test failed on a final tag, the gate job says which: re-run the failed jobs, or fix it and tag again ([Deployment](../deployment/README.md)). Otherwise fix, then run it by hand with the tag. |
| [GOS] Release: 2 verify | A signature or checksum does not match: nothing goes to PyPI. Run by hand with the tag, it checks again and uploads what PyPI does not have yet. |
| [GOS] Test: everything, per PR | The pull request broke something; the failing job says what. Run the same suite locally ([Testing](testing.md)). |
