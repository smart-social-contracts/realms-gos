"""The install task of a layered codex (docs/codices/layered-codex.md §9.2).

``codex_install`` with a change list (GGG's ``Code { url; checksum }``), or with a release from a sync source (GGG's
``CodexSource.Release``, the "Propose install" of §11.4), starts an ``InstallJob`` and returns. A timer then runs one
step per message:

1. ``fetch_change_list``: the change list by HTTPS outcall, kept under the proposal's checksum. For a release there is
   none to fetch: the job reads the records of the sync sources and builds it from the one that vouches for the
   release (``build_release_list``), which leaves the realm's own layer unchanged;
2. ``check_change_list``: its rules, by itself and against this realm (core.change_list.apply);
3. ``fetch_chapters``: first, for a change list that brings a release, the records of the sync sources are read
   (core.records) and the one that vouches for it chosen; then each chapter not stored yet, one per message, from the
   capital of the sync source that vouches for its layer or from its URL or a mirror, kept under its checksum;
4. ``check_sources``: the chapters against the records of the sync sources (core.change_list.vouch);
5. ``build``: the layer paths (``plan``), every chapter loaded and checked in a fresh sandbox, its forbids checked
   again by the realm against its own fact schema (core.legislation.build), then the codex row, ``pending``;
6. ``switch``: the new codex active, the previous one kept, the runtime loaded (api.codex.switch); the realm
   subject matter's ``on_codex_activate`` hooks run in the message after it.

A proposal with an ``effective_at`` stages at acceptance (steps 1 to 5, ``prepare``) and its scheduled execution at
that time is the switch: a job not done by then fails it, and the old codex keeps running. Without one, the job
runs on acceptance and switches as soon as it is built. A failure at any step records its reason, drops the staged
codex and leaves the active codex unchanged. Every step can run twice: the fetches skip what is stored, and the
switch checks the active codex first. One job at a time, and a staged job holds that place until its switch time
(stopping its proposal frees it; a revert is not an install and stays allowed): one caught by an upgrade waits
``paused`` for an admin's ``codex_install_resume``; one not done in 24 hours fails, as does a step that has not
finished 15 minutes after it was armed (a step that ran out of instructions leaves no trace of its own).
``codex_status`` shows the job, its step and its error.

The same task installs a **package** named by its url and checksum (core.packages): a single-file codex, or an extension
(``extension_install``). Its list is step 1's document; ``fetch_package`` then fetches its manifest and its code, one per
message, kept under their checksums, and asks the trust policy about the list's checksum; for an extension
``publish_package`` copies its frontend files to the realm's frontend, one per message; and the switch puts it in place. A
single-file codex with an ``effective_at`` waits for it as a layered one does. An extension's job holds no place in the
one-at-a-time rule and, after an upgrade, goes on by itself.

A quarter stages the codex its capital announced (api.propagation) with the same job, in staging mode: the bytes of the
change list and of every chapter come from the capital, by checksum, as do the layers from above (the quarter reads no
records), and the switch is at the time the capital gave.
A quarter that is ready after that time (``confirm``) switches only if the capital still runs the codex. A quarter
that runs no codex is sent the capital's whole instead of a change list (api.propagation.bring), with its own layer:
the job checks the change list that sets it, fetches every chapter of the codex from the capital and switches at once.
"""

import json

from api import codex, extensions, links, quarters, update_rules
from core import chain
from core import change_list
from core import layered_codex as store
from core import legislation
from core import packages
from core import records
from core.db import JSON_MAX, Conflict, Fail, each, find, first, next_id, view
from core.frontend import EXT_HEADERS, store_files
from core.op import GENERATOR, audit, op
from ggg import ChapterSource, Extension, InstallJob, LayeredCodex, Proposal, Quarter, Realm

STEPS = ("fetch_change_list", "check_change_list", "fetch_chapters", "check_sources", "build", "switch")
WAIT = "wait"  # staged: the pending codex waits for its proposal's effective_at, which switches it
TIMEOUT = 24 * 3600
TIMED_OUT = "not done within 24 hours"
STEP_LIMIT = 15 * 60  # seconds a step may take, outcall included, before the job is given up
REUSED = ("status", "chapters", "proposal", "failures", "activates_at", "installed_at", "previous")  # of a row kept
MAX_CHANGE_LIST = 64 * 1024
MAX_CHAPTER = store.MAX_CHAPTER
LEFT = "this realm is no longer a quarter of the capital that announced the codex"
MIXED = ("an install names a release (source and version) or a change list (url and checksum), not both: the realm "
         "installs the release and never reads the change list, so a vote would be told one install and the realm run "
         "another")
PACKAGE_AND_LIST = ("an install names a codex of the file registry (codex and version) or what is at an address (url and "
                    "checksum): a url without its checksum names nothing the realm checks, and the realm would install "
                    "the codex of the registry")
NO_OWN_LAYER = ("this realm has no layer of its own yet: its first layered codex names it, with a change list; a "
                "release is installed after that")
# A quarter stages what its capital announces: the change list, by its checksum, and the layers the capital staged. A
# release built from a record has no change list to announce, so a federation installs a release with one.
FEDERATED = "a federation installs a release with a change list: its quarters cannot stage one built from a record"
TAKEN = ("this quarter ran no codex, so no install of its capital could reach it (realms-gos#745): it runs its "
         "capital's codex, sent whole")
NO_ROUTE = ("no URL, and no realm vouches for it: a release that a stand-in record vouches for is installed with a change "
            "list that gives its chapters' URLs")


def job_of(proposal):
    """The newest install job of ``proposal``, if any."""
    found = None
    for job in each(InstallJob, "proposal", proposal):
        found = job
    return found


def release_of(args):
    """The release ``{source, version}`` that ``args`` name, if this realm can build its change list: one it could keep
    as a layer from above, in a realm that has a layer of its own (which the list keeps unchanged) and is no
    federation. Asked when the install is filed and again when it starts."""
    source, version = args["source"], args.get("version")
    if not isinstance(version, str) or not 0 < len(version) <= records.VERSION_MAX:
        raise Fail(f"version is 1 to {records.VERSION_MAX} characters")
    change_list.source_name(source)
    links.check_from_above(source, version)
    if store.own_source() is None:
        raise Fail(NO_OWN_LAYER)
    if quarters.federated() or first(Quarter, "status", "active") is not None:
        raise Conflict(FEDERATED)
    return {"source": source, "version": version}


