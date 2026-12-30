# Deployment

Three things get deployed, by three different tools:

| What | Where it runs | Tool |
|---|---|---|
| A realm for development | Your machine (PocketIC) | `realms local`: see [Getting started](../getting-started.md) |
| The **product orchestra**: marketplace, fleet file registry, token, NFT | The Internet Computer | [Casals](https://github.com/smart-social-contracts/Casals), from [`casals.json`](../../casals.json) (production) and [`casals.local.json`](../../casals.local.json) (local), driven by [`scripts/up.sh`](../../scripts/up.sh) |
| Realms that people create | The Internet Computer | The GaaS portal ([gos-as-a-service](https://github.com/smart-social-contracts/gos-as-a-service)); each realm is a stand of the GaaS orchestra |

All three install **release artifacts**, not the checkout.

## Releases

A release starts from a tag on main. Nothing writes to main but a merged PR, so the version goes in like any change:

1. **First, when IANA has published a new tz database** (the release fails if it has), run
   `python3 scripts/build_zones.py --release <version>` and commit the result in the version PR: every release
   bundles the time zones of the realm (`src/realm_backend/zonedata`).
2. A version PR sets the version in `version.txt`, `cli/pyproject.toml` and `cli/realms/__init__.py`, and adds the
   release's summary as `.github/release-notes/<tag>.md` (the draft's text; without it the draft has none). Merge it
   on green.
3. Tag the merge commit (`git tag v0.8.2 <merge commit>`), check the tag before anyone sees it
   (`python3 scripts/check_release_tag.py v0.8.2`) and push it (`git push origin v0.8.2`).
4. The tag runs the *Release* workflow ([`.github/workflows/release.yml`](../../.github/workflows/release.yml)), the
   same for a final release and a release candidate. It refuses a tag that is not the version in all three files, or
   not on main, and a final release while its milestone (`0.8.2`) has an open issue labelled `priority: high`: close
   it or move it to a later milestone, then *Re-run failed jobs*
   ([`scripts/check_release_tag.py`](../../scripts/check_release_tag.py)). The issues are read again after the tests. A
   version without a milestone passes, with a warning. Then, on the tagged commit:
   - every test we have runs ([`nightly.yml`](../../.github/workflows/nightly.yml), which includes a pull request's);
   - every submodule pin must be a commit on its repository's default branch
     ([`scripts/check_submodule_pins.py`](../../scripts/check_submodule_pins.py));
   - the files of the release are built, and a new developer's first hour runs in a fresh virtual machine with those
     very files (the CLI's wheel, the realm's backend and page), before anyone else can have them.

   The gate job reads how each did ([`scripts/release_gate.py`](../../scripts/release_gate.py)):
   - **A final release** (`v0.8.3`) gets a draft only when every one passed, including every job inside a test.
     Failed, cancelled and skipped all mean no draft. Nothing skips the gate: re-run the failed jobs (*Re-run failed
     jobs* on the run) or fix it and tag again.
   - **A release candidate** (`v0.8.3-rc1`) gets a draft whatever the tests and the installation say. The draft's text
     ends with a table of every test job, its result and a link to it. Only a wrong tag, submodule pin, tz database
     or build stops it.

   The assets below are then attached to a draft release. It takes about an hour (the GaaS journey is the longest).
   Not in the gate, on purpose: the live sites (`live.yml`), and how far the pins are behind main (`pins` of
   `nightly.yml`).
5. The release key signs the draft's checksum file
   (`scripts/sign-release.sh smart-social-contracts/realms-gos v0.8.2` in
   [smart-social-contracts/.github](https://github.com/smart-social-contracts/.github)), which publishes it. PyPI
   follows by itself: [`release-verify.yml`](../../.github/workflows/release-verify.yml) checks that a run of
   release.yml made the draft past its gate ([`scripts/check_release_run.py`](../../scripts/check_release_run.py)): for
   a final release, a run in which every test passed. It checks the signature and every asset against the checksum
   file, and uploads the CLI's wheel and sdist, the signed files themselves, to PyPI by Trusted Publishing (no
   password; each file goes with a signed attestation), a release candidate as a pre-release. A release whose draft
   was made by hand, or by a release.yml from before the gate, does not go to PyPI. If the upload fails, run *PyPI* by
   hand with the tag: it checks the release again and uploads what PyPI does not have yet.

The upload rests on a one-off setup outside the repository. A fork or a new repository does its own:

- On PyPI, a Trusted Publisher for the `realms-gos` project (Manage → Publishing): owner `smart-social-contracts`,
  repository `realms-gos`, workflow `release-verify.yml`, environment `pypi`.
- On GitHub, an environment `pypi` (Settings → Environments) whose deployment rules allow tags `v*` and the branch
  `main`: a release runs on its tag, a run by hand on main.
- Immutable releases on (Settings → General → Releases). The signature check and the upload download the release
  separately; only an immutable release guarantees that PyPI gets the bytes that were checked.
- No PyPI password anywhere: the `PYPI_API_TOKEN` secret deleted and its token revoked on PyPI. With it gone, this
  workflow is the repository's only way to PyPI.

The workflow can also be run by hand on a tag already pushed, for what a tag cannot say: `allow_stale_tzdata` to
release over a stale tz database. By then the tag push has already started a full run, and a run that makes a draft refuses a tag that has one:
delete the tag's unsigned draft first. Run it on the tag, as its tests test the commit the run is on (a run on main
is refused): `gh workflow run release.yml --ref v0.8.2 -f tag=v0.8.2 -f allow_stale_tzdata=true`.

To try the gate without releasing, run it with `dry_run` on any branch:
`gh workflow run release.yml --ref <branch> -f tag=v0.8.3-rc9 -f dry_run=true`. It runs every test and the gate on
the branch's commit, judged as the tag would be (`-rcN`: a candidate, otherwise a final), builds the files and installs
them (the tag must exist for that: the core extensions come from GitHub at the tag). It skips the tag check (the commit needs neither a tag nor to be on main, but its version files must
say the tag, or the CLI build fails), the check for an existing release, and the draft: nothing is uploaded and no
release is made. release-verify does not count a dry run, as it made no draft.

| Asset | Built by |
|---|---|
| `realm-backend-<tag>.wasm.gz` | `scripts/pack_realm_backend.py --variant production`: the realm for staging and production |
| `realm-backend-test-<tag>.wasm.gz` | `scripts/pack_realm_backend.py --variant test`: for local, and test or demo realms that need test flags and deterministic identities |
| `realm-frontend-<tag>.tar.gz` | `npm run build` in `src/realm_frontend`, packed with `casals bundle` |
| `marketplace-backend-…`, `marketplace-frontend-…` | Basilisk, `npm run build` |
| `token-backend-v0.6.0.wasm.gz` | Copied from that release of [ic-python-token](https://github.com/smart-social-contracts/ic-python-token): its version, not ours (up to v0.8.2 it had our tag) |
| `nft-backend-v0.1.0.wasm.gz` | Copied from that release of [ic-tokens](https://github.com/smart-social-contracts/ic-tokens), likewise |
| `realms_gos-<version>-py3-none-any.whl`, `realms_gos-<version>.tar.gz` | `python -m build cli/`: the CLI, as PyPI gets it |
| `checksums-<tag>.txt` | SHA-256 of the above; `realms local` checks downloads against it |

To build the realm by hand:

```bash
pip install -r requirements.txt                     # pinned: a stale ic-python-db builds a wasm that traps at init
python scripts/pack_realm_backend.py --version v0.9.0  # --variant test for the test build
cd src/realm_frontend && npm run build              # REALMS_BUILD_VARIANT=test for a build with test flags
```

`pack_realm_backend.py` builds the backend on basilisk's plain template, pinned by version and sha256, and fails
unless the wasm exports `read` and `run` ([Operations](../architecture/operations.md)).

It also stamps the version `status` reports: `--version` when given, otherwise `local-<commit>`,
the commit the wasm is packed from. `publish_build.py --from-main` stamps the
`main.<unix_ts>.<sha>` label it publishes under, so a realm's version matches its registry tag, less
the test-variant marker (`status` reports `build_variant`).

The production wasm holds none of the test-only code, and the packer fails if it does
([Build variants](build-variants.md)).

## The product orchestra

A *sheet* says what should exist in one environment: [`casals.local.json`](../../casals.local.json) for
`local`, [`casals.json`](../../casals.json) for `production` (the other environments have their own,
`casals.<env>.json`). They share their stands and differ in the registry rows each environment pins:
local installs the token from ic-python-token, production still from ic-tokens (see
[The token ledger](#the-token-ledger)). The stands:

| Stand | Canisters |
|---|---|
| `marketplace` | `marketplace-backend`, `marketplace-frontend` (served at the marketplace host) |
| `file-registry` | `fleet-file-registry`, `fleet-file-registry-frontend` |
| `token` | `token-backend` |
| `nft` | `nft-backend` |

Each artifact is a row of the sheet's `registry`, sourced from a release (for example
`release:smart-social-contracts/realms-gos@v0.7.0:marketplace-backend-v0.7.0.wasm.gz`) and
optionally pinned by `sha256`. Ship a new version by changing the row. The local sheet alone takes two rows from the
checkout: the marketplace backend and its page, as `local:` rows of what `scripts/up.sh -e local` has just built, so a
local run tests the marketplace of the same commit. The Casals runbook
(`Casals/docs/OPERATIONS.md`) is the reference for every `casals` command.

### One command

[`scripts/up.sh`](../../scripts/up.sh) takes a clean checkout to a converged, populated orchestra.
Every phase is safe to re-run. Publishing submits every listing again, so off local each one leaves the marketplace until
the commander reviews it again: do that at once.

```bash
scripts/up.sh -e local --yes                                   # a local replica (CI does this)
# production: the release's signed files (the tar, its list and the signed checksums, from the release's assets)
scripts/up.sh -e production --identity prod-session \
  --packages-tar packages-<tag>.tar.gz --packages-lock packages-<tag>.lock.json --checksums checksums-<tag>.txt --yes
scripts/up.sh -e production … --publish-only                   # only the catalog changed, same release files
```

| Phase | Does | Skip or narrow |
|---|---|---|
| preflight | Tools, the CLI from this checkout (`pip install -e cli`, on local only), the identity and secrets; off local also the release's files: the checksums file signed by the release key, the tar and the list listed in it with their sha256 | |
| build | Local only: pinned Python deps, the file registry, the backends and frontends. The local sheet takes the realm's and the marketplace's builds; the file registry it installs, as every other file, from a signed release. Off local nothing is built: the sheet takes every file from a release | `--skip-build`, `--build-only` |
| up | `casals up` (locally, through the Casals e2e harness: fresh and idempotent scenarios) | `--publish-only` |
| export | `casals export`: the live canister ids. Ids are never kept in the repo. | |
| domains | `realms domains apply`, when the environment has a DNS provider | `--no-domains` |
| publish | Local: `realms files publish` from the checkout. Off local: `realms files publish-packages` from the release's tar and list. Then `realms marketplace publish` (listings) | `--skip-publish`, `--extensions a,b`, `--codices x` (off local these narrow the listings only) |
| verify | The registry lists namespaces; one marketplace listing is `verified` | |

It needs sibling checkouts of Casals and file-registry (`CASALS_DIR`, `FILE_REGISTRY_DIR`, default
`../Casals`, `../file-registry`). For production also:

| Variable | Why |
|---|---|
| `CASALS_HOME` | Where the first `casals up` wrote `realms-product.production.json` (default `~/.casals`). Without it, `up` sees no conductor. |
| `DFX_HSM_PIN` | The hardware key behind the identity |
| `INFOMANIAK_API_TOKEN` | DNS token for the domains phase on the Infomaniak zones (see [Domains](#domains)). Never commit it. |
| `CLOUDFLARE_API_TOKEN` | Only for an environment whose `dns.provider` is `cloudflare`: Zone:Read and DNS:Edit. Never commit it. |

With a touch-policy hardware key, pass a short-lived session identity made with
`icp identity delegation` (one touch) as `--identity`, not the key itself (runbook: "Hardware
keys").

Off local, `scripts/up.sh` installs and builds nothing, since `DFX_HSM_PIN` is in its environment and an install or a
build runs others' code: install the CLI from this checkout first, in a shell without the PIN
(`python3 -m pip install -e cli`), or it stops. It also needs the release's assets `packages-<tag>.tar.gz`,
`packages-<tag>.lock.json` and `checksums-<tag>.txt` with its signature `checksums-<tag>.txt.asc` beside it
(`--checksums-sig` names another place). Before anything runs it checks, with gpg, that the checksums file carries a
good signature by the release key (`6B7B038DEB77849F1F615E67CA38831314D6AA09`, the key `release-verify.yml` checks;
import it into your keyring once) and lists the tar and the list with the sha256 they have
([`scripts/verify_release_files.py`](../../scripts/verify_release_files.py)). Anything else stops it with nothing built,
deployed or published.

### Content

`casals up` creates canisters; it does not fill them. The sheet grants the **operator**
(`environments.<env>.principals.operator`) what publishing needs, and no reviewer seat: nobody reviews a listing of
their own. A Casals **commander** reviews. The marketplace takes its controllers as reviewers, and the conductor, one of
them, calls `review_packages` for a commander who holds that one call.

| Canister | Grant | So |
|---|---|---|
| `fleet-file-registry` | `grant_publish {namespace: "*"}` | the operator can upload every package |
| `fleet-file-registry` | `grant_publish {namespace: "_approvers"}` to the marketplace | `review_package` can stamp approvals on the registry |
| `marketplace-backend` | `admin_grant_publisher {reviewer: false}` to the operator | the operator holds a developer licence, and no reviewer seat |

The sheets of staging, test, demo and production have these rows and name no reviewer
(`tests/scripts/test_sheet_reviewer_form.py` holds the form).

```json
{
  "method": "admin_grant_publisher",
  "args": {"principal": "$principal:operator", "duration_seconds": 315360000, "note": "operator (sheet)", "reviewer": false},
  "converged_when": {"query": "admin_status", "contains": {"licensed": ["$principal:operator"]}}
}
```

`admin_grant_publisher {reviewer: false}` does not take away a seat the operator already holds, and a row cannot say
"not in the list". On a marketplace that ran before this form (staging, production), the old row left the operator in
the stored reviewers, and it keeps that seat until it is removed. Once the upgrade and the sheet have converged, the
operator (an admin, who may remove a reviewer) removes itself, and `admin_status` must then list nobody under
`reviewers`:

```bash
icp canister call <marketplace-backend> remove_reviewer '("<operator principal>")' -n ic --identity <operator>
icp canister call <marketplace-backend> admin_status '()' --query -n ic --identity <operator>
```

`scripts/up.sh` warns at its end while `admin_status` lists the operator among the reviewers; it removes nobody.

**The commander's call.** Once per orchestra, a commander with full access gives it to the commander who reviews: on
Casals' Operator access page, in the canister calls of their entry, `marketplace-backend` and `review_packages`. The
entry needs the permission `canister.call` too, or full access. Nobody edits their own entry, and Casals 0.8 does not
take the calls from the sheet. The operator can do it from the command line, for the marketplace's stand alone, which
leaves the commander's other entries as they are:

```bash
icp canister call <conductor> grant_set '("{\"scope\": \"stand:marketplace\", \"principal\": \"<commander>\", \"permissions\": [\"canister.call\"], \"calls\": [{\"canister_id\": \"<marketplace-backend>\", \"method\": \"review_packages\"}]}")' -n ic --identity <operator>
```

The call is the short way, not the only one: whoever has full access to Casals, or may create canisters on the
marketplace's stand, can have the conductor act on the marketplace, and so review too. Guard those logins as the
reviewer's: each opens with a hardware key, not with a key kept in a file.

Each release, from the release's signed files:

```bash
python3 scripts/verify_release_files.py --checksums checksums-<tag>.txt \
  --fingerprint 6B7B038DEB77849F1F615E67CA38831314D6AA09 packages-<tag>.tar.gz packages-<tag>.lock.json
realms files publish-packages packages-<tag>.tar.gz --lock packages-<tag>.lock.json -n ic \
  --registry <fleet-file-registry> --identity <operator>
realms marketplace publish -n ic --marketplace <marketplace-backend> --registry <fleet-file-registry> \
  --identity <operator> --packages-lock packages-<tag>.lock.json --reviews-file reviews.json
```

On staging, test, demo and production the fleet registry gets only the packages the release signed: `files
publish-packages` uploads them as the release's tar holds them, after checking them against its list, once the
checksums file is known to carry the release key's signature and to list both. No package comes from the checkout
there, and no codex is published again as `ext/<id>/main`. The one exception is `--branding`: it also publishes the demo
realm branding from the checkout (`realms files publish-branding`), and only when it is given. On a local replica, `realms files publish` uploads the first-party extensions
and codices from the `extensions/` and `codices/` submodules; unchanged files are skipped. `marketplace publish`
creates or updates a listing for each, as the operator, and has the version it lists reviewed. With `--reviews-file` it
writes every review to that file: the commander pastes the text into `review_packages` on Casals' Operator access page
("Your canister calls") and presses Call. The answer must say `"success": true` and count every listing under
`reviewed`; it names the ones refused. With `--reviewer-identity` another key reviews at once. A review names the
package digest the release's list (`packages-<tag>.lock.json`, a release asset) has for it, and the registry records the
approval only if its files have that digest: the form for staging and production. Without `--packages-lock` a review
names the digest of whatever the registry holds at that moment, and the command says so. Without either option the
listings are published and wait for a review; the command prints the `--review-only` command that gives it. A listing is
`verified` only once the registry accepted the approval stamp. Realms check that stamp before installing
([Trust](../architecture/trust-and-registry.md)).

`scripts/up.sh` takes the list as `--packages-lock` (or `PACKAGES_LOCK`), the tar as `--packages-tar` (or `PACKAGES_TAR`)
and the signed checksums as `--checksums`; outside local all three are required, and it writes the commander's text beside the
bindings, as `<orchestra>.<env>.reviews.json`. A local run reviews as `local-reviewer` (`--reviewer-identity` names
another), an icp identity it imports from a public seed (`scripts/local_reviewer_key.py`) and that counts on a local
replica only; your default identity stays as it is.

Realms created through GaaS install from the GaaS orchestra's own file registry, so first-party
packages are published there too.

### Updating

Once built, the orchestra changes by operations, not by re-applying the sheet:

```bash
casals -e production --identity <id> upgrade casals.json --wasm <family>          # a backend
casals -e production --identity <id> upgrade casals.json --content <namespace>    # a frontend bundle
```

#### Realms of the releases up to v0.8.0-rc3

Every release of realms-gos up to `v0.8.0-rc3` runs the realm backend that this one replaced on 25 October 2026 (its code
is `src/realm_backend` at the tag `v0.8.0-rc3`): the same entity names over the same stable memory, with other fields, other types and
other versions, behind another API. This backend cannot read their rows, and nothing converts them: **the realms of
those releases are end of life.** `v0.8.0-rc3` is the last build of that backend, and it gets no fixes.

- **Their upgrade is refused** before any of their rows is read. `post_upgrade` traps with "Upgrade refused, and
  nothing was changed: the realm keeps the release it runs and all of its data. …", the replica rolls the upgrade
  back, and the realm is as it was before the attempt (one that was stopped for the upgrade stays stopped until it is
  started again).
- **The way on is a new realm** on a current release, which the members join and where the realm's records are entered
  again. Nothing imports an old realm's data.
- **Why there is no migration:** it would have to convert some fifty entity types whose fields, types and meanings
  differ, and move the realm, its quarters, its frontend and its extensions to a new API, a new federation protocol and
  a new codex model in one step, by a route nothing tests. When this was decided (November 2026), no production realm
  ran such a release.
- **How a realm is told apart:** every build of this backend writes a `Realm` row with an `id` field when it is
  installed. A release's realm has a `Realm` row without one (v0.3.5 and later), or none that this backend can read
  (the releases before, whose stable memory it reads as empty). Both are refused: without the second rule, such a realm
  would be started over as a new, empty one. The wasm of every release that publishes one (39 of 44 tags) was
  installed and upgraded to this backend: each was refused, and kept its module and its `Realm` row unchanged.
  `tests/deployed/test_upgrade_chain.py` does the same for `REALM_PREVIOUS_RELEASE`.

#### After an upgrade from ic-python-db 0.12

A realm backend built with ic-python-db 0.12 or earlier saved each index list (the members with a status, the votes of
a proposal, a department's proposals) as one JSON array, which every change reads and rewrites whole: about 51 thousand
instructions per id already in the list, so 6.5 billion for each vote on a proposal that has 127,000. 0.13 and later keep
one entry per id, at about 0.6 million per change however long the list is, and convert an array the first time its
index is read. In an update that conversion is kept. In a query it is discarded and paid again by the next query, and
a list of 20,000 ids is past a query's 5 billion instructions.

So the controller of an upgraded realm converts its lists once, before members read them, by calling the operation
`db_convert_indexes` (`run`, no arguments) again and again until its reply says `"done": true`. A call converts at most
10,000 ids (`ids` changes that, up to 140,000), about 2.5 billion instructions, and looks at no more than 20,000 index
entries, about 0.8 billion. A list is converted whole, and a list longer than `ids` uses its call up: measured on 127,000
ids it took 31.1 and 32.5 billion instructions (245 to 256 thousand per id), so an update, which has 40 billion,
converts a list of up to about 155,000 ids. A list over 140,000 ids is skipped and named in the reply's `refused`
(and in every later reply): nothing in this release converts it, and reading it in an update would run out of
instructions too, but the other lists are converted and the walk still ends. The realm remembers how far it got and when
it is done: a call after that, and every call on a realm created by this release, answers at once without reading the
index entries.

**This is one way.** Once a release with ic-python-db 0.13 or later has run on a realm, it has converted lists, and a
release before 0.13 reads them as empty: `count_by` answers 0 and `find_by` answers `[]`. Do not downgrade a realm that
has run it; restore from a backup instead.

#### The tag lists of proposals, after every upgrade

`proposal_list` with `tags` reads one list of proposal ids for each tag (`_fi:Proposal:tags:<tag>`, the tag with `%` and `|`
written `%25` and `%7C`), so a page costs what its proposals cost whatever the realm holds. `Proposal.set_tags` keeps the lists, and `_tag_lists@<id>` beside them: the
tags each proposal is on the lists of.

After **every** upgrade the realm puts its proposals on the lists of their tags again, by itself: `post_upgrade` does the
first 200 and a timer chain the next 200 a message (about a billion instructions each), then notes `tag_index` in the
realm's `manifest_data`. There is nothing to call. It does so every time, not once, because a realm rolled back to a release
that kept no such lists, and upgraded again, would otherwise trust lists that release left wrong: what it filed is on none,
what it re-tagged is on the old ones. The pass takes a proposal off the lists it is on and no longer belongs to, so
the lists are exact when it is done. Until it is noted, `proposal_list` with `tags` answers by reading the proposals a page
at a time, as the release before did: right, but slow, and a page can be short or empty, so a client follows `next`. An
upgrade in the middle starts the pass again. A realm of 10,000 proposals spends about 50 billion instructions on it per
upgrade, over 50 messages.

### The legal texts

No legal text is in the code. A controller of `marketplace-backend` sets the three that realmsgos.org shows, and the standard
join screen of the realms, at any time and without a release:

| Method | Text | Shown |
|---|---|---|
| `set_terms` | Terms of Use | `/terms` |
| `set_privacy` | Privacy Policy | `/privacy` |
| `set_developer_terms` | Developer Terms, with the line `☐ ` to tick | `/developer-terms`; the box, before asking for a license and before publishing |
| `set_join_screen` | the standard join screen, with the line `☐ ` to tick and optionally `Button: …` | before joining a realm that has none of its own |

Copy the text from Google Docs with Edit > Copy as Markdown and paste it, with no JSON or quotes, on `/commanders` of this
orchestra's Casals (`casals.realmsgos.org` in production). The format, the way through the committee and how to undo a change
are those of the platform's texts: "The legal texts" in
[gos-as-a-service](https://github.com/smart-social-contracts/gos-as-a-service/blob/main/docs/OPERATIONS.md).

The backend keeps only the text in use, and of every change the date and the text's SHA-256 (`changes`). The old wording stays
in Google Docs, under File > Version history.

gos.earth shows the Terms of Use and the Privacy Policy too, from its own copy in the platform's `realm-registry-backend`. So
set a change of either one twice, then check from outside, as anyone can, that both copies are the same:

```sh
checksum() {
  icp canister call "$1" get_legal_text "(\"{\\\"doc\\\": \\\"$2\\\"}\")" -n ic --query |
    sed -n 's/.*\\"sha256\\": *\\"\([0-9a-f]\{64\}\).*/\1/p'
}
for doc in terms privacy; do
  a=$(checksum <marketplace-backend> $doc) b=$(checksum <realm-registry-backend> $doc)
  [ -n "$a" ] && [ "$a" = "$b" ] && echo "$doc: the same" || echo "$doc: NOT the same, or not set"
done
```

Until a text is set, its page says that it has not been published, and nobody is asked to accept anything. So upgrade the
backend and set the texts before the page of the same release goes live.

**The join screen** is what people accept before they join a realm. A realm without one of its own, as every new realm is,
shows the standard one of its marketplace, so one call changes it for all of them. Such a realm can also name another
marketplace, or none (`realm_configure_infrastructure`), and then shows that one's text, or nothing.

To give a realm its own, whatever its marketplace, a controller of its backend, such as the platform's Casals, calls
`set_join_screen` on the realm's capital, with at most 20,000 bytes. Each quarter then takes its own copy. It can be
replaced, not removed: a realm that had one and joins a capital that has none keeps it, until one is set on the capital.
Anyone reads it, and the checksum and date of every change, with `read("join_screen", "{}")`; the standard one with the
marketplace's `get_legal_text("{\"doc\": \"join\"}")`.

### The token ledger

The realm's treasury reads only the standard ICRC-1 transfer result, `variant { Ok : nat; Err : TransferError }`.
That is what [ic-python-token](https://github.com/smart-social-contracts/ic-python-token) (v0.6.0 and later)
answers. The older [ic-tokens](https://github.com/smart-social-contracts/ic-tokens) ledger answers with
`record { success; block_index; error }`, which the treasury reads as *unconfirmed*. Every payout on such a
ledger therefore stays `unconfirmed`: its tokens may have left, so it is never refunded and never booked as paid,
and nothing reverts it.

A payout whose ledger call has no answer (a reject, a timeout among them) is `unconfirmed` too. It carries its id as
memo and the second it went out as `created_at_time`, so that a ledger that knows a repeat says so. `transfer_revert`
then looks for it in the ledger's ICRC-3 log (`icrc3_get_blocks`), back to before it was sent, as the realm's transfer
of its amount with its id as memo, whatever account the payee has now.
- If its block is there, the payout is completed and nothing is given back.
- If the log shows it is not there, the money goes back to its fund, but only once ten minutes have passed since it
  went out, when no answer can come any more.
- A log that cannot be read completely decides nothing: a ledger without ICRC-3 (ic-python-token until its next
  release), a part it has archived or does not give, or a block in a form the realm does not read. A person who
  checked the ledger then states what they saw, in the same `transfer_revert`: `block`, the block it arrived in
  (checked against the log where the log shows that block), or `not_there: true`. The fund's owner decides it, as any
  revert, and the audit log keeps the statement.
- A payout the release before left `pending` is reverted as before.

A fiscal period does not close while it holds an unconfirmed payout: settle each first.

**Rule: do not install a `realm_backend` with this treasury on a realm whose token ledger is still ic-tokens.**

A ledger cannot be moved by upgrading it. Tested on PocketIC: after upgrading the same canister from the
ic-tokens v0.1.0 wasm to the ic-python-token v0.6.0 wasm, the total supply, the owner, every balance and the
transaction history were gone, and the ledger answered `Err` to a transfer because every balance was zero. (An
upgrade between two builds of the same wasm keeps all of them.) Upgrading in place is tracked in
[ic-python-token#4](https://github.com/smart-social-contracts/ic-python-token/issues/4).

There is no live ledger to migrate: the ic-tokens ledgers once deployed for production, demo and test no longer
exist on the Internet Computer. Each environment gets a fresh ic-python-token ledger at its next build. The realms
on staging still use ic-tokens ledgers and keep the earlier `realm_backend` release until they get a fresh ledger
([#452](https://github.com/smart-social-contracts/realms-gos/issues/452)). The order of operations is:

1. Create the ledger: an ic-python-token canister (`token-backend` of `casals.local.json`), installed with the
   environment's init argument. The deployer holds the whole supply.
2. Point the realm at that ledger.
3. Only then install the `realm_backend` release that carries this treasury.

The production, staging, demo and test sheets still pin the ic-tokens `token-backend@0.1.0`. Repoint a sheet's row at
ic-python-token (as `casals.local.json` does) before that environment's next build, or the build creates another
ic-tokens ledger ([#452](https://github.com/smart-social-contracts/realms-gos/issues/452)). Land NFTs and
credentials do not work with the shipped NFT ledger, ic-tokens `nft-backend` 0.1.0, which takes another mint
argument and cannot transfer or freeze a token: they wait for its next release.

A long-lived local replica that already has the `realms-product` orchestra would get its `token-backend` upgraded in
place by `scripts/up.sh -e local` and lose its balances (see above). Use a fresh replica, the default.

### Domains

```bash
realms domains check casals.json -e production      # read-only; exit 1 on drift
realms domains apply casals.json -e production      # DNS records → IC gateway registration → HTTP 200
realms domains apply casals.json -e production --dry-run   # Infomaniak: print the DNS changes, write nothing
```

`apply` is idempotent. For a re-created frontend, run it **before** removing the old canister: the
gateway checks the new canister's `/.well-known/ic-domains`, and the old one going away is what
takes the site down.

#### DNS at Infomaniak

`gos.earth`, `realmsgos.org` and `ic-casals.tech` are hosted at Infomaniak; an environment on them has
`"dns": {"provider": "infomaniak", "zone": "<zone>", "token_env": "INFOMANIAK_API_TOKEN", "ttl": 60}`
(`zone` is required; the TTL cannot be below 60). `realmsgos.dev` stays on Cloudflare for its tunnels.

For each host, `apply` makes sure the zone holds:

| Record | Value |
|---|---|
| `CNAME <host>` | `<host>.icp1.io` |
| `TXT _canister-id.<host>` | the frontend canister id |
| `CNAME _acme-challenge.<host>` | `_acme-challenge.<host>.icp2.io` |

An apex host (the host equals the zone) cannot be a CNAME at Infomaniak, so it gets two A records,
`185.63.149.247` and `85.232.245.174`: the addresses every IC gateway name (`icp1.io`, `icp0.io`,
`boundary.dfinity.network`) resolved to on 16 Dec 2026 (`dig +short A icp1.io`), both of which serve HTTPS. The set
has moved twice. The tool once wrote `195.5.171.242`, which accepted no connection on any port, so a browser that
tried it first stalled for 30 to 45 seconds before falling back; and until 16 Dec 2026 it wrote the single address
`212.71.124.188`, which stopped accepting connections between 14 and 16 Dec. Run `dig` again before changing
`APEX_ADDRESSES` in `cli/realms/cli/infomaniak.py`. A zone that still holds an old address on its apex has it
rewritten in place to a missing new one, and `apply` reports the change (`212.71.124.188 -> 185.63.149.247`). Once
both new addresses are there, any further address on the apex is reported ("left other value(s) alone") and has to
be deleted by hand in the manager. A record that holds a stale value (a re-minted canister id, say) is updated in
place. Nothing is ever deleted: Infomaniak records carry no owner, so any other record on the same name is
left alone and reported, and a stray second `_canister-id` TXT has to be removed by hand in the manager
(the IC rejects a domain with two).

**The token.** In the Infomaniak manager open *API tokens*
(<https://manager.infomaniak.com/v3/ng/profile/user/token/list>) → *Create a token*, and give it the
scopes `dns:read` and `dns:write` (the "DNS" permission of the account's domains) and nothing else. Name it
after its use (e.g. `realms-domains`). Export it in the shell that runs `scripts/up.sh` or
`realms domains apply`:

```bash
export INFOMANIAK_API_TOKEN=...   # never commit it, never put it in a sheet
```

The sheet's `token_env` names the variable, not the token. Run `--dry-run` first: it reads the zone and
prints `created` / `updated` / `unchanged` per record without writing or registering anything.
