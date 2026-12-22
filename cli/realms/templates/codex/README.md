# __CODEX_NAME__

__CODEX_DESCRIPTION__

A Realms codex scaffolded with `realms new codex`. A codex is the realm's
constitution: onboarding, lifecycle, fees and governance live in
`manifest.json`, and the realm calls the hooks in `backend/hooks.py`
(codex API 2). A realm runs exactly one codex.

## Layout

```
__CODEX_ID__/
├── manifest.json       # kind: codex, codex_api_version 2, hooks, capabilities, policy blocks,
│                       # dependencies (extensions installed with it)
└── backend/
    └── hooks.py        # @hook init, on_user_register
```

Each name in `hooks` must be a `@hook` function in `backend/hooks.py`, and each
operation a hook asks for (`realm.configure` is `realm_configure`,
`realm.notify` is `notification_send`) must be in `capabilities`: the realm
refuses anything else.

## Try it in a realm on your machine

Publish the extensions it depends on first, then the codex, then set the realm up with it:

```bash
realms local start
realms local publish ../my_extension .
realms local setup --codex __CODEX_ID__
```

The hooks, the SDK and how to test a codex: `docs/codices/` in the realms-gos
repository. The agora, dominion and syntropia codices (`codices/codices/`) are
complete examples.