def named_change(args):
    """What the job of ``codex_install``'s ``args`` installs, as the job keeps it: ``{release}``, or ``{url, checksum}``
    of a change list or a package, with the ``name`` and ``version`` the package must have when they are given."""
    by = {"department": args["department"]} if args.get("department") else {}  # who decides, for the update rules
    if change_list.names_release(args):
        return {"release": {"source": args["source"], "version": args.get("version")}, **by}
    return {"url": args.get("url", ""), "checksum": args["checksum"], **must_be(args, "codex"), **by}


def must_be(args, kind):
    """The name and version that ``args`` say the package has, for its voters: the install refuses another package."""
    return {key: args[given] for key, given in (("name", kind), ("version", "version")) if given in args}


def start(proposal, args):
    """A new job for ``args``: a change list at ``url`` with its ``checksum`` (``sha256:<hex>``), or a release's
    ``source`` and ``version``; its first step and its 24-hour limit armed. Refused while another job runs or is
    paused."""
    if not proposal and change_list.names_both(args):  # a vote that carried one stored before it was refused still runs
        raise Fail(MIXED)
    if change_list.names_release(args):
        release_of(args)
    else:
        packages.check_named(args)
    return launch(store.start_job(proposal, named_change(args)))


def start_extension(proposal, args):
    """A new job for ``extension_install``'s ``args``: a package's ``url`` and ``checksum``, with the ``extension`` and
    ``version`` it must be, when they are given."""
    packages.check_named(args)
    return launch(store.start_job(proposal, {"extension": True, "url": args["url"], "checksum": args["checksum"],
                                             **must_be(args, "extension")}))


def launch(job):
    """The job's first step in the next message, and its 24-hour limit."""
    job.step = STEPS[0]
    arm(job.id)
    watch(job.id, TIMEOUT)
    return job


def began(job):
    """When the 24 hours of ``job`` began: when it started, or, for a quarter's job that waited for its switch time, when it
    left the wait: the limit covers the work, not the wait."""
    return job.staged.get("left_wait", job.started_at)


def leave_wait(job):
    """A quarter's job whose switch time has come goes on to ask its capital (``confirm``), with 24 hours from now."""
    staged = job.staged
    staged["left_wait"] = chain.now()
    job.staged = staged
    job.step = "confirm"
    arm(job.id)
    watch(job.id, TIMEOUT)


def announced(job):
    """Whether ``job`` stages a codex that a capital announced to this quarter (api.propagation)."""
    return "announced" in job.staged


def announced_by_my_capital(job):
    """Whether the capital that announced the codex of ``job`` is the capital this realm has now: one that seceded, or
    joined another federation, since is not a quarter of the realm that decided it."""
    return quarters.federated() and quarters.capital() == job.staged["announced"]["capital"]


def arm(job_id):
    """The job's current step in the next message, and a watch on it: a step that traps (the instruction limit)
    leaves nothing behind, not even a note that it started, so the mark is made here, in the message before."""
    job = InstallJob["id", job_id]
    staged, name = job.staged, job.step
    stamp = staged["armed"] = staged.get("armed", 0) + 1
    job.staged = staged
    chain.set_timer(0, lambda: step(job_id))
    chain.set_timer(STEP_LIMIT, lambda: unfinished(job_id, name, stamp))


def watch(job_id, delay):
    chain.set_timer(delay, lambda: expire(job_id))


def begin(c, args):
    """``codex_install`` with a change list ``url`` and its ``checksum``, or a release. For the scheduled proposal whose
    job staged the codex, this is the switch at its time; otherwise a job starts and the call returns ``job``. A
    generator: a single-file codex's switch asks the trust policy and runs its ``init``."""
    job = job_of(c.proposal) if c.proposal else None
    if job is None:
        return {"job": start(c.proposal, args).id}
    if job.status == "done":
        return {"codex": job.staged.get("codex"), "job": job.id}
    if job.status == "running" and job.step in (WAIT, "switch"):
        yield from switch(job)
        return {"codex": InstallJob["id", job.id].staged["codex"], "job": job.id}
    if job.status != "failed":
        fail(job, f"not done at the switch time: it was {job.status} in {job.step}")
    raise Fail(f"the install {job.id} failed in {job.step}: {job.error}")


def switch(job):
    """The switch of a staged job at its time: the job fails with the reason when it cannot (``finish``). A generator."""
    try:
        if package_of(job) is None:
            finish(job)
        else:
            yield from finish_package(job)
    except Fail as e:
        fail(InstallJob["id", job.id], str(e))
        raise
    ended_as = InstallJob["id", job.id]
    if ended_as.status != "done":  # it ended while the switch waited: it says why, and nothing switched
        raise Fail(f"the install {ended_as.id} failed in {ended_as.step}: {ended_as.error}")


def prepare(proposal):
    """An accepted install proposal that waits for its ``effective_at`` stages now, steps 1 to 5, so that its
    scheduled execution is the switch and nothing else (§9.2 step 6). Nothing to do ahead for any other action.
    A job that cannot start (another install is running) is recorded as failed, so the switch says why."""
    action = proposal.action or {}
    args = action.get("args") or {}
    if (action.get("op") != "codex_install" or not isinstance(args, dict)
            or not (change_list.names_change_list(args) or change_list.names_release(args))):
        return
    from api import codex  # it imports this module

    try:
        codex.check_install_args(args)  # the switch asks it again: what is staged is what it will find
        start(proposal.id, args)
    except Fail as e:
        InstallJob(id=next_id(InstallJob, "J"), proposal=proposal.id, change_list=named_change(args), status="failed",
                   error=str(e), started_at=chain.now(), finished_at=chain.now())


def discard(proposal):
    """The scheduled install ``proposal`` was stopped: its job ends and the codex it staged goes."""
    job = job_of(proposal.id)
    if job is not None and job.status in ("running", "paused"):
        fail(job, f"{proposal.id} was stopped")


