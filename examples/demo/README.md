# Demo realms

Each folder here describes one demo realm. Its `manifest.json` gives the realm's name, manifesto, codex, token and
other settings, and its `logo.png` and `background.png` are the realm's branding. Three things read them:

- `realms mundus up`, for a mundus descriptor entry with `"demo": "examples/demo/<folder>"`
  (`examples/mundi/proof.json`, `autoscale.json`);
- `realms files publish-branding`, which publishes the images to a file registry under the realm's name;
- the setup wizard, which shows `realm1` (Dominion), `realm2` (Agora) and `realm3` (Syntropia) as the codices' examples
  (`src/realm_frontend/src/lib/setup/codexDocs.ts`).

[`valencia/`](valencia/README.md) is València, the demo city of the Episode 3 walkthrough: its `setup.py` sets up the
realm, its people and its quarters.
