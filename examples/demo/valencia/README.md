# València, the demo city

The realm the Episode 3 walkthrough films: València under its layered codex (EU > España > Comunitat Valenciana >
EMSHI > València), with a cast of named people, the data every scene shows, and 850,000 members (the city's population: the user's decision of 1 Dec 2026), every one
a row, in 85 quarters the realm grows by itself. [`setup.py`](setup.py) sets it up, the same way on a local mundus and on the IC.

```sh
PY=~/.realms/mundi/venv/bin/python                     # has geister, ic-py and the realms CLI
realms mundus up demo --no-swarm                       # examples/mundi/demo.json: the five realms, layers, extensions
$PY examples/demo/valencia/setup.py local              # every step, in order (the quarters take about 1½ hours)
$PY examples/demo/valencia/setup.py local member       # once the citizen has joined in the browser
```

On the IC, the realm is minted through the demo portal and launched by its founder first; then:

```sh
$PY examples/demo/valencia/setup.py ic --backend <id> --frontend <id> --registry <realm registry> \
    --founder <icp identity> --founder-principal <its principal>
```

## The steps

| Step | What it does |
|---|---|
| `scale` | the short voting window a demo needs; quarters of 10,000 members (`--capacity`), auto-scale on |
| `branding` | the logo (`logo.png`, València's coat of arms as the staging realm shows it: the user's choice), the colour, the background photo `background.jpg` (the City of Arts and Sciences at dusk: the one the staging València realm shows, its `/custom/background.png`, chosen by the user on 29 Nov 2026), and a welcome message that says the city is simulated |
| `extensions` | every extension València needs, passport_verification among them: the list `examples/mundi/demo.json` gives it, at the versions the extensions submodule pins. Locally the mundus installs them and this checks; on the IC it installs what the portal did not (the demo's file registry must have each version) |
| `passport` | València trusts ic-passport-proof's registry for passports (`--passport-registry`; on the IC the mainnet registry, which must list València's backend as a requester first): the realm makes each request and checks the answer, with no reviewer. Locally, a test registry from ic-passport-proof's `deploy-test-registry --network <url> --requesters <València's backend>`, and its `answer <registry> <request>` plays the phone with a made-up passport |
| `outside` | the INE, which Spain's register chapter writes to; one look at the layers above |
| `territory` | the city's 19 districts as zones, one H3 cell each, so the realm lands on the portal's globe ([realms-gos#835](https://github.com/smart-social-contracts/realms-gos/pull/835)); needs `h3`, the CLI's `listings` extra |
| `cast` | the ten people of the cast and 25 residents join; the founder signs as "City Administration" |
| `departments` | Economy, Justice and Infrastructure, their profiles and seats |
| `population` | the quarters, until the realm has 850,000 members (`--goal`): 85 (`--quarters`); below |
| `procurement` | an open call with three sealed bids, an awarded one, a cancelled one |
| `proposals` | four decided proposals and the open "Solar panels" vote, half the members voted |
| `land` | four use zones and eleven parcels, each assessed for 2025 and 2026 |
| `money` | the general fund, the 2026 budget and its stages, the IBI billed and partly paid, a contract payment |
| `justice` | two courts, three cases decided, one appealed |
| `invites` | a seat and a one-use invite for each person the camera follows, and the join link |
| `listing` | the realm publishes its numbers to the registry now, not at the next daily look |

`member`, `pay` and `daily` are run on their own: after the citizen has joined, when she pays on camera, and once a
day until filming. Every step is idempotent and can be run again by name.

## Two targets, one script

Only the signing differs. Locally the founder is geister's key for València's seed (105), the key the mundus minted
it with; geister makes it from the seed, the name and this machine's secret file
(`~/.local/share/geister/agents.secret`). On the IC the founder is an `icp` identity, a delegation from the production key, and its calls go through
`icp canister call`. Its principal is given, not read: check it with `icp identity list` first.

Everyone else is a key of the **kept key file**, `~/.config/ssc-demo-recording/valencia-keys.json` (mode 600, never
in git), made at random on first use: the cast, the residents, the citizen's wallet, the secret behind the sealed bids'
nonces, and the invite codes. So the cast has the same principals on both targets, and nobody who reads this
repository can act as them. The courts and judges a run made are kept beside it, one file per network.

## The members, and where they live

València has **850,000 members, every one a row**: the capital's 36 named people and 849,964 simulated residents in 85
quarters of 10,000, the last taking what is left (the user, 1 Dec 2026). With fewer quarters (`--quarters 3
--capacity 2000`), `population` sets a simulated head count instead, `demo_population`
([realms-gos#840](https://github.com/smart-social-contracts/realms-gos/pull/840)): the public page then says "Members
(simulated)" (public_dashboard 1.4.2). Only a test build of the realm on a local, test or demo network takes it.

The **capital** holds the named people only, so its turnout ("about half the members voted") and its lists are
theirs. The other members are **geister's roster** of AI-simulated residents (geister#9): member `i` of the quarters
is the agent `resident-<i+1>`. geister makes each one's key from València's seed (105), its name and this machine's
secret file (`~/.local/share/geister/agents.secret`, or `GEISTER_SECRET`), so the `swarm` step can act as any of
them, and so can whoever holds that file: keep it as you keep the kept key file. The script adds them to a quarter
through the capital (`quarter_extension_call` of the demo_simulator extension's `import_members`), in batches of
1,000. Measured on a local network (28 Nov 2026): one message adds 2,000 members, and 3,000 go over the IC's limit of
40 billion instructions. A batch of 1,000 takes 5.4 s from 4,000 to
10,000 members, so a quarter fills in about a minute.

The **quarters** are the realm's own:

1. `population` asks for the first one (`quarter_add`), since a capital of 36 people never fills.
2. A quarter that reaches 90 % reports itself full. The realm files "Add Quarter n" and the cast votes for it. It
   passes at the end of its voting window: a realm-wide vote counts the quarters' members too, so the cast's votes
   never make its outcome certain sooner. While the quarters grow, `population` keeps the window at 60 s (a quarter
   then takes about 3½ minutes, against 6 to 7 at 180 s) and gives the realm its own window back at the end.
3. Casals builds the quarter, and the capital furnishes it with its extensions.
4. `population` starts the quarter's simulator through the capital (`quarter_extension_call`). A quarter the realm
   grew has no members and no administrator, so the capital, one of its controllers, is the only principal it answers
   to. Once the quarter is full, `population` turns the simulator off again, and the simulator stops itself too: a
   schedule left on asks every 2 seconds and costs a quarter about 25 T cycles a day (measured below).
5. Once the realm has the quarters it needs (85 for 850,000), auto-scale is turned off. The last quarter takes what is
   left.

`population` runs before `proposals`: the voting screen lists the newest first, so the city's own topics come above
the realm's "Add Quarter" proposals.

**The people the camera follows join the capital**, by the link `invites` prints (`/join?quarter=<capital>`). The
join page sends everyone else to a quarter, and a quarter's members see none of the capital's proposals, tenders or
courts ([realms-gos#814](https://github.com/smart-social-contracts/realms-gos/issues/814)).

## Not yet done for the IC

- Minting through the demo portal (`request_deployment`, signed by the founder) and the launch.
- The layers: on a local network the mundus serves the change lists with the network held. The IC needs them on an
  HTTPS host, and the four realms above València as realms of their own.
- Cycles: 85 quarters are 85 more canisters, about 0.5 T each to create on the IC. Measured on the local network,
  which charges as the IC does (29 Nov 2026): a full quarter idles at about 0.01 T cycles a day; a quarter's simulator
  schedule left on costs about 25 T a day, which is why `population` turns each off. Filling a quarter of 10,000 is
  not measured yet: on the IC, fill one first and read its cost before the other 84.

The scene data was first written for a València without quarters, in a workspace's own tooling (26 Nov 2026), and
moved here.