def pause_after_upgrade():
    """Timers do not survive an upgrade: the job one was running waits, paused, for an admin's
    ``codex_install_resume``, which runs the step it stopped in again. A staged job has no timer and keeps waiting
    for its switch. An extension's goes on by itself: a step that runs twice does what it did."""
    for job in list(each(InstallJob, "status", "running")):
        if store.of_extension(job):
            arm(job.id)
            watch(job.id, max(began(job) + TIMEOUT - chain.now(), 0))
    job = store.live_job()
    if job is not None and job.status == "running" and job.step != WAIT:
        job.status = "paused"


@op("codex.install", returns="job")
def codex_install_resume(c, args):
    """Resume the install ``job`` an upgrade paused: the step it stopped in runs again, for the change list the vote
    approved; nothing else can change. Returns ``job`` and ``step``."""
    job = find(InstallJob, args["job"])
    if job.status != "paused":
        raise Conflict(f"{job.id} is {job.status}, not paused")
    job.status = "running"
    arm(job.id)
    watch(job.id, max(began(job) + TIMEOUT - chain.now(), 0))
    return {"job": job.id, "step": job.step}


@op("realm.data_view", read=True, returns="job")
def install_job(c, args):
    """The install ``job`` of a codex or an extension: its step, status and error, the ``url`` and ``checksum`` it was given
    (for a release, its ``release``), and once it is done what it installed (``installed``) and who vouched for it
    (``approved_by``, "" when this realm asks nobody)."""
    job = find(InstallJob, args["job"])
    return {"job": {**view(job, *codex.JOB_SHOWN), **view_of_named(job), "approved_by": job.staged.get("approved_by", ""),
                    "installed": job.staged.get("installed") or job.staged.get("codex", "") if job.status == "done" else ""}}


def view_of_named(job):
    return {key: job.change_list[key] for key in ("url", "checksum", "release") if key in job.change_list}


def step(job_id):
    """One step of the job in its own message, then the timer for the next. A generator: steps 1 and 3 make
    outcalls, and the job may be stopped while one is out, so a step reads its job again after it."""
    job = InstallJob["id", job_id]
    if job is None or job.status != "running" or job.step == WAIT:
        return
    if chain.now() - began(job) > TIMEOUT:
        fail(job, TIMED_OUT)
        return
    try:
        out = RUN[job.step](job)
        following = (yield from out) if isinstance(out, GENERATOR) else out  # the fetching steps are generators
    except Fail as e:
        fail(InstallJob["id", job_id], str(e))
        return
    except Exception as e:  # noqa: BLE001  anything else is a bug in a step: the job records it instead of hanging
        fail(InstallJob["id", job_id], f"{type(e).__name__}: {e}")
        return
    job = InstallJob["id", job_id]
    if following is None or job.status != "running":
        return
    job.step = following
    if following != WAIT:
        arm(job_id)


def expire(job_id):
    """The 24 hours are over: a job still at work fails. A staged job waits for its switch as before."""
    job = InstallJob["id", job_id]
    if job is not None and job.status == "running" and job.step != WAIT and chain.now() - began(job) >= TIMEOUT:
        fail(job, TIMED_OUT)


def unfinished(job_id, name, stamp):
    """The step armed as ``stamp`` had STEP_LIMIT to finish: a job still running it has lost it."""
    job = InstallJob["id", job_id]
    if job is not None and job.status == "running" and job.step == name and job.staged.get("armed") == stamp:
        fail(job, f"step {name} did not complete (likely the instruction limit)")


def fail(job, reason):
    """The job ends here: its reason is recorded, the codex it staged is dropped and the active codex is untouched.
    A job that has ended keeps its reason: the late reply to an outcall it made changes nothing."""
    if job.status not in ("running", "paused"):
        return
    from api import propagation  # it imports this module

    if announced(job):
        propagation.unschedule(job)
    waiting = LayeredCodex["id", job.staged["codex"]] if job.staged.get("codex") else None
    if waiting is not None and waiting.status == "pending":
        codex_id = waiting.id
        if job.staged.get("was"):  # the row this legislation had before the install: back to what it was
            for field, value in job.staged["was"].items():
                setattr(waiting, field, value)
        else:
            waiting.delete()
        propagation.withdraw(codex_id)
    job.staged, job.status, job.error, job.finished_at = {}, "failed", reason[:500], chain.now()


# ---- The steps. Each returns the next step's name, or None when the job is over.


def fetch_change_list(job):
    """Step 1: the change list's bytes, unless they are stored already; for a release, the list built. A quarter sent
    its capital's codex whole has its change list already (api.propagation.on_stage)."""
    if "codex" in job.change_list:
        return "check_change_list"
    if "release" in job.change_list:
        yield from build_release_list(job)
        return "check_change_list" if InstallJob["id", job.id].status == "running" else None
    url, checksum = job.change_list["url"], job.change_list["checksum"]
    if ChapterSource["sha256", checksum] is None:
        if announced(job):
            if not (yield from fetch_from_capital(job, checksum, MAX_CHANGE_LIST, store.store_text)):
                return None
        else:
            status, body = yield from store.fetched(url, MAX_CHANGE_LIST)
            job = InstallJob["id", job.id]
            if job.status != "running":
                return None
            receive_change_list(job, status, body)
    return "check_change_list"


def receive_change_list(job, status, body):
    """The reply to step 1's outcall: the bytes the proposal's checksum names, stored under it."""
    url = job.change_list["url"]
    text = store.decoded(url, status, body, MAX_CHANGE_LIST, is_json=True)
    try:
        store.store_text(job.change_list["checksum"], text)
    except Fail as e:
        raise Fail(f"the change list at {url}: {e}")


def build_release_list(job):
    """Step 1 of a release install: the records of the sync sources read, and the change list built from the one that
    vouches for the release (core.change_list.of_release), staged with the layers they give, so that step 3 reads no
    record again. A generator."""
    release = release_of(job.change_list["release"])
    found = yield from records.read_active_records()
    job = InstallJob["id", job.id]
    if job.status != "running":
        return
    current = codex.active()
    vouching = change_list.vouching(found, release)
    job.staged = {**job.staged, "listed": change_list.of_release(store.own_source(), current.id if current else None,
                                                                   vouching["release"])}
    stage_layers(job, found)


