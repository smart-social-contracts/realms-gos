# The GitHub workflows

Six, each answering one question. Times are UTC.

| Name | File | What it does | When it runs |
|---|---|---|---|
| PR | [`pr.yml`](../../.github/workflows/pr.yml) | *Can this change go in?* Lint (`lint`); the Python suites with the backend's coverage floors (`backend`), and the GGG suite again through its public methods (`ggg-strict`); the CLI's and the web app's tests with theirs (`unit`); the packed realm wasm on PocketIC, on four machines (`realm-wasm`); and in a browser, a founder creates a realm, a second person joins, a poll and a payment are voted (`browser`). Ten minutes or less. | Every pull request; `main` after every merge; every night; in a release. |
| Nightly | [`nightly.yml`](../../.github/workflows/nightly.yml) | *Does everything work, all together?* All of PR; the whole product built by Casals, and every browser test (`browser`); the gos.earth sign-up journey (`gaas`); a new developer's first hour in a virtual machine (`onboarding`); the marketplace page (`marketplace`); a sandboxed extension's frame in Chromium and Firefox (`frame`). Also whether the submodules lag their repositories (`pins`). | Every night at 02:37, on `main`; in a release; by hand on a branch. |
| Live sites | [`live.yml`](../../.github/workflows/live.yml) | *Do the sites people use work now?* Opens production and staging in a browser, read-only (`smoke`); on Mondays installs the CLI that PyPI serves in a virtual machine (`install`). Publishes the [signature-check page](../verify/index.html) when `main` changes it (`page`). | Every day at 05:00. |
| Release | [`release.yml`](../../.github/workflows/release.yml) | *Is this version good to give out?* Every test of Nightly on the tagged commit, the submodule pins and the time zones; builds every file of the release, installs those very files in a virtual machine, and drafts the GitHub release. The same for a final release and a release candidate. | A pushed `v*` tag. |
| PyPI | [`release-verify.yml`](../../.github/workflows/release-verify.yml) | Checks that Release made the draft past its gate, the signature on the checksums and every file against them, then uploads the CLI. | When the signed release is published. |
| npm | [`publish-extension-packages.yml`](../../.github/workflows/publish-extension-packages.yml) | Stages `@realmsgos/extension-bridge`, `extension-ui` and `create-extension` on npm. | A push to `main` that changes `packages/`, or a package tag (`extension-ui-v*`, …). |

PyPI and npm know the last two by file name (Trusted Publishers): do not rename those files. "Dependency Graph" in the
same list is GitHub's own, not a file in this repository.

A pull request can merge into `main` only when the job `PR` of the workflow PR passes, and it passes only when every other job of
that workflow did. A new job there counts once it is in that job's `needs`.

Release calls Nightly, and Nightly calls PR. A called workflow sees its caller's name and ref, so both take an input,
`called`, true by default: it keeps their runs apart and their issues for the nights.
[`.github/actions/onboarding`](../../.github/actions/onboarding/action.yml) is the virtual machine that Nightly, Live
sites and Release share.

To watch the browser tests of a run (PR, Nightly, Live sites or Release), `scripts/run_video.py <the run's address>`
joins their videos into one, each test under its name and result; `--failed` takes only the failed ones.

## When one is red

| Name | What it means, and what to do |
|---|---|
| PR | The pull request broke something, or on `main` two merged ones broke each other (no issue is opened: the cross is on the merge); the failing job says what. Run the same suite locally ([Testing](testing.md)); the browser's is `scripts/e2e_basic.sh`, and its videos are the artifact `basic-journey`. |
| Nightly | Keeps the issue "The night is red" open, with the failed jobs, and closes it when green. The screenshots and videos are artifacts of the run. Locally: `scripts/e2e_ui.sh`, `scripts/e2e_gaas.sh`, `devenv/devenv.sh run`. Lagging submodules have an issue of their own, "Submodule pins lag behind main", and do not turn the night red. |
| Live sites | Keeps an issue open per site, "Live-site smoke is red: production" or "…: staging", or "A new developer cannot install the CLI from PyPI". Look at the site. |
| Release | The job "Every test of the commit passed" says which test failed. A final release gets no draft: re-run the failed jobs, or fix it and tag again ([Deployment](../deployment/README.md)). A release candidate gets its draft with a table of the failures, unless a submodule pin, the tag, the time zones or the build is wrong. |
| PyPI | A signature or a checksum does not match, or Release did not make that draft: nothing goes to PyPI. Run by hand with the tag, it checks again and uploads what PyPI does not have yet. |
| npm | A package did not reach npm. Fix and push again, or run it by hand. |
