# Frontend

The realm UI is a [SvelteKit](https://kit.svelte.dev) app in
[`src/realm_frontend`](../../src/realm_frontend), served from an asset canister. It holds no
business rules: every screen reads and changes the realm through operations.

## Calling the realm

All backend calls go through [`src/lib/realm.ts`](../../src/realm_frontend/src/lib/realm.ts):

```ts
import { read, run, quarter, must } from '$lib/realm';

const me = await must(read('me'));                     // throws RealmError when ok is false
const reply = await quarter.run('proposal_vote', { proposal: 'P-7', choice: 'yes' });
if (!reply.ok) alert(reply.error);
```

| Function | Calls |
|---|---|
| `read(name, args)` / `run(name, args)` | the realm this UI belongs to (the capital in a federation) |
| `quarter.read` / `quarter.run` | the active quarter: the user's home quarter (`setActiveQuarter` in `canisters.js`) |
| `on(actor).read` / `.run` | any other realm canister, e.g. a join target |
| `must(reply)` | returns the reply, or throws `RealmError` with the realm's message |

The UI discovers what exists with `read('ops_list')`. Show the realm's error text to the user: the
messages are written for people (`proposal_vote needs proposal.vote`).

## Layout

```text
src/realm_frontend/src/
├── routes/
│   ├── (no-sidebar)/join, setup     joining a realm, the founder's setup wizard
│   ├── (sidebar)/                   dashboard, proposals, delegations, organization, admin, …
│   │   └── extensions/[id]          the page that hosts any extension
│   └── welcome/
└── lib/
    ├── realm.ts                     read / run / quarter
    ├── canisters.js                 actors, identity, active quarter
    ├── extension-loader.ts          mounts extension UIs
    ├── extension-bridge-host.ts     host side of the iframe bridge
    ├── extension-in-page.ts         which extensions run in the page: those the release vouches for
    ├── extension-declared.ts        an extension reaches only the operations its manifest declares
    └── realm-extension-sdk.ts       the context given to in-process extensions
```

## Hosting extension UIs

`ExtensionRuntimeHost.svelte` reads the extension's installed manifest (from `extension_list`) and
mounts it one of two ways:

| `runtime` in the manifest | How it runs | Loaded from |
|---|---|---|
| `"sandboxed"` | `<iframe sandbox="allow-scripts allow-modals">`, opaque origin, talks over the bridge | `/ext/<id>/<version>/frontend/dist/index.html` |
| anything else | ES module in the page, `export default function mount(target, ctx)` | `/ext/<id>/<version>/frontend/dist/index.js` |

In-process mounting is only for an extension the release vouches for: its row's id, version and package digest are
in the list the build embeds (`REALMS_PACKAGES_LOCK`, the release's `packages.lock.json`, and the lists of the releases
it can be upgraded from in `release-lists/`; see [Sandboxing](sandboxing.md#extension-frontends)). Any other extension
must be sandboxed, or it does not open. Third-party extensions are always sandboxed.

The bundles are served by the realm's own asset canister, at the same origin as the UI.

Every file under `/ext/` is served with one `Content-Security-Policy` (`EXT_POLICY` in
[`core/frontend.py`](../../src/realm_backend/core/frontend.py)): `sandbox allow-scripts allow-modals`, and a sandboxed
page that loads only its own site's scripts, styles, fonts and images, with no `fetch`, socket, frame, plugin, form or
`<base>` of its own (`connect-src`, `frame-src`, `object-src`, `form-action` and `base-uri` are `'none'`). Everything it
reads and does goes through the bridge. The realm's page sets `frame-src 'self'`, so the frame cannot navigate itself to
another site either. A module that the realm's page imports, and a worker an in-page extension starts from a `blob:` URL,
run under the realm page's own policy: the header changes nothing for them. It does not stop what an extension does with
the operations it declares, which the bridge allows, nor what a browser lets a page signal without a request it can
refuse, such as the timing of its messages.

## Only our own code

The Content-Security-Policy in `static/.ic-assets.json5` takes scripts, styles and fonts from this website only, no CDN
and no other canister: a page that runs another site's code gives that site the signed-in user's account.

- The website bundles its libraries. The code editor (Monaco) is built in `src/lib/monaco.ts`, in parts small enough for
  one call between canisters (`scripts/chunks.mjs`), and a page fetches it when it first shows code.
- An in-process extension gets the editor from `ctx.ui.loadMonaco()`, and ships any other library in its own
  `frontend/dist/`.
- An extension released before this rule loads its maps, PDF or editor from unpkg.com, which the website now refuses:
  upgrade `codex_viewer` (1.6.3), `import_export` (1.3.1), `land_registry` (1.6.3), `public_dashboard` (1.4.4),
  `voting` (1.14.2) and `zone_selector` (1.5.3) before the website, or with it.

> **Known gap.** The released backend copies an extension's `frontend/dist` from the file registry
> into the asset canister when it installs the extension (`realms local start` grants it `Commit`
> on the asset canister for this). The slim backend's `extension_install` does not copy files yet,
> so a slim realm needs the bundle uploaded to `/ext/<id>/<version>/frontend/dist/` separately.

## The extension bridge

Sandboxed extensions use [`@realmsgos/extension-bridge`](../../packages/extension-bridge), a
`postMessage` protocol. The host side (`createBridgeServer`) enforces the rules; the extension side
is a small client:

```ts
import { createExtensionClient } from '@realmsgos/extension-bridge';

const realm = await createExtensionClient();          // handshake with the host
const list = await realm.read('proposal_list', { status: 'voting' });
await realm.run('proposal_vote', { proposal: 'P-7', choice: 'yes' });
realm.notify('success', 'Vote cast');
realm.reportHeight(document.body.scrollHeight);
```

What the host enforces:

- Nothing works before the handshake.
- `read` / `run` reach only the operations in the manifest's `operations`, and run **as the user**
  (so the permission check tests the user's permissions too).
- `callExtension(fn, args)` (the extension's own backend) needs the `call_extension` capability and
  `fn` listed in `entry_access.functions`. Without that list, every function is refused.
- Limits: 30 calls, 10 notifications, 10 navigations, 30 resizes and 5 modals per 10 seconds; at
  most 10 calls in flight; messages up to 256 KB.
- The iframe learns the user's principal (it is public), never their signing identity: every call
  is signed by the host.

The full client API: `read`, `run`, `callExtension`, `callExtensionAsync`, `navigate`, `notify`,
`openModal`, `onStateChange` (principal, locale, theme and realm info; the host's CSS variables are applied for you),
`reportHeight` and `destroy`. See [Extension frontends](../extensions/frontend.md).

## Commands

```bash
cd src/realm_frontend
npm install
npm run dev            # vite dev server
npm run check          # svelte-check
npm run test:unit      # vitest
npm run test:e2e       # playwright
npm run build
```