def check_change_list(job):
    """Step 2: the change list's rules, by itself and against this realm (core.change_list.parse and apply), or a
    package's list (core.packages.parse)."""
    if package_of(job) is not None:
        if not store.of_extension(job) and not ("name" in job.change_list and "version" in job.change_list):
            raise Fail(f"{job.change_list['url']} is a codex package's list: codex_install names the codex and version "
                       "it installs beside url and checksum, for those who decide on it")
        return "fetch_package"
    if store.of_extension(job) or "name" in job.change_list or "version" in job.change_list:
        raise Fail(f"{job.change_list['url']} is not a package's list")
    prepared(job)
    return "fetch_chapters"


def fetch_chapters(job):
    """Step 3: the records are read first, in the first message (``read_records``), unless the job has its layers
    already (a quarter's, from its capital); then the first chapter of the change list not stored yet, from the capital
    of the sync source that vouches for its layer, its URL or a mirror; the step runs again, in the next message, until
    none is missing."""
    listed, _, _ = prepared(job)
    if "layers" not in job.staged:
        yield from read_records(job, listed)
        return "fetch_chapters" if InstallJob["id", job.id].status == "running" else None
    for entry in wanted(job, listed):
        if ChapterSource["sha256", entry["sha256"]] is None:
            yield from fetch_chapter(job, entry)
            return "fetch_chapters" if InstallJob["id", job.id].status == "running" else None
    return "check_sources"


def wanted(job, listed):
    """The chapters whose bytes step 3 fetches when they are not stored: those the change list sets, then, in a quarter,
    every other chapter of the codex it builds, since all its bytes come from its capital: one sent the codex whole has
    none of the layers from above."""
    if not announced(job):
        return listed["set"]
    planned, _, _ = vouched(job)
    codex = [{"chapter": chapter, "sha256": item["sha256"]} for chapter, item in change_list.named(planned)]
    return listed["set"] + codex


def read_records(job, listed):
    """Read the records of the sync sources, when the change list installs a release, and stage what step 4 and 5
    check against (``stage_layers``). A release this realm could not keep as a layer from above is refused first, before
    anything is read. A generator."""
    release = listed["release"]
    if release is not None:
        links.check_from_above(release["source"], release["version"])
    found = (yield from records.read_active_records()) if release is not None else []
    job = InstallJob["id", job.id]
    if job.status != "running":
        return
    stage_layers(job, found)


def stage_layers(job, found):
    """Stage the layers the new codex has (core.change_list.layers_for) from the ``found`` records: in the order the
    active codex runs them, who vouches for each, and the record that vouches for the release. Then the change list is
    checked against them at once, so that a release no record vouches for fails before any chapter is fetched."""
    listed, realm, _ = prepared(job)
    staged = job.staged
    staged["layers"] = change_list.layers_for(installed_layers(codex.active(), realm), found, listed["release"])
    job.staged = staged
    vouched(job)


def fetch_chapter(job, entry):
    """The bytes of ``entry``, stored in the message that receives them: in a quarter, from the capital that announced
    the codex; else from the capital of the sync source that vouches for the layer, when a realm does, else from the
    first of its URLs that serves the right ones. A capital that serves other bytes than the record names is noted
    (``refused_by_capital``) before the URLs are tried. A generator."""
    if announced(job):
        if (yield from fetch_from_capital(job, entry["sha256"], MAX_CHAPTER, store.store_chapter)):
            stage_fetched(InstallJob["id", job.id], entry, {"route": "capital"})
        return
    refusals = []
    capital = vouching_capital(job, entry)
    if capital is not None:
        try:
            reply = yield from records.ask_realm(capital, "legislation_chapter", {"chapter": entry["sha256"]})
            job = InstallJob["id", job.id]
            if job.status != "running":
                return
            receive_from_capital(job, entry, capital, reply.get("text"))
            return
        except Fail as e:
            refusals.append(str(e))
    for index, url in enumerate(entry["urls"]):
        if InstallJob["id", job.id].status != "running":  # stopped while an earlier route was being tried
            return
        try:
            status, body = yield from store.fetched(url, MAX_CHAPTER)
            job = InstallJob["id", job.id]
            if job.status != "running":
                return
            receive_chapter(job, entry, index, status, body)
            return
        except Fail as e:
            refusals.append(str(e))
    raise Fail(f"{entry['chapter']}: " + ("; ".join(refusals) or NO_ROUTE))


def vouching_capital(job, entry):
    """The capital to ask for the chapter ``entry``: the sync source that vouches for the release it is a part of, when
    that is a realm. None for the realm's own chapters and for a stand-in record, which have only their URLs."""
    vouching = job.staged["layers"]["vouching"]  # fetch_chapters has staged the layers before it fetches
    if vouching is None or entry["source"] != vouching["release"]["source"]:
        return None
    return vouching["key"] if records.is_realm_key(vouching["key"]) else None


def receive_from_capital(job, entry, capital, text):
    """The capital's answer for one chapter: the size and the checksum the change list gives, or a refusal."""
    if not isinstance(text, str):
        raise Fail(f"{capital}: no text for {entry['sha256']}")
    if entry["size"] is not None and len(text.encode()) != entry["size"]:
        raise refused_by_capital(capital, entry, f"{len(text.encode())} bytes, the change list says {entry['size']}")
    try:
        store.store_chapter(entry["sha256"], text)
    except Fail as e:
        raise refused_by_capital(capital, entry, str(e))
    stage_fetched(job, entry, {"route": "capital"})


def refused_by_capital(capital, entry, why):
    """Note in the audit log that a sync source's capital served other bytes than its record names, and return the
    Fail that sends the install on to the chapter's URLs."""
    audit("install_chapter_refused", "", capital, "install",
          {"source": capital, "chapter": entry["chapter"], "sha256": entry["sha256"]}, {"error": why})
    return Fail(f"{capital}: {why}")


