# Testing

| Suite | Where | Runs | Needs |
|---|---|---|---|
| Backend | [`tests/ggg/`](../../tests/ggg) | Every operation, Cedar, the sandbox, codices, against an in-memory realm | Python 3.10, `cedarpy` |
| Source scans and contracts | [`tests/backend/`](../../tests/backend) | Build variants, the codex package contract, extension manifests and sidebar labels, local-time arithmetic, the marketplace canister | Python 3.10 |
| Codex hooks | `codices/tests/` | Each first-party codex's hooks against canned reads | Python |
| Frontend | [`src/realm_frontend/`](../../src/realm_frontend) | Unit tests (Vitest), browser tests (Playwright) | Node |
| CLI | [`cli/tests/`](../../cli/tests) | The `realms` CLI | Python |

## Backend

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt cedarpy pytest
pytest tests/ggg -q                     # about 260 tests, a few seconds
pytest tests/ggg/test_treasury.py -q    # one area
```

No canister and no network: [`conftest.py`](../../tests/ggg/conftest.py) swaps the chain for
[`fake_chain.py`](../../tests/ggg/fake_chain.py) and runs the real Cedar policies with `cedarpy`.
Each test starts from an empty database.

### The pieces

**[`world.py`](../../tests/ggg/world.py)** builds the spec's running example, Agora: the
departments, the people (`alice`, `bob`, `dana`, `carla`, `dr-ana`, `elena`, `mallory`), their
seats, two organizations, funds and the `REALM` token. `ctl` is the canister's controller.

```python
world.build()                                    # Agora, in setup
world.policy(Department["Finance"], 2, 3)        # a 2-of-3 policy on Finance
```

**[`kit.py`](../../tests/ggg/kit.py)** calls operations exactly as the canister does (JSON in, JSON
out, through Cedar):

| Helper | Does |
|---|---|
| `call(op, caller, **args)` | The reply, whatever it is |
| `ok(op, caller, **args)` | The reply; fails the test unless `ok` |
| `denied(op, caller, **args)` | The error text; fails the test if it succeeded |
| `later(seconds)` | Moves the clock |
| `rows(Entity)` | Every row, to check results (never in canister code) |

**`fake_chain.state`** holds the caller, the controllers, the clock and the calls to other
canisters. Set `state["replies"][(canister, method)]` to answer one.

### A test

From [`test_justice.py`](../../tests/ggg/test_justice.py). `agora()` builds the world plus courts,
and `trial()` takes a dispute to a verdict; both are helpers in that file.

```python
def test_story_mallorys_fine():
    a = agora()
    fine = {"target": "User:mallory", "kind": "fine", "amount": 500, "symbol": "REALM"}
    case, v = trial(a, "alice", "mallory", "Spam", [fine])
    pen = Verdict[v].penalties[0].id
    assert "not final" in denied("penalty_execute", "dana", penalty=pen)
    later(15 * DAY)
    ok("verdict_finalize", "elena", verdict=v)
    denied("penalty_execute", "mallory", penalty=pen)
    denied("penalty_execute", "alice", penalty=pen)
    inv = ok("penalty_execute", "dana", penalty=pen)["invoice"]
    i = Invoice[inv]
    assert (i.payer, i.amount, i.symbol, i.reason) == ("User:mallory", 500, "REALM", f"Penalty:{pen}")
    assert i.due_at == fake_chain.now() + 30 * DAY and Penalty[pen].status == "executed"
    assert "executed" in denied("penalty_execute", "dana", penalty=pen)
