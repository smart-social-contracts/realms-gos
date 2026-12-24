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
| `run` | as its operation | as its operation | as its operation | as its operation | An update: runs any operation. |
| `frontend_pin` | as its operation | as its operation | as its operation | as its operation | The operation `frontend_pin` as a method of one text, the call a multisig's CallCanister action makes. |
| `ggg_<operation>` | as its operation | as its operation | as its operation | as its operation | One per operation of GGG's `ggg.did`: it converts GGG's Candid to the operation's arguments and the reply back. Two answer without running the operation. `ggg_user_get` answers any caller about themselves. `ggg_realm_info` gives the realm's public record. |
| `icrc10_supported_standards` | allowed | allowed | allowed | allowed | The standards the realm supports: a constant. |
| `hook_effects` | trap | trap | trap | allowed | Applies a hook's effects in a message of their own: only the realm calls it, from its hooks. |
| `http_transform` | allowed | allowed | allowed | allowed | A query the replica runs on each node's reply to an HTTPS outcall. It returns the reply it is given, without the headers, and reads nothing stored. |
| `__shell__` | trap | trap | allowed | trap | Added by basilisk (the `shell` feature). Runs Python in the canister; basilisk's guard lets only a controller call it. |
| `__browse__` | allowed | allowed | allowed | allowed | Added by basilisk (the `browse` feature). A query over the stable structures `main.py` names at its top level, and the entity schema. The realm names none: its one map goes to the database unnamed. So it answers the schema alone, which the code shows too. |
| `__get_candid_interface_tmp_hack` | allowed | allowed | allowed | allowed | Added by basilisk. The canister's Candid interface. |
| `init` | — | — | — | — | Run by the IC once, when a controller installs the canister. Its argument names the installer. |
| `post_upgrade` | — | — | — | — | Run by the IC at each upgrade a controller makes. |