def receive_chapter(job, entry, index, status, body):
    """The reply to one of step 3's outcalls: the size and the checksum the change list gives, or a refusal.
    The bytes are stored now, and where and when they came from is noted for the codex row (§8)."""
    url = entry["urls"][index]
    text = store.decoded(url, status, body, MAX_CHAPTER)
    if len(body) != entry["size"]:
        raise Fail(f"{url}: {len(body)} bytes, the change list says {entry['size']}")
    try:
        store.store_chapter(entry["sha256"], text)
    except Fail as e:
        raise Fail(f"{url}: {e}")
    stage_fetched(job, entry, {"route": "https", "url": index})


def stage_fetched(job, entry, came):
    """Note how and when the bytes of ``entry`` arrived: ``came`` is its route, and for https the index of its URL."""
    staged = job.staged
    staged.setdefault("fetched", {})[entry["sha256"]] = {**came, "at": chain.now()}
    job.staged = staged


def fetch_from_capital(job, sha256, most, keep):
    """The text the capital stores under ``sha256``, of at most ``most`` bytes, kept here under it by ``keep``
    (``store.store_text`` for a change list, ``store.store_chapter`` for a chapter or a calendar). False when the job
    was stopped while the call was out. A generator."""
    if not announced_by_my_capital(job):
        raise Fail(LEFT)
    reply = yield from quarters.ask(quarters.capital(), "legislation_chapter", {"chapter": sha256})
    if InstallJob["id", job.id].status != "running":
        return False
    if not reply.get("ok"):
        raise Fail(f"the capital does not serve {sha256}: {reply.get('error')}")
    text = reply["text"]
    if len(text.encode()) > most:
        raise Fail(f"{sha256} from the capital is above {most // 1024} KB")
    try:
        keep(sha256, text)
    except Fail as e:
        raise Fail(f"{sha256} from the capital: {e}")
    return True


def check_sources(job):
    """Step 4: the change list against the records that vouch for its chapters (core.change_list.vouch), and every
    chapter of the new codex has its bytes stored: a layer from above that the records moved on without this
    change list is caught here."""
    planned, _, _ = vouched(job)
    missing = [chapter for chapter, item in change_list.named(planned) if ChapterSource["sha256", item["sha256"]] is None]
    if missing:
        raise Fail(f"no bytes stored for {', '.join(missing)}: a layer from above is installed as a release")
    return "build"


def build(job):
    """Step 5: every chapter of the new codex loaded and checked in a fresh sandbox, top to bottom, then its row,
    ``pending`` with the time it switches at. The row's id is the legislation's checksum: a codex that is the active
    one again is refused, and one the realm ran before takes its old row. So is a change that the update rules of the
    codex in force do not allow, and a codex with update rules that could not be asked (api.update_rules). A generator."""
    planned, vouched_by, listed = vouched(job)
    sources = {item["sha256"]: ChapterSource["sha256", item["sha256"]].source for _, item in change_list.named(planned)}
    out = legislation.build(planned, sources)
    if out["errors"]:
        raise Fail(out["errors"][0])
    entries = entries_of(job, planned, vouched_by, listed)
    codex_id = store.codex_id(planned.layers, planned.paths, entries)
    if announced(job) and codex_id != job.staged["announced"]["codex"]:
        raise Fail(f"the change list builds {codex_id}, not the {job.staged['announced']['codex']} the capital announced")
    current = codex.active()
    if current is not None and current.id == codex_id:
        raise Conflict(f"{codex_id} is already the active codex")
    if not announced(job):  # a quarter runs what its capital decided
        own = planned.layers[-1]
        legislation.refuse_acts(out["views"], planned.paths, own)
        update_rules.refuse_unusable(out["views"], own)
        yield from update_rules.check(current, update_rules.chapters(entries, own), job.proposal,
                                      job.change_list.get("department", ""), out["views"], own)
        job = InstallJob["id", job.id]
        if job.status != "running":
            return None
        update_rules.attribute(current, entries, own, job.proposal, job.change_list.get("department", ""))
    else:
        for chapter, word in job.staged["announced"].get("decided_by", {}).items():
            if chapter in entries:
                entries[chapter].update(decided_by=word["department"], held=word["held"])
    if len(json.dumps(entries)) > JSON_MAX:
        raise Fail(f"a codex of {len(entries)} chapters with these URLs is more than the realm stores per codex")
    when = activates_at_of(job)
    row = LayeredCodex["id", codex_id]
    was = view(row, *REUSED) if row is not None else None  # a legislation the realm ran before keeps its row
    if row is None:
        row = LayeredCodex(id=codex_id)
    row.layers, row.layer_paths, row.chapters = planned.layers, planned.paths, entries
    row.status, row.activates_at, row.proposal, row.failures = "pending", when, job.proposal, {}
    job.staged = {**job.staged, "codex": codex_id, "was": was, "replaces": listed["replaces"]}
    from api import propagation  # it imports this module

    # A quarter has no quarters to tell, and a release is installed only where no quarter stages it (``release_of``).
    if not announced(job) and "release" not in job.change_list:
        propagation.announce(job)
    if when > chain.now():
        return WAIT
    return "confirm" if announced(job) else "switch"


def confirm(job):
    """A quarter asks the capital which codex it requires now (``quarter_sync``: the one in force, or a pending one once
    due), at the switch time and after it, and goes on to the switch only if that is the codex it staged: one the
    capital has left, withdrawn, reverted or replaced by a newer, is never activated. A newer codex the capital
    announced is staged by its own job. A capital that does not answer leaves the quarter on its codex and the job
    paused, for an admin's ``codex_install_resume`` to ask again. A generator."""
    if not announced_by_my_capital(job):
        raise Fail(LEFT)
    try:
        reply = yield from quarters.ask(quarters.capital(), "quarter_sync", {})  # an empty report: no change to its record
        if not reply.get("ok"):
            raise Fail(f"the capital refused: {reply.get('error')}")
    except Exception as e:  # noqa: BLE001  rejected, trapped or refused: the codex is not confirmed
        job = InstallJob["id", job.id]
        if job.status == "running":
            job.status, job.error = "paused", f"the capital did not confirm the codex: {e}"[:500]
        return None
    job = InstallJob["id", job.id]
    if job.status != "running":
        return None
    job.error = ""
    required, staged = reply["codex"]["id"], job.staged["announced"]["codex"]
    if required != staged:
        raise Fail(f"the capital requires {required or 'no codex'}, not {staged}: a codex it has left is not switched to")
    return "switch"


