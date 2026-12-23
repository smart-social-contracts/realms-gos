"""The branding a founder saves early in setup survives the rest of the launch, on the real wasm.

The setup wizard gives the realm the logo and the background when the founder saves them, before it installs the
codex (realm_frontend lib/setup/api.ts). Its launch then installs the codex, sets the treasury token, sends the
branding step again with only what the browser it runs in still has (here the colour alone) and the languages. None
of that may clear the images, whichever codex the founder chose. The token step goes
without a ledger here: the ledger's fee call touches no branding field.
"""

import json
import pathlib

import pytest
from network import Network

CODICES = pathlib.Path(__file__).resolve().parents[2] / "codices" / "codices"
LOGO = "data:image/png;base64,TE9HTw=="
BACKGROUND = "data:image/jpeg;base64,QkFDS0dST1VORA=="


def codex_of(name):
    folder = CODICES / name
    return {"manifest": json.loads((folder / "manifest.json").read_text()),
            "source": (folder / "backend" / "hooks.py").read_text()}


@pytest.fixture(scope="module")
def net(wasm_of, people):
    return Network(wasm_of("production"), people)


@pytest.mark.parametrize("codex", ["syntropia", "agora", "dominion"])
def test_the_images_saved_before_the_codex_survive_the_launch(net, codex):
    realm = net.realm(f"branded-{codex}", launch=False)
    realm.ok("setup_step", "founder", step="branding", logo_url=LOGO, background_image_url=BACKGROUND)

    # The launch, in the order the wizard runs it (wizardLogic LAUNCH_PHASES).
    realm.ok("codex_install", "founder", **codex_of(codex))
    realm.ok("setup_step", "founder", step="tokens", accounting_currency="AAA", accounting_currency_decimals=8)
    realm.ok("setup_step", "founder", step="branding", primary_color="#1E6B52")  # this browser had no image
    realm.ok("setup_step", "founder", step="realm", manifesto="We share", languages=["ca", "en"])
    state = realm.ok("setup_state", "founder")["realm"]
    assert (state["logo_url"], state["background_image_url"]) == (LOGO, BACKGROUND)
    realm.ok("setup_launch", "founder")

    info = realm.ok("realm_info", "alice", query=True)["realm"]
    assert (info["logo_url"], info["background_image_url"], info["primary_color"]) == (LOGO, BACKGROUND, "#1E6B52")
    assert info["languages"] == ["ca", "en"]