```

Write tests as stories in the running example: who does what, and what the realm allows. When a
test needs a new person or seat, add it to `world.py` and to the spec's example.

### Spec and rules

Two files check the code against rules rather than behaviour:

- [`test_spec.py`](../../tests/ggg/test_spec.py): the operations match
  [`spec.md`](../ggg/spec.md), both ways. See [Contributing](contributing.md#the-spec-comes-first).
- [`test_canister_rules.py`](../../tests/ggg/test_canister_rules.py): rules the canister imposes.
  See [Contributing](contributing.md#rules-for-the-backend).

## Codex hooks

```bash
cd codices
REALM_BACKEND=../src/realm_backend pytest tests -q
```

`REALM_BACKEND` defaults to the realms-gos checkout the submodule is in. The pattern is shown in
[Build, test, publish a codex](../codices/build-test-publish.md#2-test-the-hooks-alone).

## Frontend

```bash
cd src/realm_frontend
npm install
npm run check          # svelte-check (types)
npm run test:unit      # Vitest
npm run test:e2e       # Playwright
```

### The gos.earth journey

One command builds the realm, brings a local GaaS stack up and plays the whole journey in a browser: a visitor
signs in on the portal, launches a realm (Alpha: credits, no payment), the founder finishes the setup wizard,
members join through the Terms, a member files a proposal through the voting form, the members vote it and the
realm's next quarter through, and the next member lands in the new quarter. A second test launches another realm and
checks it is live only once its frontend serves (gos-as-a-service#58). The same command then puts the registry in
Alpha mode (invitation codes, no card billing) and plays the portal as an Alpha visitor sees it: the invitation gate,
codes that are refused, a code that activates the account, no card payment, and a realm launched for its price in
credits. [`src/realm_frontend/tests/gaas/README.md`](../../src/realm_frontend/tests/gaas/README.md) lists the specs.

```bash
scripts/e2e_gaas.sh                 # the stack about 30 minutes, the scale spec about 16, the Alpha spec about 4
SKIP_STACK=1 scripts/e2e_gaas.sh    # the stack is already up: fresh vouchers and codes, and the specs only
```

It needs sibling checkouts of Casals, file-registry and gos-as-a-service, both Casals and gos-as-a-service at main
(or `CASALS_DIR`, `FILE_REGISTRY_DIR`, `GAAS_DIR`), and the tools of [`scripts/local_up.sh`](../../scripts/local_up.sh).
It builds in those checkouts (`.basilisk`, `node_modules`, `dist`, regenerated `.did` files in gos-as-a-service), so
use clean ones. Every test records screenshots and video into `src/realm_frontend/test-results/gaas`, and the HTML report is in `playwright-report/gaas`. A step the
spec had to repeat (a reloaded join page) is a `workaround` annotation in the report. The job `gaas` of [`nightly.yml`](../../.github/workflows/nightly.yml) runs the same script every night and in a
release, and uploads both folders.

### The release video

One spec plays a release rehearsal and films the platform's own pages: portal, new realm, second member, vote,
marketplace, AI assistant, upgraded realm and a treasury payment. The same spec runs on a local stack and on staging;
only the JSON file differs. A scene that lacks an input is "not run", with the reason.

```bash
cd src/realm_frontend
JOURNEY_JSON=one.json npx playwright test -c playwright.release.config.ts journey.spec.ts
JOURNEY_JSON=two.json npx playwright test -c playwright.release.config.ts journey.spec.ts
../../scripts/release_video.py OUT1 OUT2 --result result.json --staging-pass staging_pass.py --video release.mp4
```

Fields of the JSON file ([`target.ts`](../../src/realm_frontend/tests/release/target.ts)). A key is the path of a file
(PEM, hex seed or seed phrase), or `{"session": ..., "delegation": ...}`: a throwaway key's file and the chain
`icp identity delegation sign` printed for it, so an account's own key stays where it is.

- `out`: a new folder for this sitting. `scenes`: the ones to film, by the words before the colon; all when left out.
- `network_url`, `portal_url`, `marketplace_url`, `token_ledger`; `browser_args`: extra arguments for Chromium.
- `versions` (always): pages (`url`) that have to name a `version`, filmed first in every sitting. `realm_version`: what
  every realm filmed must run.
- `invitation_code` (unused), `realm_name` (new) and `codex` (Agora when left out) make the realm. `founder_key` and
  `member_key` are its people, made for the sitting when left out. With both, `realm_url` films more scenes in a realm
  made earlier.
- `payer_key` pays the new treasury (give both people's keys too); on a ledger in test mode, `mint: true` does.
- `assistant: true` asks the AI assistant a question in the portal, on the realm's page, in its treasury, on a proposal
  and with a law's Explain button. Any answer passes. Staging only: a local platform has no assistant.
- `upgraded`: `url` in the portal, a member's `key`, and what has to be there still: `members`, a `proposal` with its
  `yes` and `no` votes, and the `balance` as the vault writes it (whoever holds `key` needs `treasury.view` for that).

An `out` folder keeps `journey.json` (each scene's result) and the uncut `recordings`. The script prints the video's
length and sha256, and refuses more than 10 minutes. A scene filmed twice shows its latest take, and the end card says
how the earlier ones ended. A visit shows from its first caption on, which says how much came before. Before a caption
or a click, the film waits until the page has loaded (10 seconds at most) and one second more; a ring marks each
click, a page longer than the screen is scrolled to its end the first time it shows, and the browser's address is on
top. The title names the versions a scene checked; a video filmed on a local platform says so. Invitation codes and
email addresses are masked in every recording, but not in the address, where a realm's own invitation shows. Each new
realm needs an unused invitation code and a new name.

## In CI

[The GitHub workflows](ci.md) lists every workflow, when it runs and what to do when it is red.

[`pr.yml`](../../.github/workflows/pr.yml) runs on every pull request to `main` or a `feat/**` branch, on `main` after
every merge and every night, and in a release. Its `backend` job is the unit gate: it needs no secrets and no replica, and is the one place
these suites run: `tests/ggg` (with `cedarpy`, once through each operation's `ggg_` method, with coverage floors),
`tests/backend`, `tests/scripts`, the layered codex library (`cli/tests/test_legislation*.py`, with the pinned Cedar
tools), the extension sandbox ratchet and the generated GGG methods and zone data, then a coverage floor for all of
`src/realm_backend`. `tests/backend/marketplace` runs in the realm's environment, not on the marketplace's own pins
(`src/marketplace_backend/requirements.txt`). Its `unit` job runs the CLI tests and every realm frontend test file, each
with a coverage floor, and the svelte-check ratchet (`npm run check:ratchet` in `src/realm_frontend`, against
`svelte-check-baseline.json`); `lint`, the packed wasms on PocketIC (`realm-wasm`) and six browser tests
(`browser`, which is [`scripts/e2e_basic.sh`](../../scripts/e2e_basic.sh)) complete it. The rest of the browser tests
run every night ([`nightly.yml`](../../.github/workflows/nightly.yml)). `scripts/loc_budget.py` is not in CI
yet. Run the unit gate before a pull request:

```bash
pip install -r requirements.txt -e cli/ cedarpy==4.12.2 ic-py==1.0.1 pytest
pytest tests/ggg -q && pytest tests/backend -q
```

`tests/backend` held the suite of the previous backend until realms-gos#513 removed it; that code is
`src/realm_backend` at the tag `v0.8.0-rc3`, and the tests that checked it are in the history before that change.
