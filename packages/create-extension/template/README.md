# __EXTENSION_NAME__

__EXTENSION_DESCRIPTION__

Sandboxed Realms extension scaffolded with `npm create @realmsgos/extension`.

## Layout

```
__EXTENSION_ID__/
├── package.json        # npm workspace root: install/build/dev run from here
├── manifest.json       # runtime, backend, capabilities, entry_access, operations
├── backend/
│   └── entry.py        # Python backend (greet example), installed because "backend": true
└── frontend/
    ├── src/            # Svelte 5 + Vite app
    └── dist/           # produced by npm run build
```

## Getting started

```bash
npm install
npm run build
```

To try it in a realm on your machine:

```bash
realms local start
realms local publish .
```

The build emits `frontend/dist/index.html` with relative asset paths (`base: './'`). In production the realm serves it at:

```
/ext/__EXTENSION_ID__/1.0.0/frontend/dist/index.html
```

## Local development

Use the Realms extension dev-server (mock host + sandboxed iframe):

```bash
# From a Realms monorepo checkout:
cd extensions/dev-server && npm install
node bin/dev.js __EXTENSION_ID__
```

Open http://localhost:5555 — the mock host enforces manifest capabilities and returns mock results for declared backend functions.

## Next steps

- Edit `manifest.json` (capabilities, `entry_access`, `operations`, sidebar metadata).
- Add backend functions in `backend/entry.py` and list the ones the page calls under `entry_access.functions`. The realm calls a function with the page's arguments as keywords (`callExtension('greet', { name })` runs `greet(name=...)`) and returns its result as plain data.
- A backend function calls a realm operation with `rpc("<operation>", ...)`; list each one under `operations`, the only ones the realm lets it call.
- Build UI in `frontend/src/` using `@realmsgos/extension-bridge` and `@realmsgos/extension-ui`.

Full authoring guide:
https://github.com/smart-social-contracts/realms-gos/blob/main/docs/extensions/build-test-publish.md