def vouching_of(row):
    """The record that vouches for the release the install of ``row`` brings, or None: a job begun before the layers
    were staged brings none."""
    job = store.live_job()
    staged = job.staged if job is not None and job.staged.get("codex") == row.id else {}
    return staged.get("layers", {}).get("vouching")


def check_relayed(row):
    """Before the switch to ``row`` changes anything: refuse the release its install brings if the realm cannot keep it
    as a layer from above any more (api.links.check_from_above). A publish can come between the install's checks and
    its switch, and a switch that fails after the runtime has loaded the codex leaves the two apart."""
    vouching = vouching_of(row)
    if vouching is not None:
        links.check_from_above(vouching["release"]["source"], vouching["release"]["version"])


def keep_relayed(row):
    """At the switch to ``row``: if its install brought a release, this realm's record lists it, as the record that
    vouches for it lists it (api.links.relay_release)."""
    vouching = vouching_of(row)
    if vouching is not None:
        links.relay_release(vouching["release"], vouching["order"])


def finish(job):
    """Step 6, the switch: the pending codex becomes active and the previous one is kept, in this message. The
    active codex is checked first: already this one, nothing happens; another than the change list replaces, the
    install is stale and fails. The ``on_codex_activate`` hooks run in the message after (api.codex.switch): a hook
    never fails the switch (§9.3), and one that traps takes nothing of it with it."""
    waiting = LayeredCodex["id", job.staged["codex"]] if job.staged.get("codex") else None
    if waiting is None:
        raise Fail("nothing is staged")
    current = codex.active()
    if current is None or current.id != waiting.id:
        current_id = current.id if current else None
        if current_id != job.staged.get("replaces"):
            raise Fail(f"stale: the change list replaces {job.staged.get('replaces') or 'no codex'}, "
                       f"the active codex is {current_id or 'none'}")
        if waiting.status != "pending":
            raise Conflict(f"{waiting.id} is {waiting.status}, not pending")
        codex.switch(waiting)
        if "codex" in job.change_list:  # no vote of this realm's changed its legislation: the record says what did
            capital = job.staged["announced"]["capital"]
            audit("codex_taken_from_capital", "", capital, "install", {"codex": waiting.id, "job": job.id},
                  {"capital": capital, "why": TAKEN})
    job.step, job.status, job.finished_at = "switch", "done", chain.now()


# ---- A package: a single-file codex or an extension (core.packages).


def package_of(job):
    """The files of the package that ``job`` installs (core.packages.parse), or None when it installs a layered codex, or
    its list is not here yet."""
    listed = ChapterSource["sha256", job.change_list["checksum"]] if "checksum" in job.change_list else None
    if listed is None or not packages.is_package(listed.source):
        return None
    return packages.parse(listed.source, job.change_list["url"])


def text_of(files, path):
    """The text of the package's file ``path``, if it is stored."""
    row = ChapterSource["sha256", "sha256:" + files[path]["sha256"]] if path in files else None
    return row.source if row is not None else None


def code_path(job, manifest):
    """The file with the package's code, or None for an extension with no backend."""
    if not store.of_extension(job):
        return packages.HOOKS
    return packages.ENTRY if manifest.get("backend") else None


def manifest_of(job, files):
    """The package's manifest, checked as the registry's is, and the one the call named when it named one."""
    text, named = text_of(files, packages.MANIFEST), job.change_list
    if store.of_extension(job):
        manifest = extensions.checked_manifest(text, "the package")
        name, version = manifest.get("id") or manifest.get("name"), manifest.get("version")
        if manifest.get("kind") == "codex":
            raise Fail("the package is a codex: codex_install installs it")
        if not all(isinstance(part, str) and packages.safe(part) for part in (name, version)):
            raise Fail("the package's manifest names no id and version")
        extensions.fits_a_row("the package", "access", extensions.new_access(manifest))
    else:
        manifest = codex.read_manifest(text, "the package")
        name, version = manifest["id"], manifest["version"]
        if not all(packages.safe(part) for part in (name, version)):  # a codex is known by its id alone, never its name
            raise Fail("the package's manifest names no id and version: each is one part of a path, not empty")
        if manifest.get("kind") != "codex":  # the files an approval's digest covers are a codex's only by this mark
            raise Fail('the package\'s manifest does not say "kind": "codex": extension_install installs it')
        codex.runnable(manifest)
    wanted_name, wanted_version = named.get("name", name), named.get("version", version)
    if (wanted_name, wanted_version) != (name, version):
        raise Fail(f"the package is {name} {version}, not {wanted_name} {wanted_version}")
    return manifest, name, version


def sealed(job, files, manifest):
    """Who vouches for the package of ``files`` and ``manifest``, or a Fail when the realm requires it and nobody does
    (api.extensions.trust_package): the approval must name the digest of the files the install takes."""
    named = job.change_list
    namespace, _ = extensions.place(named["url"])
    return (yield from extensions.trust_package(named["checksum"], namespace, files, manifest))


def publishing(name, version, digest, but=""):
    """The running job, other than ``but``, that puts the files of another package of ``name`` and ``version`` (one of
    another package ``digest``) on the realm's frontend, or None."""
    return next((job.id for job in each(InstallJob, "status", "running")
                 if job.id != but and job.staged.get("publishing") == f"{name}@{version}"
                 and job.staged.get("files", job.change_list["checksum"]) != digest), None)


