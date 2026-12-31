# The realm canister's methods

Every method the realm canister answers, and who may call it. Most methods run an operation, and the operation decides
who may make the call: its row in [access_table.md](access_table.md) says what each kind of caller gets. The other
methods decide for themselves, as this table says. `tests/ggg/test_canister_methods.py` checks that every method has
a row, and checks the methods that decide for themselves.

- **as its operation**: the operation's row in the access table decides.
- **allowed**: the method answers anyone in that column. **trap**: the call is rejected and nothing changes.
  **—**: no caller calls it. The IC runs it.
- **Another principal**: anyone signed in who is not a controller: a member, a stranger, another canister.

| method | anonymous | another principal | controller | the realm itself | notes |
|---|---|---|---|---|---|
| `read` | as its operation | as its operation | as its operation | as its operation | A query: runs an operation flagged `read`. Any other answers `invalid_argument` ("call it with run"). |
| `run` | as its operation | as its operation | as its operation | as its operation | An update: runs any operation. An operation flagged both `read` and public answers `invalid_argument` ("call it with read") to any caller that is not a canister: `read` answers it as a query. Another realm calls through `run`. |
| `frontend_pin` | as its operation | as its operation | as its operation | as its operation | The operation `frontend_pin` as a method of one text, the call a multisig's CallCanister action makes. |
| `set_join_screen` | as its operation | as its operation | as its operation | as its operation | The operation `host_join_screen` as a method of one text, the join screen itself and not JSON: the call Casals makes. |
| `ggg_<operation>` | as its operation | as its operation | as its operation | as its operation | One per operation of GGG's `ggg.did`: it converts GGG's Candid to the operation's arguments and the reply back. Two answer without running the operation. `ggg_user_get` answers any caller about themselves. `ggg_realm_info` gives the realm's public record. |
| `icrc10_supported_standards` | allowed | allowed | allowed | allowed | The standards the realm supports: a constant. |
| `hook_effects` | trap | trap | trap | allowed | Applies a hook's effects in a message of their own: only the realm calls it, from its hooks. |
| `http_transform` | allowed | allowed | allowed | allowed | A query the replica runs on each node's reply to an HTTPS outcall. It returns the reply it is given, without the headers, and reads nothing stored. |
| `__shell__` | as its operation | as its operation | allowed | as its operation | A terminal (`basilisk-toolkit shell`). A controller's Python runs in the canister itself, past every permission. Anyone else's goes through `shell`, which refuses them in the alpha release (tests/deployed/test_shell_callers.py, on the real wasm). |
| `__get_candid_interface_tmp_hack` | allowed | allowed | allowed | allowed | Added by basilisk. The canister's Candid interface. |
| `init` | — | — | — | — | Run by the IC once, when a controller installs the canister. Its argument names the installer. |
| `inspect_message` | — | — | — | — | Run by the IC before it takes an update sent from outside the IC. Refused: an anonymous one unless it is at most 10,000 bytes and calls a public operation that changes the realm, one longer than 400,000 bytes from a caller who holds no permission over more than what is their own, a method the canister has not, and `hook_effects`. |
| `post_upgrade` | — | — | — | — | Run by the IC at each upgrade a controller makes. |
