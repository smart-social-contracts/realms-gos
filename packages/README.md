# The @realmsgos npm packages

| Package | What it is |
|---|---|
| [`@realmsgos/extension-bridge`](extension-bridge) | The `postMessage` bridge between a realm and a sandboxed extension |
| [`@realmsgos/extension-ui`](extension-ui) | Svelte 5 components for extension UIs |
| [`@realmsgos/create-extension`](create-extension) | `npm create @realmsgos/extension`: scaffolds an extension |

## Releasing

A version reaches npm only through
[`publish-extension-packages.yml`](../.github/workflows/publish-extension-packages.yml). It stages
the version with provenance through npm Trusted Publishing (no npm token anywhere), and the version
goes public only once a maintainer approves it with 2FA on npmjs.com. Never `npm publish` from a
laptop.

### A stable version (`latest`)

1. **Version PR.** Set `version` in `packages/<package>/package.json` to `X.Y.Z` (no pre-release
   part) and merge the PR on green.
2. **Tag.** Tag the merge commit `<package>-vX.Y.Z` and push the tag:

   ```bash
   git fetch origin
   git tag extension-bridge-v0.3.0 <merge commit>
   git push origin extension-bridge-v0.3.0
   ```

   The workflow refuses a tag that is not the package's version at a commit on main
   ([`scripts/check_package_tag.py`](../scripts/check_package_tag.py); run it yourself first if you
   like). These tags never start with `v`: `v*` tags are realms-gos releases.
3. **Approve.** On npmjs.com, open Staged Packages, check the version and approve it with 2FA. From a
   terminal: `npm stage list`, then `npm stage approve <stage-id>`.
4. **Check.** The version's page on npmjs.com shows its provenance: built and signed on GitHub
   Actions, with links to the commit and the workflow run.

npm refuses to stage a version that is already published or already staged: bump the version. To
stage it again with something changed, reject the staged one first (`npm stage reject <stage-id>`).

### An experimental version (`next`)

Every push to main that touches a package stages `<version>-next.<run number>` of all three, and so
does a run by hand on main (Actions → Publish extension packages → Run workflow). Approve them like
stable versions, or reject them.

## One-off setup on npmjs.com, per package

1. The package → Settings → Trusted Publisher → GitHub Actions:
   - Organization or user: `smart-social-contracts`
   - Repository: `realms-gos`
   - Workflow filename: `publish-extension-packages.yml`
   - Environment name: `npm`
   - Staged publishing only: leave "Allow npm publish" off, so no workflow run can make a version
     public without an approval.
2. The package → Settings → Publishing access: "Require two-factor authentication and disallow
   tokens". Trusted Publishing still stages.

The repository's GitHub environment `npm` admits only `main` and the tags `extension-bridge-v*`,
`extension-ui-v*` and `create-extension-v*`, so a run from any other branch or tag gets no npm token.