def fetch_package(job):
    """The package's manifest, then its code, one per message, kept under their checksums; then, for an extension, the
    trust policy, before anything of it is published. A codex's is asked at its switch. A generator."""
    files = package_of(job)
    if text_of(files, packages.MANIFEST) is None:
        return (yield from fetch_text(job, files, packages.MANIFEST))
    manifest, name, version = manifest_of(job, files)
    taken = sum(entry["size"] for path, entry in files.items() if packages.taken(path, manifest))
    if taken > extensions.INSTALL_BYTES_MAX:  # by the list's sizes, before any file but the manifest is fetched
        raise Fail(f"the package's files an install takes are {taken:,} bytes, more than the "
                   f"{extensions.INSTALL_BYTES_MAX:,} the realm takes in one install")
    code = code_path(job, manifest)
    if code is not None and text_of(files, code) is None:
        return (yield from fetch_text(job, files, code))
    if not store.of_extension(job):
        return WAIT if activates_at_of(job) > chain.now() else "switch"
    for path in files:
        if path.startswith("frontend/") and files[path]["size"] > extensions.FRONTEND_FILE_MAX:
            raise Fail(f"{path} is larger than the {extensions.FRONTEND_FILE_MAX} bytes the realm copies to its frontend")
    approver = yield from sealed(job, files, manifest)
    job = InstallJob["id", job.id]
    if job.status != "running":
        return None
    digest = extensions.listed_digest(files, manifest)
    extensions.refuse_overwrite(name, version, digest, job.change_list["checksum"], job.id)
    row = job.staged["row"] if "row" in job.staged else row_of(name)  # a step run twice keeps what it found first
    job.staged = {**job.staged, "approved_by": approver, "publishing": f"{name}@{version}", "files": digest, "row": row}
    return "publish_package"


def row_of(name):
    """What the realm runs as extension ``name`` now: its ``version`` and the identity of its ``files`` (the checksum of
    the package's list when it came from an address, else its package digest), or None when it is not installed."""
    ext = Extension["id", name]
    if ext is None or ext.status != "installed":
        return None
    return {"version": ext.version, "files": (ext.package or {}).get("checksum") or ext.digest or ""}


def stale_row(job, name):
    """Refuse to switch an extension whose row is no longer the one ``job`` found when it fetched its package: another
    install finished in between, or an uninstall. A job that ended later than a newer one would otherwise bring back
    the older version, and one that ended after an uninstall would install the extension again."""
    found, now = job.staged.get("row"), row_of(name)
    if now != found:
        def said(row):
            return f"{row['version']} ({row['files'] or 'no recorded files'})" if row else "not installed"

        raise Fail(f"stale: {name} was {said(found)} when this install began and is {said(now)} now")


def stop_installs_of(name, reason):
    """End every running install of extension ``name``, with ``reason``."""
    for job in list(each(InstallJob, "status", "running")):
        if store.of_extension(job) and name in extension_of(job):
            fail(job, reason)


def extension_of(job):
    """The names the running install ``job`` is known by: the one its call gave, the one it publishes, and the one its
    package's manifest gives once it is fetched."""
    names = {job.change_list.get("name"), job.staged.get("publishing", "").partition("@")[0]}
    try:  # a list or a manifest the job has not checked yet may be one it refuses: then it is known by the rest
        files = package_of(job)
        if files is not None and text_of(files, packages.MANIFEST) is not None:
            names.add(manifest_of(job, files)[1])
    except Fail:
        pass
    return names - {None, ""}


def fetch_text(job, files, path):
    body = yield from packages.fetch(files, path, MAX_CHAPTER)
    if InstallJob["id", job.id].status != "running":  # stopped while the file was fetched
        return None
    url = files[path]["url"]
    text = store.decoded(url, 200, body, MAX_CHAPTER, is_json=path == packages.MANIFEST)
    try:
        store.store_chapter("sha256:" + files[path]["sha256"], text)
    except Fail as e:
        raise Fail(f"{url}: {e}")
    return "fetch_package"


def publish_package(job):
    """The extension's next ``frontend/`` file, copied to the realm's frontend, where the registry's go too
    (api.extensions.publish_frontend). A generator."""
    files, frontend = package_of(job), Realm["1"].frontend_canister_id
    manifest, name, version = manifest_of(job, files)
    paths, done = sorted(path for path in files if path.startswith("frontend/")), job.staged.get("published", 0)
    if not frontend or done >= len(paths):
        return "switch"
    path, digest = paths[done], extensions.listed_digest(files, manifest)
    keys = [f"/ext/{name}/{version}/{each_path}" for each_path in paths]
    if done == 0:  # before the first file goes: the folder is this package's, or the package is refused
        extensions.claim_folder(name, version, digest, keys)
    body = yield from packages.fetch(files, path, extensions.FRONTEND_FILE_MAX)
    if InstallJob["id", job.id].status != "running":
        return None
    key = f"/ext/{name}/{version}/{path}"
    try:
        yield from store_files(frontend, [(key, packages.content_type(path), body, files[path]["sha256"])],
                               EXT_HEADERS)
    except Exception as e:  # noqa: BLE001  the realm's frontend rejected it, or ran out of cycles
        raise Fail(f"the realm's frontend did not store {key}: {str(e)[:200]}")
    job = InstallJob["id", job.id]
    if job.status != "running":  # stopped while the file was on its way: the reason stays, the file is noted again
        extensions.renote(name, version, digest, keys)
        return None
    job.staged = {**job.staged, "published": done + 1}
    return "publish_package"


def finish_package(job):
    """The package in place: the extension's row, or the single-file codex active, once the trust policy accepts it, and
    its ``init`` run (api.codex.adopt). A generator."""
    files = package_of(job)
    manifest, name, version = manifest_of(job, files)
    code = code_path(job, manifest)
    source = text_of(files, code) if code else ""
    named = {key: job.change_list[key] for key in ("url", "checksum")}
    if store.of_extension(job):
        stale_row(job, name)
        # Asked again: the files took messages to publish, and an approval or the trust policy may have changed since.
        approver = yield from sealed(job, files, manifest)
        job = InstallJob["id", job.id]
        if job.status != "running":
            return
        stale_row(job, name)
        extensions.adopt(name, version, manifest, source, named, digest=extensions.listed_digest(files, manifest))
        done = {"approved_by": approver, "installed": f"{name}@{version}"}
    else:
        approver = yield from sealed(job, files, manifest)
        if InstallJob["id", job.id].status != "running":
            return
        job_id = job.id

        def running():
            return InstallJob["id", job_id].status == "running"

        def switched(key):  # the job ends done in the message that switches, so a later failure finds it ended
            ended(InstallJob["id", job_id], {"approved_by": approver, "codex": key})

        yield from codex.adopt(manifest, source, codex.digest_of(manifest, source), job.proposal,
                               job.change_list.get("department", ""), still=running, switched=switched)
        return
    ended(InstallJob["id", job.id], done)


def ended(job, done):
    """``job`` is done, with what it installed (``done``)."""
    job.staged, job.step, job.status, job.finished_at = done, "switch", "done", chain.now()


def switch_step(job):
    return finish(job) if package_of(job) is None else finish_package(job)


RUN = {"fetch_change_list": fetch_change_list, "check_change_list": check_change_list,
       "fetch_chapters": fetch_chapters, "check_sources": check_sources, "build": build, "confirm": confirm,
       "fetch_package": fetch_package, "publish_package": publish_package, "switch": switch_step}


# ---- What the steps share.


def prepared(job):
    """The stored change list, parsed, or the one a release install built, applied to this realm: ``(change list, the
    realm's source id, its own layer after the change)``. Steps 2 to 5 start here; it reads only stored rows, so it
    answers the same every time."""
    if "listed" in job.staged:  # built from a record (a release), or sent by the capital (its codex whole)
        listed = job.staged["listed"]
    else:
        listed = change_list.parse(ChapterSource["sha256", job.change_list["checksum"]].source)
    current, realm = codex.active(), store.own_source()
    realm, own = change_list.apply(listed, realm, current.id if current else None, own_layer(current, realm))
    return listed, realm, own


def vouched(job):
    """``prepared`` and then the layers the job staged: the plan of the new codex, who vouches for each chapter, the
    change list."""
    listed, realm, own = prepared(job)
    if "layers" not in job.staged:  # begun before they were staged: no record was read, and a release finds none
        stage_layers(job, [])
    layers = job.staged["layers"]
    planned, vouched_by = change_list.vouch(listed, realm, layers["relays"], own, layers["vouchers"])
    return planned, vouched_by, listed


def own_layer(current, realm):
    """The realm's own layer in the active codex, in the shape ``plan`` takes: empty under a legacy codex or none."""
    chapters, calendar = {}, None
    if isinstance(current, LayeredCodex) and current.layers[-1] == realm:
        for chapter, entry in current.chapters.items():
            subject_matter = chapter.rpartition("/")[2]
            if entry["source"] != realm:
                continue
            if subject_matter == change_list.CALENDAR:
                calendar = entry["sha256"]
            else:
                chapters[subject_matter] = entry["sha256"]
    return {"chapters": chapters, "calendar": calendar}


def installed_layers(current, realm):
    """The layers from above that the active codex runs, top to bottom, as it runs them: each ``{source, version,
    published, chapters, calendar, vouched_by}``, the release it installed, when its publisher published it (None for a
    layer installed before that was kept) and the source whose record vouched for it. None under a legacy codex or
    none."""
    if not isinstance(current, LayeredCodex):
        return []
    layers = {}
    for chapter, entry in current.chapters.items():
        source, _, subject_matter = chapter.rpartition("/")
        if source == realm:
            continue
        layer = layers.setdefault(source, {"source": source, "version": entry["version"], "chapters": {},
                                           "calendar": None, "vouched_by": entry["vouched_by"],
                                           "published": entry.get("published")})
        if subject_matter == change_list.CALENDAR:
            layer["calendar"] = entry["sha256"]
        else:
            layer["chapters"][subject_matter] = entry["sha256"]
    return [layers[source] for source in current.layers if source in layers]


def activates_at_of(job):
    """When the codex switches: its proposal's ``effective_at``, or 0 for as soon as it is built; in a quarter, the time
    the capital announced."""
    if announced(job):
        return job.staged["announced"]["at"]
    proposal = Proposal["id", job.proposal] if job.proposal else None
    return proposal.effective_at if proposal is not None else 0


def entries_of(job, planned, vouched_by, listed):
    """What the codex row keeps per chapter (§8, §9.1): its source, version and checksum, who vouched for it, when the
    release it belongs to was published (``published``: compliance orders releases by it, §11.6), and how and when its
    bytes came: fetched by this job, as the active codex already had them, or found stored."""
    current = codex.active()
    before = current.chapters if isinstance(current, LayeredCodex) else {}
    urls = {entry["chapter"]: entry for entry in listed["set"]}
    published = published_times(job, before)
    fetched_now = job.staged.get("fetched", {})
    entries = {}
    for chapter, item in change_list.named(planned):
        sha256 = item["sha256"]
        if sha256 in fetched_now and (chapter in urls or announced(job)):  # a quarter's are all from its capital
            now = fetched_now[sha256]
            route = now.get("route", "https")  # a job begun before the route was noted fetched by URL alone
            came = {"route": route, "url": urls[chapter]["urls"][now["url"]] if route == "https" else "",
                    "fetched_at": now["at"], "size": stored_size(sha256)}
        elif chapter in before and before[chapter]["sha256"] == sha256:
            came = {k: before[chapter].get(k) for k in ("route", "url", "fetched_at", "size")}
        else:
            came = {"route": "stored", "url": "", "fetched_at": chain.now(), "size": stored_size(sha256)}
        entries[chapter] = {"source": item["source"], "version": item["version"], "sha256": sha256,
                            "vouched_by": vouched_by[chapter], **came}
        if published.get((item["source"], item["version"])) is not None:
            entries[chapter]["published"] = published[(item["source"], item["version"])]
    return entries


def published_times(job, before):
    """When the publisher published the release of each layer from above that the new codex runs, ``{(source, version):
    seconds}``: the release this job installs, as the record that vouches for it lists it (every record entry carries
    it, and a relay copies it), and the releases the active codex already runs, as it kept them. A layer installed
    before the time was kept has none: ``sync_checks.running_layers`` looks for it among the releases a check found, and
    compliance reads a version it cannot place as no reason to be behind (§11.6)."""
    times = {(entry["source"], entry["version"]): entry.get("published") for entry in before.values()}
    vouching = job.staged.get("layers", {}).get("vouching")
    if vouching is not None:
        release = vouching["release"]
        times[(release["source"], release["version"])] = release["published"]
    return times


def stored_size(sha256):
    """The size of the bytes stored under ``sha256``: the change list's when it gives one, which they were checked
    against, and for a chapter a realm served, the only size there is."""
    return len(ChapterSource["sha256", sha256].source.encode())
