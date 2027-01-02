import hashlib
import json

from core import candid
from core import auth, chain
from core import compliance, ledger_log, localtime, ranges, sync_log
from core.db import (DRAFTS, Conflict, Fail, Forbidden, Unavailable, each, find, first, latest, named, next_id, page,
                     page_by, sized, view, window)
from ggg import (AllocationRule, Budget, Contract, Department, External, FinancialReport, FiscalPeriod, Fund, Invoice,
                 LedgerEntry, Loan, Member, MemberRealm, NFTToken, Organization, PaymentAccount, Realm, TaxDeclaration, Token,
                 Transfer, Treasury)
from ggg.finance.budget import KINDS
from core.op import op
from core.pending import money, quoted, readable, you_sign
from core.ratio import ONE, PERCENT
from api.proposals import realm_wide, root

CONFIG = ("epoch", "anchor_month", "source_fund", "auto_allocate", "sweep")
# Realms GOS names its treasury epochs; GGG has their length.
EPOCHS = {"monthly": 30 * 86400, "quarterly": 91 * 86400, "yearly": 365 * 86400}
REGISTRY = 100  # tokens, and NFT collections, a realm can register: treasury_view lists them all
REFRESH = 20  # invoices one invoice_refresh checks: one ledger call each, and one more for each it finds paid (collect)
MIGRATE_PAGE = 500  # transfers one message of the pass after an upgrade reads
MONEY_MAX = 2**128 - 1  # GGG's Money (0.3.1, ggg#79): any token's smallest units
FEE = "ledger_fee"  # the category of the ledger's fee on a payment: a cost of paying, not a budgeted one
IN_FORCE = ("adopted", "extended")  # the statuses of a budget line that caps spending
ITEM_FIELDS = ("concept", "amount", "quantity", "unit", "legislation")
TRANSFER = ("id", "sender", "to", "symbol", "amount", "ledger_tx", "status", "at", "payroll", "due_at", "budget", "committed",
            "contract")  # what a list of transfers shows
LINE = ("id", "category", "kind", "planned", "reserved", "committed", "actual", "status", "proposal")  # what a line shows
PERIOD_UNITS = ("day", "working_day", "month", "year")
# A new realm has the fund its treasury's source_fund names (setup.start); a realm made before it did may not, and then
# books no invoice payment (realms-gos#740). receive refuses in these words, and realm_monitor reports them.
# What a payment that cannot be moved says when its ledger fee changed after it was booked (realms-gos#781).
FEE_CHANGED = ("the ledger fee changed since this payment was booked: it was booked with a fee of {booked}, and the "
               "fee is now {now}. It is not moved until the difference is booked (invoice_fee_rebook, realms-gos#781)")
# What realm_monitor reports once a fund has paid a fee difference: a decided spend, and a pattern worth seeing.
FEE_DIFFERENCES = ("ledger fee differences booked on funds this treasury epoch, to move invoice payments at another "
                   "fee than the one they were booked with: {count}, each by its fund owner's decision; each payment "
                   "keeps its record (invoice_fee_rebook, realms-gos#781)")
# What realm_monitor reports while booked payments wait in their invoices' accounts (realms-gos#755).
UNCOLLECTED = ("invoice payments booked but not yet moved into the realm's account, from which it pays out: {count}. "
               "Each is moved at the next invoice_refresh naming its invoice, unless its payment says why it is stuck "
               "(realms-gos#755)")
# What realm_monitor reports if the count above ever falls below zero: a write path took off a payment it never held.
COUNT_BROKEN = ("the count of invoice payments waiting to be moved is {count}, below zero: a payment was taken off it "
                "that it never held, so it no longer says how many wait (realms-gos#755)")
NO_SOURCE_FUND = ("the treasury's source fund {}, which receives invoice payments, does not exist: create it with "
                  "fund_create, or name another fund with treasury_configure (source_fund)")


# --- ledger calls ---------------------------------------------------------------------------------

def blob(data):
    return 'blob "' + "".join(f"\\{b:02x}" for b in data) + '"'


# The principals no payment may go to, and why: what is sent there is lost.
NOWHERE = {"aaaaa-aa": "the management canister, which can never send it on again",
           "2vxsx-fae": "the anonymous principal, which nobody controls"}
PRINCIPAL_TEXT = "the text of a principal, groups of letters and digits joined by dashes"


def lost(address):
    """Why money sent to ``address`` could never be spent again, or "" for an address it could."""
    return f"{address} is {NOWHERE[address]}: what the realm sent there would be lost" if address in NOWHERE else ""


def account_id(value):
    """``value``, the owner of a ledger account, when it is a valid account id: the text of a principal that somebody
    can spend from (``lost``). Anything else is refused, so that what a ledger call names as an account is always one."""
    if not chain.is_principal(value):
        raise Fail(f"{quoted(str(value)[:60])} is not a valid account id: a ledger account is named by {PRINCIPAL_TEXT}")
    if lost(value):
        raise Fail(f"{lost(value)}, so it is no account a payment goes to")
    return value


def account(owner, sub=None):
    return (f'record {{ owner = principal {candid.quote(account_id(owner))}; '
            f'subaccount = {"opt " + blob(sub) if sub else "null"} }}')


def text(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def icrc1_arg(to, amount, memo, fee=None, created_at=None, from_sub=None):
    """The argument of an ICRC-1 transfer of ``amount`` to the account ``to`` (as ``account`` writes it), with ``memo``
    and, when given, the ``fee`` and the ``created_at`` time in seconds that make it recognisable as a repeat. It leaves
    the realm's main account, or its subaccount ``from_sub``."""
    fee_text = f"opt ({fee} : nat)" if fee is not None else "null"
    time_text = f"opt ({created_at * 1_000_000_000} : nat64)" if created_at is not None else "null"
    from_text = f"opt {blob(from_sub)}" if from_sub else "null"
    return (f"(record {{ to = {to}; amount = {amount} : nat; fee = {fee_text}; memo = opt {blob(memo)}; "
            f"from_subaccount = {from_text}; created_at_time = {time_text} }})")


def subaccount(invoice_id):
    return invoice_id.encode().ljust(32, b"\0")


def nat(reply):
    return candid.number(reply)


def balance_of(ledger, sub):
    reply = yield from chain.call(ledger, "icrc1_balance_of", f"({account(chain.self_id(), sub)})")
    return nat(reply)


def is_block_index(value):
    # bool is an int in Python, but ``true`` is not a block index
    return type(value) is int and value >= 0


def by_hash(value):
    """The fields of a parsed record or variant by their Candid number: a decoder that does not know the names prints a
    number for each."""
    if not isinstance(value, dict):
        return {}
    return {candid.idl_hash(k) if isinstance(k, str) else k: v for k, v in value.items()}


def outcome(reply):
    """How a ledger answered a payout: ``(status, ledger_tx)``. The ledger speaks the standard ICRC-1 result.
    ``completed``: ``Ok`` with the block index. ``failed``: ``Err``; only then did the ledger certainly not move the
    tokens. Anything else is ``unconfirmed``: the tokens may have left, so the books must not be reversed until
    someone checks the ledger."""
    try:
        (answer,) = candid.Reader(reply).args()
    except Exception:  # a hostile reply can also overflow or recurse; whatever goes wrong, the answer is unclear
        return "unconfirmed", None
    if not isinstance(answer, dict):
        return "unconfirmed", None
    fields = by_hash(answer)
    ok = fields.get(candid.idl_hash("Ok"))
    if is_block_index(ok):
        return "completed", str(ok)
    if candid.idl_hash("Err") in fields:
        return "failed", None
    return "unconfirmed", None


def asked_fee(reply):
    """The fee a ledger asks for when it refused a transfer with ``BadFee``, else None."""
    try:
        (answer,) = candid.Reader(reply).args()
    except Exception:  # noqa: BLE001  a hostile reply says nothing
        return None
    bad_fee = by_hash(by_hash(by_hash(answer).get(candid.idl_hash("Err"))).get(candid.idl_hash("BadFee")))
    fee = bad_fee.get(candid.idl_hash("expected_fee"))
    return fee if type(fee) is int and fee >= 0 else None


# --- books ----------------------------------------------------------------------------------------

def currency():
    realm = Realm["1"]
    if realm and realm.accounting_currency:
        return realm.accounting_currency
    return next((t.id for t in Token.load_some(1, REGISTRY) if t.active), "")


def refuse_inactive(symbol):
    """Refuse something new in ``symbol`` while it is a deactivated token (``token_set_active``)."""
    token = Token["id", symbol or ""]
    if token and not token.active:
        raise Conflict(f"{token.id} is deactivated: nothing new is owed in it until it is activated again "
                       "(token_set_active)")


def active(symbol):
    """The registered token ``symbol``, for something new in it (``refuse_inactive``)."""
    refuse_inactive(symbol)
    return find(Token, symbol)


def decimals_of(symbol):
    token = Token["id", symbol] if symbol else None
    return token.decimals if token else 0


def rounding_of(token):
    """The decimals legislation counts ``token`` (a Token, or a symbol) in: its own, or 2, the cent, at most its
    decimals. Money computed from a Ratio or a Rate is rounded to that (realms.legislation.rates)."""
    token = Token["id", token] if isinstance(token, str) and token else token if not isinstance(token, str) else None
    if not token:
        return 0
    from realms.legislation.rates import CENTS

    return token.rounding if token.rounding is not None else min(CENTS, token.decimals)


def valid_rounding(rounding, decimals, name="rounding"):
    """Refuse a ``rounding`` that is no whole number or above the token's ``decimals`` (GGG: InvalidArgument)."""
    if rounding is None:
        return
    if isinstance(rounding, bool) or not isinstance(rounding, int) or not 0 <= rounding <= int(decimals):
        raise Fail(f"{name} is a whole number from 0 to the token's decimals, {decimals}, not {rounding!r}")


def owner_of(fund):
    return fund.department or root()


def period_at(t):
    """The fiscal period covering ``t``, if any. Periods open in order, so their ids follow time."""
    lo, hi, found = 1, FiscalPeriod.max_id(), None
    while lo <= hi:
        mid = (lo + hi) // 2
        p = FiscalPeriod.load_some(mid, 1)[0]
        if p.starts_at <= t:
            found, lo = p, mid + 1
        else:
            hi = mid - 1
    return found if found and t < found.ends_at else None


def period():
    """The fiscal period covering now; refuses if it is closed (I-FIN-5)."""
    p = period_at(chain.now())
    if p is not None and p.status != "open":
        raise Conflict(f"fiscal period {p.id} is {p.status}")
    return p


def slot(fund, p, category):
    return f"{fund.id}:{p.id}:{category}"


def tally(p, e):
    """Add ``e`` to its period's running statements and chain it into the period's source hash."""
    s = p.statements
    key = f"{e.kind}:{e.category}:{e.symbol}"
    a = s["accounts"].get(key, {"debit": 0, "credit": 0})
    s["accounts"][key] = {"debit": a["debit"] + e.debit, "credit": a["credit"] + e.credit}
    if e.kind == "asset" and e.fund is not None:
        k = f"{e.fund.id}:{e.symbol}"
        s["fund_balances"][k] = s["fund_balances"].get(k, 0) + e.debit - e.credit
    s["debit"], s["credit"] = s["debit"] + e.debit, s["credit"] + e.credit
    p.statements = s
    line = json.dumps([e.id, e.transaction, e.debit, e.credit, e.symbol])
    p.source_hash = hashlib.sha256((p.source_hash + line).encode()).hexdigest()


def caps_spending(b):
    """A line caps spending when it is in force and plans an expense: a revenue line caps nothing."""
    return b.status in IN_FORCE and b.kind == "expense"


def has_adopted_budget(fund, p):
    """The fund has an adopted line in the period, of either kind: its budget is adopted."""
    return any(b.status == "adopted" and b.fund.id == fund.id for b in p.budgets)


def available(b):
    """What a line can still pay from: its plan less what it has reserved, committed and spent (ggg I-FIN-9)."""
    return b.planned - b.reserved - b.committed - b.actual


def describe(b):
    return f"line {b.id} ({b.fund.id}, {b.period.id}, {b.category})"


def refuse_short(b, asked, committed):
    """Refuse a payment of ``asked`` that line ``b`` cannot meet from the money it draws on: its committed money when
    ``committed``, else its available credit. The message says by how much the line is short."""
    has, what = (b.committed, "committed") if committed else (available(b), "available")
    if asked > has:
        raise Conflict(f"{describe(b)} has {has} {what}; the transfer of {asked} is {asked - has} short")


def refuse_overspend(p, lines, committed=False):
    """A budget line's plan is a ceiling: refuse lines that would take its actual past the credit it has available, or,
    for a ``committed`` payment, past its committed money (members amend the budget to spend more). An adopted budget is
    exhaustive: once a fund has one for the period, spending in a category it has no line for is refused too (not the
    ledger's fee). Only spending counts: a reversal frees budget and is never refused."""
    spent = {}
    for kind, category, debit, credit, fund in lines:
        if kind == "expense" and fund is not None and p is not None:
            key = slot(fund, p, category)
            spent[key] = (fund, category, spent.get(key, (None, None, 0))[2] + debit - credit)
    for key, (fund, category, asked) in spent.items():
        if asked <= 0:
            continue
        in_force = [b for b in each(Budget, "slot", key) if caps_spending(b)]
        for b in in_force:
            refuse_short(b, asked, committed)
        if not in_force and category != FEE and has_adopted_budget(fund, p):
            raise Conflict(f"the adopted budget of fund {fund.id} for {p.id} has no expense line for {category}: amend "
                           f"the budget to spend on it")


def post(p, lines, symbol, description="", **refs):
    """One balanced transaction: lines are (kind, category, debit, credit, fund). The only place entries are
    booked, so it keeps fund balances, adopted budgets' actuals and the period's statements, and it refuses
    what would overspend an adopted budget."""
    refuse_overspend(p, lines)
    tx = f"T-{LedgerEntry.max_id() + 1}"
    for kind, category, debit, credit, fund in lines:
        e = LedgerEntry(id=f"LE-{LedgerEntry.max_id() + 1}", transaction=tx, kind=kind, category=category,
                        debit=debit, credit=credit, symbol=symbol, fund=fund, period=p, at=chain.now(),
                        description=description, **refs)
        if kind == "asset" and fund is not None:
            held = fund.balances
            fund.balances = {**held, symbol: held.get(symbol, 0) + debit - credit}
        if p is None:
            continue
        tally(p, e)
        if kind == "expense" and fund is not None:
            for b in each(Budget, "slot", slot(fund, p, category)):
                if caps_spending(b):
                    b.actual += debit - credit
    return tx


def balance(fund, symbol):
    return fund.balances.get(symbol, 0)


def adopted_rule(fund):
    return AllocationRule["id", fund.allocation_rule] if fund.allocation_rule else None


# --- transfers ------------------------------------------------------------------------------------

def payout_owner(to):
    """The owner whose payout accounts pay ``to``: the one its reference names, and no other. A bare principal is a user,
    ``User:<p>``; an organization only when it is written ``Organization:<id>``; any other kind (a follower realm) as
    written, which keeps none. An organization whose id reads as a user's is never the payee of a payment to that user."""
    kind, sep, _ = to.partition(":")
    return to if sep and kind else f"User:{to}"


def payout_account(to, symbol):
    """The payout account of ``to`` for ``symbol``: the first one that names it, saved under the owner ``to`` names
    (``payout_owner``). None when there is none."""
    for a in each(PaymentAccount, "owner", payout_owner(to)):
        if a.symbol == symbol:
            return a
    return None


def address(to, symbol):
    a = payout_account(to, symbol)
    if a is not None:
        return a.address
    return to.removeprefix("User:").removeprefix("Follower:").removeprefix("MemberRealm:")  # a user, or a linked realm, is paid at its principal


def not_the_fee(args):
    """The ledger's fee is booked by the realm under its own category, which budgets do not cap: a caller cannot name
    it for a payment or a budget line, or the payment would spend past an adopted budget."""
    if args.get("category") == FEE:
        raise Fail(f"{FEE} is the category of the ledger's fee, which the realm books itself")


def spending(fund, category, amount, fee):
    return [("expense", category, amount, 0, fund), ("expense", FEE, fee, 0, fund)]


def charged_line(p, fund, category):
    """The budget line a payment of ``category`` from ``fund`` is charged to: the one in force in period ``p``, if any."""
    if p is None:
        return None
    return next((b for b in each(Budget, "slot", slot(fund, p, category)) if caps_spending(b)), None)


def standing_line(t):
    """The line that stands now for the one ``t`` was charged to: it, or the line that replaced it and carried its money;
    none once its period has closed."""
    return next((b for b in each(Budget, "slot", Budget["id", t.budget].slot) if caps_spending(b)), None)


def reserve(p, fund, to, symbol, amount, category, description="", payroll=None, seat="", salary=0, committed=False,
            due_at=0, **refs):
    """Book a payment of ``amount`` from ``fund`` and record its transfer: ``scheduled`` when it falls due at ``due_at``,
    else about to be sent. The line it is charged to pays it from its committed money when ``committed``, else from its
    available credit (ggg I-FIN-9). A fund with no line in force charges none."""
    fee = find(Token, symbol).fee
    lines = spending(fund, category, amount, fee) + [("asset", "cash", 0, amount + fee, fund)]
    refuse_overspend(p, lines, committed)  # post refuses too, but only after the transfer row below is written
    line = charged_line(p, fund, category)
    drawn = committed and line is not None
    paid_for = refs["contract"].id if "contract" in refs else ""
    t = Transfer(id=next_id(Transfer, "TR"), sender=f"Fund:{fund.id}", to=to, symbol=symbol, amount=amount,
                 status="scheduled" if due_at else "sending", at=chain.now(), payroll=payroll, seat=seat,
                 salary=salary, contract=paid_for, due_at=due_at, budget=line.id if line else "", committed=drawn)
    if drawn:
        line.committed -= amount  # it becomes the available credit that post spends, so post's own check passes
    post(p, lines, symbol, description or f"{t.id} to {to}", transfer=t, **refs)
    return t


def resume(start=1):
    """A transfer of an earlier release is migrated, and indexed, when it is first read, so what the indexes find (the
    payments on a contract, the transfers still owed) is complete only once every one is. After an upgrade, read them all,
    a page a message: the rebuild of the status index loads each page, which migrates it."""
    cursor = Transfer.rebuild_field_index("status", from_id=start, batch=MIGRATE_PAGE)
    if cursor is not None:
        chain.set_timer(0, lambda: resume(cursor))


def open_or_none(p):
    """``p`` when it is an open fiscal period. A period that has closed takes no entry (I-FIN-5): what is booked in none
    refunds a fund or moves money the books must show, and leaves the closed period's statements as they were (a restating
    report corrects them)."""
    return p if p is not None and p.status == "open" else None


def booking_period():
    """The period an entry that cannot be refused is booked in: the one covering now, if it is open."""
    return open_or_none(period_at(chain.now()))


def booked_period(t):
    """The fiscal period ``t`` was booked in, which takes its reversal while it is open: a transfer scheduled in one
    period can be cancelled in a later one. A period does not close while it holds a transfer that is scheduled,
    sending, pending or unconfirmed (``period_close``), so a closed one is the exception, and the reversal is booked in
    none."""
    return open_or_none(next(iter(t.ledger_entries)).period)


def reverse(t, why, status="failed"):
    """Undo the books of ``t`` and give back what it charged, to the stage it came from (ggg I-FIN-9). It refuses nothing:
    a transfer whose call has been made must end in a final state."""
    lines = [(e.kind, e.category, e.credit, e.debit, e.fund) for e in t.ledger_entries]
    post(booked_period(t), lines, t.symbol, f"reversal of {t.id}: {why}", transfer=t)
    line = standing_line(t) if t.committed else None
    if line is not None:
        line.committed += t.amount
    t.status = status


def withheld(t):
    """Whether ``t`` is part of a salary that pays the employee's own overdue invoice instead (payroll_run)."""
    return bool(t.payroll) and t.to.startswith("Invoice:")


def send(t):
    """Send the ledger transfer of ``t``, which is ``sending``: once, with its id as memo and the second it goes out as
    its created_at_time, so that a ledger that knows it already answers Duplicate. The answer decides it; with none,
    it is ``unconfirmed``: the money may have left, and only the ledger's log can show where it went
    (``transfer_revert``). A transfer no longer ``sending``, or sent already, is not sent: a payroll's loop that waited
    for an answer may come back to one that was reversed and paid again meanwhile (``recover_stopped``), and the reply
    says its status. A definite answer that comes for one taken meanwhile for ``unconfirmed`` decides it, while it still
    is. A generator."""
    t = find(Transfer, t.id)  # as it is now: a recovery may have changed it while an earlier call of a batch waited
    if t.status != "sending" or t.sent_at:
        return {"transfer": t.id, "status": t.status, "error": f"not sent: it is {t.status}"}
    token = find(Token, t.symbol)
    t.sent_at = chain.now()
    try:
        to = account(chain.self_id(), subaccount(t.invoice.id)) if withheld(t) else account(address(t.to, t.symbol))
        arg = icrc1_arg(to, t.amount, t.id.encode(), created_at=t.sent_at)
    except Fail as e:
        # The payee has no valid account id to be paid at. Nothing has been sent: this payment fails on its own, its
        # money goes back, and the next one of a batch is paid.
        reverse(t, str(e)[:200])
        return {"transfer": t.id, "status": t.status, "error": str(e)[:200]}
    try:
        reply = yield from chain.call(token.ledger, "icrc1_transfer", arg)
    except Exception as e:  # noqa: BLE001  a reject, a timeout among them: nothing says the money did not leave
        reply, status, tx = str(e), "unconfirmed", None
    else:
        status, tx = outcome(reply)
    t = find(Transfer, t.id)  # read again: the instance read before the call cannot see a reversal made meanwhile
    if t.status == "sending" or (t.status == "unconfirmed" and status != "unconfirmed"):
        if status == "failed":
            reverse(t, reply[:200])
        else:
            t.status, t.ledger_tx, t.reply = status, tx or "", reply[:200]
    return {"transfer": t.id, "status": t.status, **({"ledger_tx": tx} if tx else {"error": reply[:200]})}


def fund_department(args):
    return owner_of(find(Fund, args["fund"]))


def transfer_fund(t):
    kind, _, key = t.sender.partition(":")
    if kind != "Fund":
        raise Fail(f"{t.id} was not paid from a fund")
    return find(Fund, key)


def positive(args, key="amount"):
    amount = int(args[key])
    if amount <= 0:
        raise Fail(f"{key} must be positive")
    return amount


def paying_a_follower(args, proposal=""):
    """The fact of a transfer_create call that is not one of its arguments (GGG's derived facts): the compliance its
    recipient, if a follower, last reported, for the legislation of a source that pays only compliant followers."""
    return {"follower_compliance": compliance.of_follower(args.get("to"))}


def due_date(args):
    """The ``due_at`` of a transfer_create call, in seconds: it lies after the call, or the transfer is paid at once and
    this is 0 (ggg I-FIN-10)."""
    due = int(args.get("due_at") or 0)
    if due and due <= chain.now():
        raise Fail("due_at must lie after the call")
    return due


def refuse_over_contract(args):
    """A payment on a contract is in its symbol and leaves the payments on it within its value (ggg I-FIN-11)."""
    contract, amount = find(Contract, args["contract"]), positive(args)
    symbol = args.get("symbol") or currency()
    if symbol != contract.symbol:
        raise Fail(f"a transfer for contract {contract.id} is in {contract.symbol}, not {symbol}")
    left = contract.value - Transfer.paid_on(contract.id)
    if amount > left:
        raise Conflict(f"contract {contract.id} has {left} left of its value; the transfer of {amount} is "
                       f"{amount - left} over")


def refuse_invalid_payout_account(to, symbol):
    """A payee whose payout account for ``symbol`` does not hold a valid account id, or holds one where money would be
    lost (``lost``), as one saved by an earlier release may, is not paid until its owner replaces it; nor is a payee
    with none whose own principal is one of those. Any other payee with no account is paid at its own principal, and
    ``send`` fails that one payment if it is not one."""
    saved = payout_account(to, symbol)
    if saved is not None and not chain.is_principal(saved.address):
        raise Fail(f"the payout account {saved.id} of {to} is not a valid account id: its owner replaces it with the "
                   "text of a principal before it can be paid")
    if saved is not None and lost(saved.address):
        raise Fail(f"the payout account {saved.id} of {to} cannot be paid: {lost(saved.address)}. Its owner replaces it "
                   "with the principal of an account they can spend from")
    own = to.removeprefix("User:").removeprefix("Follower:").removeprefix("MemberRealm:")  # paid at its principal
    if saved is None and lost(own):
        raise Fail(f"{lost(own)}: a payment names an account somebody can spend from")


def refuse_unpayable(args):
    """What a transfer_create call meets whatever its fund holds: it does not name the ledger's fee, one due later falls
    due after the call and is in an active token, it keeps a contract's payments within its value, its payee's payout
    account, if it has one, holds a valid account id and its budget line can pay it. It runs when the call is filed and
    again when the proposal that carries it applies, so that two proposals that together overpay cannot both execute
    (ggg I-FIN-9, I-FIN-11)."""
    not_the_fee(args)
    due = due_date(args)
    if args.get("contract"):
        refuse_over_contract(args)
    symbol = args.get("symbol") or currency()
    refuse_invalid_payout_account(args["to"], symbol)
    token = active(symbol) if due else find(Token, symbol)
    lines = spending(find(Fund, args["fund"]), args.get("category", "transfer"), positive(args), token.fee)
    refuse_overspend(period(), lines, bool(args.get("committed")))


def payees(args):
    """Whom a transfer_create call pays, who may not decide it (ggg: a treasurer never pays themselves): the principal
    the money goes to (``address``), the user or follower realm ``to`` names, with or without its ``User:`` or
    ``Follower:``, and the people of the organization it names."""
    from api.justice import people  # it imports this module

    to = str(args.get("to") or "")
    plain = to.removeprefix("User:").removeprefix("Follower:").removeprefix("Organization:")
    paid = {to, plain, address(to, args.get("symbol") or currency())}
    if to.startswith("Organization:"):  # the organization ``to`` names, as payout_owner reads it, and no other
        paid |= people(to)
    return paid - {""}


@op("transfer.create", governed=fund_department, parties=payees, returns="transfer", check=refuse_unpayable,
    derived=paying_a_follower)
def transfer_create(c, args):
    """Pay ``amount`` of ``symbol`` (default the realm currency) from ``fund`` to ``to`` (principal, user or org); the
    fund must also cover the ledger fee. Optional ``category`` (default transfer), ``description``, ``contract``, ``due_at``
    (seconds: the transfer is scheduled, owed by then, and moves no money until ``transfer_pay``) and ``committed`` (it
    draws on the committed money of its budget line, not its available credit). A payment that its adopted budget line
    cannot meet, or that takes a contract past its value, is refused. In a deactivated token nothing is scheduled, and a
    transfer paid at once moves its balance out. Returns ``transfer``, ``status``. Example:
    ``{"fund": "ROADS", "to": "buildco", "amount": 50000}``."""
    fund, amount = find(Fund, args["fund"]), positive(args)
    symbol = args.get("symbol") or currency()
    need = amount + find(Token, symbol).fee
    if balance(fund, symbol) < need:
        raise Conflict(f"fund {fund.id} holds {balance(fund, symbol)} {symbol}, less than {need} with the ledger fee")
    p = period()
    refs = {"contract": find(Contract, args["contract"])} if args.get("contract") else {}
    t = reserve(p, fund, args["to"], symbol, amount, args.get("category", "transfer"), args.get("description", ""),
                committed=bool(args.get("committed")), due_at=due_date(args), **refs)
    if t.status == "scheduled":
        return {"transfer": t.id, "status": t.status}
    return (yield from send(t))


@op("transfer.create", returns="transfer")
def transfer_pay(c, args):
    """Pay the scheduled ``transfer`` now, early or late. It is not governed: transfer_create decided the payment.
    Returns ``transfer``, ``status``."""
    t = find(Transfer, args["transfer"])
    if t.status != "scheduled":
        raise Conflict(f"{t.id} is {t.status}; only a scheduled transfer is paid")
    t.status = "sending"
    return (yield from send(t))


SEARCHED_AT_ONCE = 2000  # the blocks of the ledger's log one transfer_revert reads, looking for an unconfirmed transfer
IN_FLIGHT = 600  # as api.sweeps.IN_FLIGHT: how long after a payout's ledger call went out an answer may still come


def revert_statement(args):
    """What a person saw on the ledger, which an unconfirmed transfer's revert may state: ``block`` (it arrived, in that
    block) or ``not_there`` (it did not). Refused, before any vote is filed, unless it is one of them."""
    block, not_there = args.get("block"), args.get("not_there")
    if block is not None and not (type(block) is int and block >= 0):
        raise Fail("block is the index of the ledger's block that holds the transfer")
    if not_there not in (None, True) or (block is not None and not_there):
        raise Fail("state either block, where the transfer arrived, or not_there: true")


@op("transfer.delete", governed=lambda a: owner_of(transfer_fund(find(Transfer, a["transfer"]))),
    check=revert_statement)
def transfer_revert(c, args):
    """Revert a ``transfer`` the ledger did not apply, refunding its fund; optional ``reason``. Or cancel a scheduled
    one, unpaid, which gives back what it charged to its budget line. An ``unconfirmed`` one (no answer, or an unclear
    one: the money may have left) is looked for in the ledger's ICRC-3 log first, as the realm's transfer of its amount
    with its id as memo: found there, it is completed and nothing is given back; reverted only once the log shows, back
    to before it was sent, that it is not there, and no answer to its call can come any more (IN_FLIGHT). Where the log
    cannot show it (a ledger without ICRC-3, an archived or unreadable part, no answer), a person who checked the ledger
    states what they saw: ``block``, the block it arrived in (checked against the log where the log shows that block),
    or ``not_there``; without either it stays unconfirmed. A ``pending`` one, which a release before left when its call
    was rejected, is reverted as it was then. A transfer ``sending`` whose ledger call may still be in flight cannot be
    reverted (Conflict). One left ``sending`` by a message that ended before its result was kept is taken out of it once
    IN_FLIGHT has passed since its call went out, or since it was booked if it never went out (``out_of_sending``): sent,
    it is unconfirmed and settled as above; never sent, it is reversed. A payroll's waits for its whole batch to have
    stopped (``recover_stopped``). A generator."""
    t = find(Transfer, args["transfer"])
    if t.status == "sending":
        stale_sending(t)
        t = find(Transfer, t.id)
        if t.status == "failed":
            return {"transfer": t.id, "status": t.status}
    if t.status == "unconfirmed":
        return (yield from settle_unconfirmed(t, args))
    if t.status not in ("pending", "scheduled"):
        raise Conflict(f"{t.id} is {t.status}; only a pending, an unconfirmed or a scheduled transfer can be reverted")
    reverse(t, args.get("reason", "reverted"), "cancelled" if t.status == "scheduled" else "failed")
    return {"transfer": t.id, "status": t.status}


def stale_sending(t):
    """Take ``t``, ``sending``, out of it once nothing running can still send it or take its answer, or refuse: a
    payroll's transfer once its batch has stopped (``recover_stopped``), any other once IN_FLIGHT has passed since its
    call went out, or since it was booked if it never went out."""
    if t.payroll:
        recover_stopped(t.payroll)
        if find(Transfer, t.id).status == "sending":
            raise Conflict(f"{t.id} is sending, and its payroll {t.payroll} may still be running: nothing is settled "
                           f"before IN_FLIGHT has passed with nothing of it moving")
        return
    since = t.sent_at or t.at
    if chain.now() < since + IN_FLIGHT:
        raise Conflict(f"{t.id} is sending: its ledger call may still be answered until {since + IN_FLIGHT}, and "
                       "nothing is settled before then")
    out_of_sending(t, "the message that sent it ended")


def settle_unconfirmed(t, args):
    """Settle ``t``, unconfirmed, as the ledger's log shows (core.ledger_log.search_back), or, where the log cannot
    tell, as a person who checked the ledger states (``revert_statement``): completed in the block it arrived in;
    reverted when it is not there, once no answer to its call can come any more; left as it is otherwise. The transfer
    is looked for by what it was sent as, the realm's transfer of its amount with its id as memo, not by the payee's
    account of now, which the payee may have changed since. A generator."""
    token, since = find(Token, t.symbol), t.sent_at or t.at
    memo, amount, tid = t.id.encode(), t.amount, t.id

    def ours(block):
        return ledger_log.is_transfer(block, chain.self_id(), None, amount, memo)
    found = yield from ledger_log.search_back(token.ledger, since, ours, SEARCHED_AT_ONCE)
    stated = None
    if found is None and args.get("block") is not None:
        stated = yield from stated_block(token, args["block"], ours, tid)
    t = find(Transfer, tid)  # read again: another look may have settled it while the ledger answered
    if t.status != "unconfirmed":
        return {"transfer": t.id, "status": t.status}
    block = found if type(found) is int else stated
    if block is not None:
        t.status, t.ledger_tx = "completed", str(block)
        return {"transfer": t.id, "status": t.status, "ledger_tx": t.ledger_tx}
    if found is False or args.get("not_there"):
        if chain.now() < since + IN_FLIGHT:
            raise Conflict(f"an answer to {t.id}'s ledger call may still come until {since + IN_FLIGHT}: nothing is "
                           "given back before then")
        seen = "the ledger's log" if found is False else "a person who checked the ledger"
        reverse(t, f"{args.get('reason', 'reverted')}: {seen} shows it is not there", "failed")
        return {"transfer": t.id, "status": t.status}
    raise Conflict(f"{t.id} is unconfirmed, and the ledger's log cannot show whether it arrived: nothing is given "
                   "back. A person who checked the ledger states what they saw, with transfer_revert's block (the "
                   "block it arrived in) or not_there")


def stated_block(token, index, ours, tid):
    """The block a person states ``tid`` arrived in, checked against the ledger's log where it shows that block: one
    that is another transfer is refused; one it does not show (archived, or a ledger without ICRC-3) is taken on their
    word. A generator."""
    try:
        block = yield from ledger_log.ledger_block(token.ledger, index)
    except ledger_log.NoBlocks:
        return index
    if block is not None and not ours(block):
        raise Conflict(f"block {index} on the ledger is not {tid}'s transfer")
    return index


@op("treasury.view", read=True, returns="transfers")
def transfer_list(c, args):
    """One page of the realm's transfers (``from``, ``count``), optionally only those of ``fund`` or with ``status``:
    the ``scheduled`` ones are what the realm owes, and when (``due_at``); ``next`` continues it. A page can hold fewer
    matches than ``count``: follow ``next``."""
    def wanted(t):
        return args.get("fund") in (None, t.sender.removeprefix("Fund:")) and args.get("status") in (None, t.status)
    rows, nxt = page(Transfer, args, wanted)
    return {"transfers": [view(t, *TRANSFER) for t in rows], "next": nxt}


# --- invoices -------------------------------------------------------------------------------------

def payer_ref(payer):
    return payer if ":" in payer else f"User:{payer}"


def invoice_item(item):
    """One line of an invoice as it is stored: a ``concept`` and an ``amount`` (negative for a discount), and optionally
    a ``quantity``, a ``unit`` and the ``legislation`` that charges it."""
    if not isinstance(item, dict) or set(item) - set(ITEM_FIELDS):
        raise Fail(f"an invoice item has {', '.join(ITEM_FIELDS)}")
    if not isinstance(item.get("concept"), str) or not item["concept"]:
        raise Fail("an invoice item names its concept")
    if ranges.units(item.get("amount")) is not None:  # money, as a number or GGG's string of digits
        item["amount"] = ranges.units(item["amount"])
    if type(item.get("amount")) is not int or abs(item["amount"]) > MONEY_MAX:
        raise Fail(f"item '{item['concept']}': amount is a whole number of the token's smallest unit, at most "
                   f"{MONEY_MAX} either way")
    quantity = item.get("quantity")
    if quantity is not None and (type(quantity) is not int or quantity < 0):
        raise Fail(f"item '{item['concept']}': quantity is a whole number, not negative")
    for key in ("unit", "legislation"):
        if item.get(key) is not None and type(item[key]) is not str:
            raise Fail(f"item '{item['concept']}': {key} is text")
    return {k: v for k, v in item.items() if v is not None}


def invoice_items(items):
    """The lines of an invoice, each checked: there is at least one (I-FIN-7)."""
    if not isinstance(items, list) or not items:
        raise Fail("an invoice has at least one item")
    return [invoice_item(item) for item in items]


def total(items):
    return sum(item["amount"] for item in items)


def checked_total(items):
    """The sum of the ``items`` of an invoice, which is never negative (I-FIN-7) and is an amount of money."""
    amount = total(items)
    if not 0 <= amount <= MONEY_MAX:
        raise Fail(f"the items of an invoice sum to {amount}, which is not an amount of money")
    return amount


def new_invoice(payer, items, symbol, due_at, reason="", facts=None, decided=False):
    """A pending invoice for the sum of its ``items``, in an active token, or in any when it bills what was ``decided``
    before: a fine or restitution, or the surcharge of an open invoice."""
    find(Token, symbol) if decided else active(symbol)
    amount = checked_total(items)
    return Invoice(id=next_id(Invoice, "INV"), payer=payer_ref(payer), amount=amount, items=items, facts=facts or {},
                   symbol=symbol, due_at=int(due_at), reason=reason, status="pending")


def pay_to(inv):
    return {"owner": chain.self_id(), "subaccount": subaccount(inv.id).hex()}


def show(inv):
    return {**view(inv, "id", "payer", "amount", "items", "facts", "symbol", "due_at", "status", "reason", "paid_at",
                   "payment"), "pay_to": pay_to(inv)}


def owns(inv, user):
    kind, _, key = inv.payer.partition(":")
    if kind in ("User", "MemberRealm"):
        return key == user
    return kind == "Organization" and auth.acting_admin(Organization["id", key], user)


def treasury_config():
    return Treasury["1"].config if Treasury["1"] else {}


def source_fund():
    """The fund invoice payments are booked into, the treasury's ``source_fund``; refused, in words that say how to fix
    it, while it does not exist."""
    code = treasury_config().get("source_fund", "ROOT")
    if Fund["id", code] is None:
        raise Unavailable(NO_SOURCE_FUND.format(code) + ". The payment waits on the ledger until then")
    return Fund["id", code]


def problems():
    """What keeps the treasury from paying out what its books hold, in words, for realm_monitor: a source fund that does
    not exist, which a member meets only once they have paid, and payments booked but not yet moved into the realm's
    account. Both are read in constant time."""
    code = treasury_config().get("source_fund", "ROOT")
    found = [] if Fund["id", code] else [NO_SOURCE_FUND.format(code)]
    t = Treasury["1"]
    if t is None:
        return found
    if t.uncollected < 0:
        found.append(COUNT_BROKEN.format(count=t.uncollected))
    elif t.uncollected:
        found.append(UNCOLLECTED.format(count=t.uncollected))
    if t.fee_differences and t.fee_differences_epoch == this_epoch():
        found.append(FEE_DIFFERENCES.format(count=t.fee_differences))
    return found


def this_epoch():
    """The start of the treasury epoch now (sweeps.epoch_start): a fee difference is reported until its epoch ends."""
    from api import sweeps  # it imports this module

    return sweeps.epoch_start(chain.now())


def wait_to_be_moved(inv):
    """Mark the payment of ``inv`` as waiting to be moved, and count it: ``counted`` says the count holds it, so only a
    payment it holds is taken off it again. A payment left waiting by a build that kept no count has no ``counted``, and
    leaves the count as it is. The count is not clamped: below zero, realm_monitor says it is broken."""
    inv.payment = {**inv.payment, "collected": False, "counted": True}
    t = Treasury["1"]
    if t is not None:
        t.uncollected += 1


def moved_off_the_count(inv):
    """Take the payment of ``inv`` off the count, if the count holds it and it still waits: another call may have
    marked it collected while this one's ledger call was out."""
    t = Treasury["1"]
    if t is not None and inv.payment.get("collected") is False and inv.payment.get("counted"):
        t.uncollected -= 1


def receive(inv, received, ledger):
    """Book a paid invoice as revenue of the source fund, which gains it less the ledger's fee for moving it into the
    realm's main account (``collect``), and split what it gains by the adopted allocation rule. An invoice of no more
    than the fee cannot be moved at all, so its whole amount is the fee: no fund is credited money it cannot pay out.
    The payment records the ``ledger`` it was found on, which the move is sent to."""
    p = period()
    config, source = treasury_config(), source_fund()
    category = inv.reason.partition(":")[0].lower() or "invoice"
    fee = min(find(Token, inv.symbol).fee, inv.amount)
    net = inv.amount - fee
    lines = [("asset", "cash", net, 0, source), ("revenue", category, 0, inv.amount, source)]
    if fee:
        lines.append(("expense", FEE, fee, 0, source))
    rule = adopted_rule(source) if config.get("auto_allocate") else None
    for allocation in (rule.rules if rule else []):
        code, share = allocation["fund"], net * allocation["share"] // ONE
        if share and code != source.id:
            lines += [("asset", "cash", 0, share, source), ("asset", "cash", share, 0, find(Fund, code))]
    kind, _, key = inv.payer.partition(":")
    who = {"user": key} if kind == "User" else {"organization": Organization["id", key]} if kind == "Organization" else {}
    post(p, lines, inv.symbol, f"payment of {inv.id}", invoice=inv, **who)
    inv.status, inv.paid_at = "paid", chain.now()
    inv.payment = {"received": received, "subaccount": pay_to(inv), "ledger": ledger, "fee": find(Token, inv.symbol).fee}
    wait_to_be_moved(inv)
    if inv.reason.startswith("TaxDeclaration:"):
        find(TaxDeclaration, inv.reason.partition(":")[2]).status = "settled"


def held_by(inv, ledger):
    """What the invoice's own account holds on ``ledger``. A generator."""
    return (yield from balance_of(ledger, subaccount(inv.id)))


def collect(inv, held):
    """Move a paid invoice's money from its own account, where the payer sent it, into the realm's main account, which
    every payout draws on (realms-gos#739): what the account ``held``, less the ledger's fee, which ``receive`` booked,
    on the ledger the payment was found on and with the fee it was booked with (``payment["fee"]``). When that fee is
    no longer the token's, or the ledger refuses it, nothing moves, and ``payment["stuck"]`` names both fees.
    Once nothing is left to move the payment is ``collected``, with the ledger's ``block`` and the amount ``moved`` out
    of the invoice's account when this call moved it. A
    ledger that refuses or does not answer leaves it uncollected, and the next check of the invoice reads the account
    again: the money is moved once, whatever happened to an earlier answer. A generator."""
    # A hard key on purpose: receive and invoice_collect record the fee they book on every payment that reaches here,
    # and falling back to the token's current fee would bring back the mismatch between the move and the books.
    fee, done = inv.payment["fee"], {}
    if held > fee:
        if find(Token, inv.symbol).fee != fee:
            inv.payment = {**inv.payment, "stuck": FEE_CHANGED.format(booked=fee, now=find(Token, inv.symbol).fee)}
            return
        arg = icrc1_arg(account(chain.self_id()), held - fee, inv.id.encode(), fee, from_sub=subaccount(inv.id))
        try:
            reply = yield from chain.call(inv.payment["ledger"], "icrc1_transfer", arg)
        except Exception:  # noqa: BLE001  no answer: the next check reads where the money is
            return
        inv = find(Invoice, inv.id)  # the row read before the ledger call belongs to that message
        status, block = outcome(reply)
        if status != "completed":
            if asked_fee(reply) is not None:
                inv.payment = {**inv.payment, "stuck": FEE_CHANGED.format(booked=fee, now=asked_fee(reply))}
            return
        done = {"block": block, "moved": held - fee}
    moved_off_the_count(inv)
    unstuck = {k: v for k, v in inv.payment.items() if k != "stuck"}
    inv.payment = {**unstuck, **done, "collected": True}


def to_collect(inv):
    """Whether ``inv`` is paid and its payment still waits to be moved into the realm's main account, on the ledger it
    was paid on. A payment booked by a release before collecting has no ``collected``. One whose token has moved to
    another ledger since stays uncollected: the money is on the old ledger, and the new one's empty account must not
    pass for it having been moved."""
    return (inv.status == "paid" and inv.payment.get("collected") is False
            and inv.payment.get("ledger") == find(Token, inv.symbol).ledger)


def refresh(inv):
    """Check the ledger for the payment of ``inv``: book it once its account holds the amount, then collect it, again on
    a later check when that did not go through (``to_collect``). Each ledger call ends a message, so the invoice is read
    again after it, and what the ledger answered counts only while the token is still on that ledger: a token moved to
    another meanwhile leaves the invoice as it was. A generator; returns the invoice's status."""
    if to_collect(inv):
        held = yield from held_by(inv, inv.payment["ledger"])
        inv = find(Invoice, inv.id)
        if to_collect(inv):  # nobody collected it, and its token did not move, while the ledger answered
            yield from collect(inv, held)
        inv = find(Invoice, inv.id)
    if inv.status not in ("pending", "overdue"):
        return inv.status
    ledger = find(Token, inv.symbol).ledger
    received = yield from held_by(inv, ledger)
    inv = find(Invoice, inv.id)
    if inv.status not in ("pending", "overdue"):  # another check booked it while the ledger answered: book it once
        return inv.status
    if find(Token, inv.symbol).ledger != ledger:  # the token moved to another ledger while this one answered
        return inv.status
    if received >= inv.amount:
        receive(inv, received, ledger)
        yield from collect(inv, received)
        from api import codex  # it imports api.extensions, which imports this module

        yield from codex.hook("on_invoice_paid", {"invoice": inv.id, "payer": inv.payer, "reason": inv.reason})
        return "paid"
    elif inv.due_at and chain.now() > inv.due_at:
        inv.status = "overdue"
    return inv.status


@op("treasury.manage")
def invoice_create(c, args):
    """Bill ``payer`` (user id or ``Entity:id``) ``amount`` of ``symbol`` (default the realm currency) in ``items``,
    which sum to ``amount``: each has a ``concept`` and an ``amount`` (negative for a discount), optionally a
    ``quantity``, ``unit`` and ``legislation``. Optionally due at ``due_at``, for ``reason``, with ``facts`` for
    legislation. Returns ``invoice`` and ``pay_to``, the ledger account to pay it into."""
    items, amount = invoice_items(args["items"]), positive(args)
    if total(items) != amount:
        raise Fail(f"the items sum to {total(items)}, not to the amount {amount}")
    inv = new_invoice(args["payer"], items, args.get("symbol") or currency(), args.get("due_at", 0),
                      args.get("reason", ""), args.get("facts"))
    return {"invoice": inv.id, "pay_to": pay_to(inv)}


@op("treasury.manage", returns="invoice")
def invoice_item_add(c, args):
    """Add the line ``item`` (as in ``invoice_create``) to the pending ``invoice``; its amount rises by the line's, or
    falls for a discount, and stays within zero and the largest amount of money. In a deactivated token it only falls.
    Returns ``invoice``."""
    inv = find(Invoice, args["invoice"])
    if inv.status != "pending":
        raise Conflict(f"{inv.id} is {inv.status}; a line joins only a pending invoice")
    item = invoice_item(args["item"])
    if item["amount"] > 0:
        refuse_inactive(inv.symbol)
    amount = inv.amount + item["amount"]
    if not 0 <= amount <= MONEY_MAX:
        raise Fail(f"{inv.id} would be {amount}, which is not an amount of money")
    inv.items, inv.amount = [*inv.items, item], amount
    return {"invoice": inv.id}


@op("self.invoice_refresh", returns="invoice")
def invoice_check(c, args):
    """Check the ledger for a payment of ``invoice`` (yours or your organization's). Once it is paid the realm moves the
    payment into its main account, from which it pays out. Returns its ``status``."""
    inv = find(Invoice, args["invoice"])
    if not owns(inv, c.user):
        raise Forbidden(f"{inv.id} is not yours")
    period()
    return {"invoice": inv.id, "status": (yield from refresh(inv))}


def open_invoices(args):
    """One batch of pending or overdue invoices, in id order from ``from``, and the cursor continuing it."""
    start, count = window(args, REFRESH)
    rows, more = [], False
    for status in ("pending", "overdue"):
        found, nxt = Invoice.find_by("status", status, from_id=start, count=count)
        rows, more = rows + found, more or nxt is not None
    rows.sort(key=lambda i: int(i._id))
    more = more or len(rows) > count
    rows = rows[:count]
    return rows, (int(rows[-1]._id) + 1 if more else None)


@op("invoice.refresh")
def invoice_refresh(c, args):
    """Check the ledger for payments of ``invoice``, or, when omitted, of one batch of pending or overdue invoices
    (``from``, ``count``, at most 20: one ledger call each, and one more to collect each payment found); ``next``
    continues it.
    Returns ``checked``, ``paid`` and each invoice's status in ``invoices``."""
    period()
    rows, nxt = ([find(Invoice, args["invoice"])], None) if args.get("invoice") else open_invoices(args)
    statuses = {}
    for inv in rows:
        # a row read before an earlier invoice's ledger call belongs to that message: read it again
        try:
            statuses[inv.id] = yield from refresh(find(Invoice, inv.id))
        except Fail:
            raise
        except Exception as e:  # noqa: BLE001  a ledger that does not answer: a trap would leave a task running for ever
            raise Unavailable(f"the ledger did not answer for {inv.id}: {str(e)[:200]}")
    return {"checked": len(rows), "paid": sum(s == "paid" for s in statuses.values()), "invoices": statuses,
            "next": nxt}


KINDS_MOST = 32  # kinds of invoice a call names: each row of a page is matched against all of them


def kinds_of(args):
    """The ``kinds`` a call names, a set of texts (the reason of an invoice before its first colon), or None for all."""
    kinds = args.get("kinds")
    if kinds is None:
        return None
    if not isinstance(kinds, list) or len(kinds) > KINDS_MOST or not all(isinstance(k, str) for k in kinds):
        raise Fail(f"kinds is a list of at most {KINDS_MOST} texts, the reasons of invoices before their first colon")
    return set(kinds)


@op("treasury.view", read=True, returns="invoices")
def invoice_due_list(c, args):
    """Unpaid invoices due before ``due_before`` (seconds) whose ``status`` is ``pending`` or ``overdue``, one page of rows
    (``from``, ``count``) at a time: a page holds those of its rows that match, so it may be empty with a ``next``.
    Optional filters: ``payer``, ``kinds`` (the reason before its first colon), ``surcharged`` (whether invoice_surcharge
    has billed one on it) and ``payer_status`` (of the member who owes it). Returns ``invoices`` and ``next``."""
    status, before, kinds = args["status"], args["due_before"], kinds_of(args)
    if status not in ("pending", "overdue"):
        raise Fail("status is pending or overdue")
    if type(before) is not int:
        raise Fail("due_before is a time, in seconds")
    if args.get("payer"):
        rows, nxt = page_by(Invoice, "payer", payer_ref(args["payer"]), args)
        rows = [i for i in rows if i.status == status]
    else:
        rows, nxt = page_by(Invoice, "status", status, args)

    def matches(i):
        if not i.due_at or i.due_at >= before or (kinds is not None and i.reason.partition(":")[0] not in kinds):
            return False
        if args.get("surcharged") is not None and bool(i.facts.get("surcharge")) != args["surcharged"]:
            return False
        member = Member["id", i.payer.removeprefix("User:")] if args.get("payer_status") else None
        return not args.get("payer_status") or (member is not None and member.status == args["payer_status"])

    return {"invoices": [view(i, "id", "payer", "amount", "symbol", "due_at", "status", "reason") for i in rows
                         if matches(i)], "next": nxt}


@op("treasury.manage")
def invoice_surcharge(c, args):
    """Bill the payer of the overdue ``invoice`` a surcharge of ``amount``, due at ``due_at``, once: an invoice of its own,
    because an overdue one takes no more lines (GGG), so that the debt is paid off with what was first asked. It is in
    that one's token, deactivated or not. Its reason is ``surcharge:<invoice>``. Returns it as ``surcharge``."""
    if type(args["amount"]) is not int:
        raise Fail("amount is a whole number of the token's smallest units")
    inv, amount = find(Invoice, args["invoice"]), positive(args)
    if inv.status != "overdue":
        raise Conflict(f"{inv.id} is {inv.status}: only an overdue invoice takes a surcharge")
    if inv.facts.get("surcharge"):
        raise Conflict(f"{inv.id} has its surcharge already: {inv.facts['surcharge']}")
    extra = new_invoice(inv.payer, [{"concept": "surcharge", "amount": amount}], inv.symbol, args["due_at"],
                        f"surcharge:{inv.id}", decided=True)
    inv.facts = {**inv.facts, "surcharge": extra.id}
    return {"surcharge": extra.id}


def booked_into(inv):
    """The fund the payment of ``inv`` was booked into: the fund of its revenue. Refused when no entry names one: a bare
    StopIteration inside an operation's generator would become a RuntimeError, and a trap."""
    fund = next((e.fund for e in inv.ledger_entries if e.kind == "revenue" and e.fund is not None), None)
    if fund is None:
        raise Conflict(f"{inv.id} has no revenue entry naming the fund its payment was booked into: nothing is moved")
    return fund


def collectable(args):
    """What an invoice_collect call meets whatever the vote decides: its ``invoice`` is paid, booked by a release before
    the realm moved payments itself (its payment has no ``collected``), and the fund it was booked into can bear the
    ledger's fee for moving it. Returns the invoice."""
    inv = find(Invoice, args["invoice"])
    if inv.status != "paid":
        raise Conflict(f"{inv.id} is {inv.status}: only the payment of a paid invoice is moved")
    if "collected" in inv.payment:
        raise Conflict(f"{inv.id} was paid since the realm moves payments itself: an officer moves it with "
                       f"invoice_refresh naming the invoice, its payer with invoice_check")
    fund, fee = booked_into(inv), find(Token, inv.symbol).fee
    if balance(fund, inv.symbol) < fee:
        raise Conflict(f"fund {fund.id} holds {balance(fund, inv.symbol)} {inv.symbol}, less than the ledger's fee of "
                       f"{fee} for moving the payment of {inv.id}")
    return inv


@op("treasury.manage", governed=lambda a: owner_of(booked_into(collectable(a))), check=collectable, returns="invoice")
def invoice_collect(c, args):
    """Move the payment of the paid ``invoice`` from the invoice's own account into the realm's main account, from which
    it pays out, for an invoice paid before the realm did so itself (realms-gos#739). Governed by the owner of the fund
    the payment was booked into, which bears the ledger's fee (``ledger_fee``). The invoice's account must still hold
    what the invoice was paid with, since nothing else moves money out of it: else nothing changes, and the money is not
    on this token's ledger. A move the ledger does not make is made at the next check of the invoice. The payment keeps
    who collected it (``collected_by``) and the ``proposal`` that decided it, which outlive the audit log. A delegate
    never calls this directly: its governed call is a proposal, replayed as the proposer. So the delegate is recorded
    permanently through that proposal: ``Proposal.filed_under`` (the grant) leads to ``Delegation.delegate``, and
    ``Proposal.on_behalf_of`` names the member. Returns ``invoice``, whether it is ``collected``, the amount ``moved``
    (0 until the ledger makes the move) and the ``fee`` booked."""
    inv = collectable(args)
    ledger = find(Token, inv.symbol).ledger
    held = yield from held_by(inv, ledger)
    inv = collectable(args)  # a new message: another call may have begun moving it while the ledger answered
    if find(Token, inv.symbol).ledger != ledger:
        raise Conflict(f"the token {inv.symbol} moved to another ledger while its ledger answered: nothing is changed")
    fee = find(Token, inv.symbol).fee
    if held < inv.amount:
        raise Conflict(f"{inv.id}'s account holds {held} {inv.symbol}, less than the {inv.amount} it was paid with: the "
                       f"payment is not on this token's ledger, or has left by other means. Nothing is changed")
    if held <= fee:
        raise Conflict(f"{inv.id}'s account holds {held} {inv.symbol}, no more than the ledger's fee: nothing can be moved")
    fund = booked_into(inv)
    post(period(), [("expense", FEE, fee, 0, fund), ("asset", "cash", 0, fee, fund)], inv.symbol,
         f"moving the payment of {inv.id} into the realm's account", invoice=inv)
    who = {"collected_by": c.user, **({"proposal": c.proposal} if c.proposal else {})}
    inv.payment = {**inv.payment, "ledger": ledger, "fee": fee, **who}  # the fee it just booked
    wait_to_be_moved(inv)
    yield from collect(inv, held)
    payment = find(Invoice, inv.id).payment  # as collect left it
    return {"invoice": inv.id, "collected": payment["collected"], "moved": payment.get("moved", 0), "fee": fee}


def rebookable(args):
    """What an invoice_fee_rebook call meets whatever the vote decides: its ``invoice`` waits to be moved on the ledger it
    was paid on; the token's fee is no longer the one its payment was booked with; the new ``fee`` and the ``difference``
    it names are that change exactly, so a vote authorises the change it reads and no later one of the same size; the new
    fee is less than the invoice's amount, so moving the payment leaves the fund something; and the fund the payment was
    booked into holds what the difference costs it. Returns the invoice."""
    inv = find(Invoice, args["invoice"])
    for key in ("fee", "difference"):
        if type(args.get(key)) is not int:
            raise Fail(f"{key} is a whole number of the token's smallest unit: the token's fee now, and that fee less the "
                       f"one the payment was booked with")
    if not to_collect(inv):
        raise Conflict(f"{inv.id} does not wait to be moved on its token's ledger: there is no fee difference to book")
    booked, now = inv.payment["fee"], find(Token, inv.symbol).fee
    if now == booked:
        raise Conflict(f"{inv.id} was booked with the token's fee of {booked}: there is no difference to book. If the "
                       f"ledger asks another fee, register it first (token_register)")
    if (args["fee"], args["difference"]) != (now, now - booked):
        raise Conflict(f"{inv.id} was booked with a fee of {booked}, and the fee is now {now}: the difference is "
                       f"{now - booked}, not a fee of {args['fee']} and a difference of {args['difference']}")
    if now >= inv.amount:
        raise Conflict(f"the fee of {now} is no less than {inv.id}'s amount of {inv.amount}: moving its payment would "
                       f"leave its fund nothing, so no difference is booked and the payment waits")
    fund = booked_into(inv)
    if balance(fund, inv.symbol) < now - booked:
        raise Conflict(f"fund {fund.id} holds {balance(fund, inv.symbol)} {inv.symbol}, less than the fee difference of "
                       f"{now - booked} for moving the payment of {inv.id}")
    return inv


@op("treasury.manage", governed=lambda a: owner_of(booked_into(rebookable(a))), check=rebookable, returns="invoice")
def invoice_fee_rebook(c, args):
    """Book the ``difference`` between the ledger fee the waiting payment of ``invoice`` was booked with and the token's
    ``fee`` now on the fund it was booked into, and move the payment at the new fee (realms-gos#781). A payment whose fee
    changed waits until then (its payment says so: ``stuck``). The fund pays a higher fee and gets back what a lower one
    saves, so it is governed by the fund's owner, and the call names the change it authorises: one whose ``fee`` and
    ``difference`` are not the token's fee now and its change is refused, and so is a fee no less than the invoice's
    amount, which would leave the fund nothing. The payment keeps each difference booked, with who decided it and when;
    realm_monitor counts the ones booked this treasury epoch. Returns ``invoice``, the ``difference``, whether it is
    ``collected`` and the amount ``moved``."""
    inv = rebookable(args)
    booked, now = inv.payment["fee"], find(Token, inv.symbol).fee
    difference, fund = now - booked, booked_into(inv)
    paid, back = (difference, 0) if difference > 0 else (0, -difference)
    post(period(), [("expense", FEE, paid, back, fund), ("asset", "cash", back, paid, fund)], inv.symbol,
         f"fee difference for moving the payment of {inv.id}: booked with a fee of {booked}, the fee is now {now}",
         invoice=inv)
    decided = {"booked": booked, "now": now, "difference": difference, "by": c.user, "at": chain.now(),
               **({"proposal": c.proposal} if c.proposal else {})}
    unstuck = {k: v for k, v in inv.payment.items() if k != "stuck"}
    inv.payment = {**unstuck, "fee": now, "fee_differences": [*inv.payment.get("fee_differences", []), decided]}
    treasury = Treasury["1"]
    if treasury is not None:
        if treasury.fee_differences_epoch != this_epoch():  # the first of a new epoch
            treasury.fee_differences_epoch, treasury.fee_differences = this_epoch(), 0
        treasury.fee_differences += 1
    yield from refresh(find(Invoice, inv.id))  # a payment that waits to be moved, at the fee it is now booked with
    payment = find(Invoice, inv.id).payment
    return {"invoice": inv.id, "difference": difference, "collected": payment["collected"],
            "moved": payment.get("moved", 0)}


@op("self.data_view", read=True)
def my_invoices(c, args):
    """One page of your ``invoices`` (``from``, ``count``), each with its status, ``pay_to``, the ledger account to
    pay it into, and the ``decimals`` and ``ledger`` of its token, which its ``amount`` is counted in base units of
    (None and "" for a symbol the realm holds no token for), and the ``page`` that mints and sends its token, for test
    money its host offers (``shared_tokens_json``); ``next`` continues it. A page ends before the invoice
    that would take it past about a million characters (core.db.sized), and then holds fewer than ``count``. For the
    capital of a member realm, the invoices of that realm."""
    kind = "MemberRealm" if MemberRealm["id", c.user] else "User"
    rows, nxt = page_by(Invoice, "payer", f"{kind}:{c.user}", args)
    shown, nxt = sized(rows, owed, nxt)
    return {"invoices": shown, "next": nxt}


def owed(inv):
    """The invoice ``inv`` as its payer reads it: with the decimals and the ledger of its token, so that what to send
    reads in tokens on the ledger the realm checks, not in base units."""
    token = Token["id", inv.symbol] if inv.symbol else None
    ledger = token.ledger if token else ""
    page = next((t["page"] for t in shared_tokens().values()
                 if t.get("page") and t.get("monetary") is False and t.get("ledger") == ledger), "")
    return {**show(inv), "decimals": token.decimals if token else None, "ledger": ledger, "page": page}


def shared_tokens():
    """The tokens the realm's host adds to the catalog or changes in it, by symbol."""
    shared = Realm["1"].shared_tokens_json
    return {symbol: t for symbol, t in shared.items() if isinstance(t, dict)} if isinstance(shared, dict) else {}


# --- treasury -------------------------------------------------------------------------------------

@op("treasury.view", read=True)
def treasury_view(c, args):
    """One page of funds (``from``, ``count``) with each one's balance per token (``funds``) and its name, kind,
    department and adopted allocation rule (``fund_details``); ``next`` continues it. Also the treasury ``config``, its
    ``debt_outstanding`` (the active loans' outstanding), and the registered tokens and NFTs."""
    rows, nxt = page(Fund, args)
    t = Treasury["1"]
    details = {f.id: {**view(f, "name", "kind", "allocation_rule"), "department": f.department.id if f.department else ""}
               for f in rows}
    return {"funds": {f.id: f.balances for f in rows}, "fund_details": details, "next": nxt,
            "config": t.config if t else {}, "debt_outstanding": t.debt_outstanding if t else 0,
            "tokens": [{**view(k), "rounding": rounding_of(k)} for k in Token.load_some(1, REGISTRY)],
            "nft_tokens": [view(k) for k in NFTToken.load_some(1, REGISTRY)]}


@op("treasury.view", read=True, returns="entries")
def ledger_view(c, args):
    """One page of ledger entries (``from``, ``count``), optionally filtered by ``transaction``, ``symbol``, ``kind``,
    ``fund`` and ``period``; ``next`` continues it. An entry that books a sweep names it (``sweep``). A page can hold
    fewer matches than ``count``: follow ``next``."""
    keys = {k: args[k] for k in ("transaction", "symbol", "kind") if k in args}

    def keep(e):
        return (all(getattr(e, k) == v for k, v in keys.items())
                and (not args.get("fund") or (e.fund and e.fund.id == args["fund"]))
                and (not args.get("period") or (e.period and e.period.id == args["period"])))
    rows, nxt = page(LedgerEntry, args, keep)
    return {"entries": [{**view(e, "id", "transaction", "kind", "category", "debit", "credit", "symbol", "at",
                                "description", "user"),
                         "fund": e.fund.id if e.fund else "", "period": e.period.id if e.period else "",
                         "sweep": e.sweep.id if e.sweep else "", "transfer": e.transfer.id if e.transfer else "",
                         "invoice": e.invoice.id if e.invoice else ""}
                        for e in rows], "next": nxt}


@op("treasury.view", read=True, returns="reports")
def report_view(c, args):
    """The financial ``report`` in full (also as a page of one) or, when ``report`` is omitted, one page of
    ``reports`` (``from``, ``count``), each in full as well, since whoever reads the page reads each of them; ``next``
    continues it. A page ends before the report that would take it past about a million characters (core.db.sized),
    and then holds fewer than ``count``."""
    if args.get("report"):
        report = view(find(FinancialReport, args["report"]))
        return {"report": report, "reports": [report], "next": None}
    rows, nxt = page(FinancialReport, args)
    shown, nxt = sized(rows, view, nxt)
    return {"reports": shown, "next": nxt}


def configuring(args):
    """What a treasury_configure call meets whatever the vote decides: the settings it knows, and sweep rules only on a
    capital, for its own funds and tokens (the sweep module)."""
    unknown = set(args["config"]) - set(CONFIG)
    if unknown:
        raise Fail(f"unknown treasury settings: {', '.join(sorted(unknown))}")
    if "source_fund" in args["config"]:
        find(Fund, args["config"]["source_fund"])
    if "sweep" in args["config"]:
        from api import sweeps  # it imports this module

        sweeps.refuse_bad_rules(args["config"]["sweep"])


@op("treasury.manage", governed=realm_wide, check=configuring)
def treasury_configure(c, args):
    """Update the treasury settings in ``config``: ``epoch``, ``anchor_month``, ``source_fund`` (receives invoice
    payments), ``auto_allocate`` (split them by its adopted allocation rule) and, on a capital, ``sweep``: the rules by
    which its quarters move what is paid in them into its funds, each a quarter ``fund`` and ``symbol``, the capital fund
    ``into``, and what the quarter ``keep``s; the rules given replace the earlier ones and reach the quarters with
    quarter_sync. Returns the merged ``config``."""
    t = Treasury["1"] or Treasury(id="1")
    t.config = {**(t.config or {}), **args["config"]}
    if "sweep" in args["config"]:
        sync_log.note("sweep")  # the quarters take the rules at their next sync
    if "epoch" in args["config"]:
        from api import sweeps  # it imports this module

        sweeps.resume()  # a quarter that holds rules sweeps at the end of an epoch that has a length now
    return {"config": t.config}


def registered(cls, symbol):
    """The entry for ``symbol`` in the token or NFT registry, added if the registry has room."""
    if named(cls, symbol) is None and cls.count() >= REGISTRY:
        raise Conflict(f"{cls.__name__} registry is full ({REGISTRY})")
    return named(cls, symbol) or cls(id=symbol)


def in_use(symbol):
    """Refuse a move of ``symbol`` to another ledger while a fund holds it on the realm's books or an invoice in it is
    open (pending or overdue): both are on the ledger it names now, which the realm would no longer read."""
    held, cursor = [], 1
    while cursor is not None:
        rows, cursor = page(Fund, {"from": cursor})
        held += [f.id for f in rows if (f.balances or {}).get(symbol)]
    if held:
        raise Conflict(f"{symbol} is held by {', '.join(held)} on its ledger: move it before the ledger changes")
    for status in ("pending", "overdue"):
        if any(inv.symbol == symbol for inv in each(Invoice, "status", status)):
            raise Conflict(f"an invoice in {symbol} is {status} on its ledger: settle or cancel it before the ledger "
                           "changes")


def keeps(row, way_out, **values):
    """Once the realm has launched, ``row``, a token or an NFT collection, keeps what its records were made on: refuse any
    other of ``values``. In setup the founder can still correct them."""
    for name, value in values.items() if Realm["1"].status != "setup" else ():
        if getattr(row, name) not in (None, "", value):
            raise Conflict(f"{row.id} keeps its {name}, {getattr(row, name)}, now that the realm has launched: {way_out}")


def keeps_ledger(token, ledger, decimals):
    """Refuse another ``ledger`` or other ``decimals`` for ``token`` once the realm has launched (``keeps``)."""
    keeps(token, "register the other one under another symbol and deactivate this token (token_set_active)", ledger=ledger,
          decimals=decimals)


def registering(args):
    """What a token_register call meets whatever the vote decides: canister ids, a registered token's ledger and decimals
    (``keeps_ledger``), and, once launched, the realm's decimals for a new token that is its currency."""
    for key in ("ledger", "indexer"):
        if args.get(key) is not None and not chain.is_principal(args[key]):
            raise Fail(f"{key} is a canister id, such as ryjl3-tyaaa-aaaaa-aaaba-cai")
    old, realm = Token["id", args["symbol"]], Realm["1"]
    decimals, counts = int(args.get("decimals", old.decimals if old else 8)), realm.accounting_currency_decimals
    if old:
        keeps_ledger(old, args["ledger"], decimals)
    elif realm.status != "setup" and args["symbol"] == realm.accounting_currency and decimals != counts:
        raise Conflict(f"{args['symbol']} is the realm's currency, which counts in {counts} decimals, not {decimals}")


@op("treasury.manage", governed=realm_wide, returns="token", check=registering)
def token_register(c, args):
    """Register or update the fungible token ``symbol``: its ``ledger`` canister, optional ``indexer``, ``decimals``
    (default 8), ``fee`` (default 0) and ``rounding``, the decimals legislation counts it in (default 2, the cent; at
    most ``decimals``). Omitted options keep their current value. At most 100 tokens, deactivated ones too. ``ledger`` and
    ``indexer`` are canister ids. Once the realm has launched, a token keeps its ledger and its decimals: to use another
    ledger, register it under another symbol and deactivate this token (``token_set_active``). During setup a symbol
    moves to another ledger only while the realm holds none of it on its books and bills nothing in it: its balances and
    its open invoices are on the ledger it names now."""
    old = Token["id", args["symbol"]]
    if old and old.ledger and args["ledger"] != old.ledger:
        in_use(args["symbol"])
    decimals = int(args.get("decimals", old.decimals if old else 8))
    rounding = args.get("rounding", old.rounding if old else None)
    valid_rounding(rounding, decimals)
    t = registered(Token, args["symbol"])
    t.ledger, t.indexer = args["ledger"], args.get("indexer", t.indexer)
    t.decimals, t.fee, t.rounding = decimals, int(args.get("fee", t.fee)), rounding
    return {"token": t.id}


def activating(args):
    """What a token_set_active call meets whatever the vote decides: a registered token, which is not deactivated while it
    is the accounting currency. Returns the token."""
    token = find(Token, args["symbol"])
    if type(args["active"]) is not bool:
        raise Fail(f"active is true or false, not {args['active']!r}")
    if not args["active"] and token.id == currency():
        raise Conflict(f"{token.id} is the accounting currency: set another one first (realm_configure_tokens)")
    return token


@op("treasury.manage", governed=realm_wide, returns="token", check=activating)
def token_set_active(c, args):
    """Deactivate the token ``symbol`` (``active`` false), or activate it again. A deactivated token takes no new invoice,
    payroll, scheduled transfer, fine or restitution. What is open or decided in it ends as before, and a transfer paid
    at once moves its balance out. The accounting currency is not deactivated: set another one first. Returns ``token``."""
    token = activating(args)
    token.active = args["active"]
    return {"token": token.id}


def registering_nft(args):
    """What an nft_token_register call meets whatever the vote decides: the collection's canister, once the realm has
    minted there and launched (``keeps``)."""
    old = NFTToken["id", args["symbol"]]
    if old and old.total_supply:
        keeps(old, "register the other one under another symbol", canister=args["canister"])


@op("treasury.manage", governed=realm_wide, returns="nft_token", check=registering_nft)
def nft_token_register(c, args):
    """Register or update the NFT collection ``symbol`` at ``canister``, with optional ``name``, ``description``,
    ``required_license`` (licence kind needed to mint), ``transferable`` and ``supply_cap``; omitted ones are kept.
    Once the realm has launched, a collection keeps the canister it has minted in. At most 100 collections."""
    t = registered(NFTToken, args["symbol"])
    t.canister = args["canister"]
    for k in ("name", "description", "required_license"):
        setattr(t, k, args.get(k, getattr(t, k)))
    t.transferable = bool(args.get("transferable", t.transferable))
    t.supply_cap = int(args.get("supply_cap", t.supply_cap))
    return {"nft_token": t.id}


# --- funds, periods, budgets, allocation ----------------------------------------------------------

@op("org.manage_budget", governed=realm_wide, returns="fund")
def fund_create(c, args):
    """Create the fund with code ``fund``, optional ``name``, ``kind`` (default general) and owning ``department``.
    A department owns at most one fund."""
    if Fund["id", args["fund"]]:
        raise Conflict(f"fund {args['fund']} exists")
    dept = find(Department, args["department"]) if args.get("department") else None
    if dept is not None and dept.fund is not None:
        raise Conflict(f"{dept.id} already owns fund {dept.fund.id}")
    f = Fund(id=args["fund"], name=args.get("name", args["fund"]), kind=args.get("kind", "general"))
    f.department = dept
    return {"fund": f.id}


@op("org.manage_budget", governed=realm_wide, returns="period")
def period_open(c, args):
    """Open the fiscal ``period`` from ``starts_at`` to ``ends_at`` (seconds), optional ``name``. Periods open in
    order: it starts no earlier than the latest period ends."""
    starts, ends = int(args["starts_at"]), int(args["ends_at"])
    if ends <= starts:
        raise Fail(f"period {args['period']} ends before it starts")
    if FiscalPeriod["id", args["period"]]:
        raise Conflict(f"period {args['period']} exists")
    latest = FiscalPeriod.load_some(FiscalPeriod.max_id(), 1) if FiscalPeriod.max_id() else []
    if latest and starts < latest[0].ends_at:
        raise Conflict(f"starts before fiscal period {latest[0].id} ends")
    p = FiscalPeriod(id=args["period"], name=args.get("name", args["period"]), starts_at=starts, ends_at=ends)
    return {"period": p.id}


def unsettled_in(p):
    """The ids of the transfers booked in period ``p`` that are still owed (scheduled), in flight (sending), waiting to
    be reverted (pending) or unclear (unconfirmed): each can end with a reversal or a cancellation, which books in the
    period. An unconfirmed one is settled by transfer_revert, from the ledger's log or what a person saw on it."""
    return [t.id for status in ("scheduled", "sending", "pending", "unconfirmed")
            for t in each(Transfer, "status", status)
            if next((e.period for e in t.ledger_entries), None) == p]


@op("org.manage_budget", governed=realm_wide)
def period_close(c, args):
    """Close the fiscal ``period`` and its adopted budgets. Nothing can be booked while a closed period covers now. A
    period that holds a scheduled, sending or pending transfer does not close: cancel, pay or revert it first."""
    p = find(FiscalPeriod, args["period"])
    if p.status != "open":
        raise Conflict(f"{p.id} is {p.status}")
    unsettled = unsettled_in(p)
    if unsettled:
        raise Conflict(f"{p.id} holds {len(unsettled)} transfers still scheduled, sending, pending or unconfirmed, "
                       f"among them {', '.join(unsettled[:10])}: cancel, pay or revert them first (an unconfirmed one "
                       "with transfer_revert, which reads the ledger's log or takes what a person saw on it)")
    p.status = "closed"
    for b in p.budgets:
        if b.status in IN_FORCE:
            b.status = "closed"
    return {"period": p.id, "status": p.status}


def budget_department(args):
    return owner_of(find(Budget, args["budget"]).fund)


def held(b):
    """What a line holds besides its available credit: its reserved, committed and spent money (ggg I-FIN-9)."""
    return b.reserved + b.committed + b.actual


def refuse_underfunded(key, planned, name):
    """A line ``name`` that would replace the one in force in slot ``key`` carries what that holds, and plans at least
    that much."""
    for old in each(Budget, "slot", key):
        if old.status in IN_FORCE and held(old) > planned:
            raise Conflict(f"{name} plans {planned}, less than the {held(old)} that {old.id} holds")


def supersede(b):
    """Replace the line of the same slot that is in force, adopted or extended: it becomes ``amended``, and the money
    reserved, committed and spent against it carries over."""
    for old in each(Budget, "slot", b.slot):
        if old.id != b.id and old.status in IN_FORCE:
            old.status = "amended"
            b.reserved += old.reserved
            b.committed += old.committed
            b.actual += old.actual


def other_kind_in_slot(fund, p, category, kind):
    """A line of the other kind in the slot of ``fund``, ``p`` and ``category``, whatever its status, if any."""
    return next((b for b in each(Budget, "slot", slot(fund, p, category)) if b.kind != kind), None)


@op("org.manage_budget", governed=fund_department, returns="budget", check=not_the_fee)
def budget_draft(c, args):
    """Draft a budget line for ``fund`` in the open ``period``: ``planned`` amount for ``category``, of ``kind``
    ``revenue`` or ``expense``; a category is one kind in a fund and period. Returns ``budget``."""
    fund, p = find(Fund, args["fund"]), find(FiscalPeriod, args["period"])
    if p.status != "open":
        raise Conflict(f"{p.id} is {p.status}")
    if args["kind"] not in KINDS:
        raise Fail(f"kind is one of {', '.join(KINDS)}")
    other = other_kind_in_slot(fund, p, args["category"], args["kind"])
    if other:  # a line's slot has no kind: a category is revenue or expense, not both
        raise Fail(f"{args['category']} is a {other.kind} category of fund {fund.id} in {p.id}, not {args['kind']}")
    b = Budget(id=next_id(Budget, "B"), fund=fund, period=p, category=args["category"],
               slot=slot(fund, p, args["category"]), kind=args["kind"], planned=int(args["planned"]))
    return {"budget": b.id}


def lines_of(p):
    """The budget lines of fiscal period ``p``, in the order they were drafted."""
    return sorted(p.budgets, key=lambda b: int(b._id))


def draft_lines(args):
    """The draft lines a budget_propose call proposes: those of the ``fund`` it names, or of every fund when it names
    none."""
    fund = args.get("fund")
    if fund:
        find(Fund, fund)  # NotFound for a fund the realm does not have, not an empty proposal
    lines = lines_of(find(FiscalPeriod, args["period"]))
    return [b for b in lines if b.status == "draft" and (not fund or b.fund.id == fund)]


def propose_department(args):
    """The department that governs a budget_propose call (GGG D19): the owner of the fund it names, the root when it
    names none, as the budget of the whole realm is the realm's."""
    return fund_department(args) if args.get("fund") else root()


def totals_of(lines):
    totals = {"revenue": 0, "expense": 0}
    for b in lines:
        totals[b.kind] += b.planned
    return totals


def budget_totals(args, proposal=""):
    """The facts of a budget_propose call that are not its arguments (GGG's derived facts): ``revenue`` and ``expense``,
    the sums of ``planned`` over the lines it proposes of each kind: those ``proposal`` fixed when it was filed, if the
    call is its replay, and otherwise the draft lines it would propose."""
    return totals_of(fixed_lines(args, proposal) if proposal else draft_lines(args))


def check_years(args):
    """``years`` says how many periods a budget covers: at least one."""
    if args.get("years") is not None and int(args["years"]) < 1:
        raise Fail("a budget covers at least one year")


def refuse_unproposable(args, lines):
    """A budget with no line to propose, or with a total out of range, is refused before it is filed or adopted."""
    p, fund = find(FiscalPeriod, args["period"]), args.get("fund")
    if not lines:
        raise Conflict(f"{p.id} has no draft budget lines" + (f" of fund {fund}" if fund else "") + " to propose")
    for name, amount in totals_of(lines).items():
        if amount > MONEY_MAX:
            raise Fail(f"the planned {name} of {p.id} is {amount}, above the largest amount of money {MONEY_MAX}")


def refuse_total_out_of_range(old, planned):
    """An amendment that takes the year's planned revenue or expense of its fund past Money's range is refused, as
    budget_propose refuses such a total."""
    fund = old.fund.id if old.fund else None
    others = [b for b in old.period.budgets if b.status in IN_FORCE and b.kind == old.kind and b.slot != old.slot
              and (b.fund.id if b.fund else None) == fund]
    total = sum(int(b.planned) for b in others) + planned
    if total > MONEY_MAX:
        raise Fail(f"the planned {old.kind} of {old.period.id} would be {total}, above the largest amount of money "
                   f"{MONEY_MAX}")


def fix_lines(args, proposal):
    """Tie the draft lines of a budget_propose call to ``proposal``, the one that carries it, when it is filed: they are
    ``proposed``, the vote decides exactly these, and no other proposal takes them (``Conflict`` when no draft line is
    left)."""
    check_years(args)
    lines = draft_lines(args)
    refuse_unproposable(args, lines)
    for b in lines:
        b.status, b.proposal = "proposed", proposal


def release_lines(args, proposal):
    """A proposal that ended without adopting its lines gives them back: ``draft`` with no proposal, to be proposed
    again."""
    period = FiscalPeriod["id", args["period"]] if args.get("period") else None  # a stored action may name no period
    if period is None:
        return
    for b in lines_of(period):
        if b.status == "proposed" and b.proposal == proposal:
            b.status, b.proposal = "draft", ""


def fixed_lines(args, proposal):
    """The lines ``proposal`` fixed when it was filed, and that it has not adopted yet."""
    lines = lines_of(find(FiscalPeriod, args["period"]))
    return [b for b in lines if b.status == "proposed" and b.proposal == proposal]


def carried_lines(c, args):
    """The lines a budget_propose call adopts: those its proposal fixed when it was filed; a department that decides
    alone files no proposal, and adopts the draft lines the call names."""
    return fixed_lines(args, c.proposal) if c.proposal else draft_lines(args)


@op("org.manage_budget", governed=propose_department, check=check_years, derived=budget_totals, fixes=fix_lines,
    releases=release_lines)
def budget_propose(c, args):
    """Adopt the draft lines of the open fiscal ``period`` together: those of the ``fund`` it names, whose owner governs
    the call, or every fund's, which the realm governs. When a vote decides it, the lines are fixed as ``proposed`` when
    it is filed, and a proposal that ends without adopting them (rejected, expired, withdrawn, stopped or failed) gives
    them back as drafts. ``years`` says how many periods the plan covers, when more than one (a fact for legislation).
    The lines are adopted in the order they were drafted, each replacing the adopted or extended line of its fund and
    category (a later draft replaces an earlier one), and the spending booked against that carries over; every extended
    line of a fund whose lines it adopts is replaced (``amended``), whether the new budget names its category or not,
    and the extensions of the other funds stand. Returns ``period``, ``budgets`` and the planned ``revenue`` and
    ``expense``."""
    p, lines = find(FiscalPeriod, args["period"]), carried_lines(c, args)
    if p.status != "open":
        raise Conflict(f"{p.id} is {p.status}; only the lines of an open period can be adopted")
    if c.proposal and not lines:  # filed before the lines of a budget were fixed to the proposal that carries them
        raise Conflict(f"{c.proposal} fixed no budget line when it was filed: propose the budget again")
    refuse_unproposable(args, lines)
    for b in lines:
        refuse_underfunded(b.slot, b.planned, f"line {b.id}")
    for b in lines:
        supersede(b)
        b.status, b.proposal = "adopted", c.proposal
    adopted_funds = {b.fund.id for b in lines}
    for b in p.budgets:  # a fund's adopted budget stands alone: no extended line of the fund stands beside it
        if b.status == "extended" and b.fund.id in adopted_funds:
            b.status = "amended"
    return {"period": p.id, "budgets": [b.id for b in lines], **totals_of(lines)}


def previous_period(p):
    """The fiscal period opened just before ``p``, if any. Periods open in order, so their rows do."""
    n = int(p._id) - 1
    return FiscalPeriod.load_some(n, 1)[0] if n >= 1 else None


def standing_at_end(p):
    """The budget of period ``p`` as it stood when it ended: of each fund and category, the newest line that was adopted
    or extended (``closed`` once the period is), never one a newer line replaced."""
    newest = {}
    for b in lines_of(p):
        if b.status in (*IN_FORCE, "closed"):
            newest[b.slot] = b
    return list(newest.values())


@op("org.manage_budget", returns="extended")
def budget_extend(c, args):
    """Carry the budget of the period before the open fiscal ``period`` over into it, as ``extended`` lines, without a
    vote, fund by fund: for each fund that has no extended, proposed or adopted line in the period yet (draft lines do
    not count). They hold, and cap spending, until an adopted budget of the fund replaces them. Refused with Conflict
    when no fund is left to carry. The lines carried are those of the earlier period as they stood at its end,
    adopted, extended or closed with it, except a line whose category the period already holds as the other kind,
    even in a draft. Returns ``extended``, how many lines."""
    p = find(FiscalPeriod, args["period"])
    if p.status != "open":
        raise Conflict(f"{p.id} is {p.status}")
    held = {b.fund.id for b in p.budgets if b.status in ("extended", "proposed", "adopted")}
    before = previous_period(p)
    lines = [b for b in standing_at_end(before)
             if b.fund.id not in held and not other_kind_in_slot(b.fund, p, b.category, b.kind)] if before else []
    if not lines:
        raise Conflict(f"no fund is left to carry into {p.id}: the period before has no budget for a fund without a line "
                       f"in it")
    for b in lines:
        Budget(id=next_id(Budget, "B"), fund=b.fund, period=p, category=b.category, slot=slot(b.fund, p, b.category),
               kind=b.kind, planned=b.planned, status="extended")
    return {"period": p.id, "extended": len(lines)}


@op("org.manage_budget", governed=budget_department, returns="budget")
def budget_amend(c, args):
    """Replace the adopted ``budget`` with a new adopted version planning ``planned``, which is at least what the line
    holds: its reserved, committed and spent money. Returns the new ``budget``."""
    old = find(Budget, args["budget"])
    if old.status != "adopted":
        raise Conflict(f"{old.id} is {old.status}; only an adopted budget can be amended")
    refuse_underfunded(old.slot, int(args["planned"]), f"the amendment of {old.id}")
    refuse_total_out_of_range(old, int(args["planned"]))
    b = Budget(id=next_id(Budget, "B"), fund=old.fund, period=old.period, category=old.category, slot=old.slot,
               kind=old.kind, planned=int(args["planned"]), proposal=c.proposal)
    supersede(b)
    b.status = "adopted"
    return {"budget": b.id, "amends": old.id}


def staged(args):
    """The line ``budget_stage`` moves money on, with the reserved and committed money it would hold, or why it cannot
    (ggg I-FIN-9)."""
    b = find(Budget, args["budget"])
    reserve, commit = int(args.get("reserve", 0)), int(args.get("commit", 0))
    if b.status != "adopted" or b.kind != "expense":
        raise Fail(f"{describe(b)} is not an adopted expense line")
    if reserve == 0 and commit == 0:
        raise Fail("the stage moves no money")
    reserved, committed = b.reserved + reserve, b.committed + commit
    if reserved < 0 or committed < 0:
        raise Conflict(f"{describe(b)} would hold less than nothing reserved or committed")
    over = reserved + committed + b.actual - b.planned
    if over > 0:
        raise Conflict(f"{describe(b)} plans {b.planned}; this stage would take it {over} above")
    return b, reserved, committed


@op("org.manage_budget", governed=budget_department, check=staged)
def budget_stage(c, args):
    """Move money between the stages of the adopted expense ``budget`` line: ``reserve`` and ``commit`` are added to what
    it has reserved and committed (each 0 when left out), a negative one releasing it (committing what was reserved is
    ``reserve`` -x and ``commit`` x). Refused with Conflict when either would fall below zero or the line's available credit would, and
    when both are zero or the line is not an adopted expense line, as a bad argument."""
    b, reserved, committed = staged(args)
    b.reserved, b.committed = reserved, committed
    return {"budget": b.id, "reserved": reserved, "committed": committed}


@op("treasury.view", read=True, returns="budgets")
def budget_list(c, args):
    """One page of budget lines (``from``, ``count``), optionally only those of ``fund`` or ``period``, each with its
    planned, reserved, committed and actual money; ``next`` continues it. A page can hold fewer matches than ``count``:
    follow ``next``."""
    def wanted(b):
        return args.get("fund") in (None, b.fund.id) and args.get("period") in (None, b.period.id)
    rows, nxt = page(Budget, args, wanted)
    return {"budgets": [{**view(b, *LINE), "fund": b.fund.id, "period": b.period.id} for b in rows], "next": nxt}


def rule_department(args):
    rule = AllocationRule["id", args["rule"]] if "rule" in args else None
    return owner_of(find(Fund, rule.source_fund if rule else args["source_fund"]))


def shares_of(args):
    """The ``rules`` of an ``allocation_rule_draft`` call, a list of ``{fund, share}`` as GGG has it, refused if it is
    not one or its shares are not whole numbers of hundred-millionths adding up to at most 100 %."""
    rules = args.get("rules")
    if not isinstance(rules, list):
        raise Fail("rules is a list of {fund, share}, each share in hundred-millionths: 30 % of WELFARE is "
                   f'[{{"fund": "WELFARE", "share": {30 * PERCENT}}}]')
    shares = []
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("fund"), str) or type(rule.get("share")) is not int:
            raise Fail("each rule is a {fund, share}: a fund code and a whole number of hundred-millionths")
        shares.append({"fund": rule["fund"], "share": rule["share"]})
    if len({s["fund"] for s in shares}) < len(shares) or any(s["share"] < 0 for s in shares) \
            or sum(s["share"] for s in shares) > ONE:
        raise Fail(f"each fund is named once, and the shares are not negative and add up to at most {ONE} (100 %)")
    return shares


@op("org.manage_budget", governed=rule_department, returns="rule", check=shares_of)
def allocation_rule_draft(c, args):
    """Draft how payments into ``source_fund`` are split: ``rules`` is a list of ``{fund, share}``, each share in
    hundred-millionths (30 % is 30000000), adding up to at most 100000000. Returns ``rule``."""
    source, shares = find(Fund, args["source_fund"]), shares_of(args)
    for share in shares:
        find(Fund, share["fund"])
    r = AllocationRule(id=next_id(AllocationRule, "AR"), source_fund=source.id, rules=shares)
    return {"rule": r.id}


@op("org.manage_budget", governed=rule_department)
def allocation_rule_propose(c, args):
    """Adopt the draft allocation ``rule``, superseding its source fund's adopted rule."""
    r = find(AllocationRule, args["rule"])
    if r.status != "draft":
        raise Conflict(f"{r.id} is {r.status}; only a draft can be adopted")
    source = find(Fund, r.source_fund)
    old = adopted_rule(source)
    if old:
        old.status = "superseded"
    source.allocation_rule = r.id
    r.status, r.proposal = "adopted", c.proposal
    return {"rule": r.id, "status": r.status}


@op("realm.data_view", read=True)
def budget_view(c, args):
    """How the realm budgets its money, for any member: one page of ``funds`` (``from``, ``count``; ``next`` continues
    it), each with its ``balances``, its adopted allocation ``rule`` and its ``budgets`` in force (adopted or extended)
    in one fiscal ``period`` (an id; default the one covering now, null if none does); the latest fiscal ``periods`` to
    choose from; the treasury ``config``; the accounting ``currency`` with its ``decimals``; and up to ten newest
    ``rule_drafts``. Single ledger entries stay with ``ledger_view``."""
    chosen = find(FiscalPeriod, args["period"]) if args.get("period") else period_at(chain.now())
    lines = {}  # fund id -> the budgets in force in the chosen period: one period's lines, however old the funds
    for b in chosen.budgets if chosen else []:
        if b.status in IN_FORCE:
            lines.setdefault(b.fund.id, []).append({**view(b, *LINE), "period": chosen.id})
    rows, nxt = page(Fund, args)
    funds = []
    for f in rows:
        rule = adopted_rule(f)
        funds.append({**view(f, "id", "name", "kind", "balances"), "department": owner_of(f).id,
                      "rule": view(rule, "id", "rules") if rule else None, "budgets": lines.get(f.id, [])})
    t, symbol = Treasury["1"], currency()
    drafts = [r for r in latest(AllocationRule) if r.status == "draft"][:DRAFTS]
    return {"funds": funds, "next": nxt, "currency": symbol, "decimals": decimals_of(symbol),
            "period": chosen.id if chosen else None,
            "periods": [view(p, "id", "name", "starts_at", "ends_at", "status") for p in reversed(latest(FiscalPeriod))],
            "config": t.config if t else {},
            "rule_drafts": [view(r, "id", "source_fund", "rules") for r in drafts]}


# --- payroll and reports --------------------------------------------------------------------------

PAYROLL_MOST = 500  # transfers a payroll_run with a limit books: 11 of the 40 billion instructions a message has
DEBTS = 5  # overdue invoices one salary pays at most
# Salaries a batch that withholds pays at most: before paying anyone it reads the ledger for each one's debts, two calls
# for each of DEBTS invoices, so at most 500 calls, not 5 000, and a call ends well before a run is taken for dead
# (tasks.STUCK). ``unpaid`` says how many are left for the next call.
WITHHOLD_MOST = 50
DONE_KEPT = 500  # finished payrolls remembered, so that they are not counted through again


@op("org.manage_budget", governed=lambda a: find(Department, a["department"]))
def payroll_run(c, args):
    """Pay each active, non-agent appointee of ``department`` their position's salary in ``symbol`` (default the realm
    currency) from its fund, once per ``period`` label (e.g. 2026-11): all of them, or nobody when the fund cannot.
    Returns ``transfers``, ``seats``, ``total``.

    With a ``limit`` (1 to 500; 50 at most with ``withhold``), pay at most that many of those not yet paid for the period,
    whom the fund can pay, and leave the others for the next call: ``unpaid`` counts them. Then also, optionally: ``since`` and ``until`` (dates, the
    second not included), to pay whoever held a seat between them, though it has ended; and ``withhold``, the share of a
    salary (hundred-millionths) that may go to the employee's own overdue invoices of the ``kinds`` named (the reason of an
    invoice before its first colon), the oldest first. A part that does not reach its invoice is owed to the employee: the
    next call pays it."""
    dept, label = find(Department, args["department"]), args["period"]
    fund, symbol = dept.fund, args.get("symbol") or currency()
    if fund is None:
        raise Conflict(f"{dept.id} has no fund")
    note = f"payroll {label} {dept.id}"
    if args.get("limit") is not None:
        return (yield from pay_batch(c, dept, fund, symbol, note, args))
    if first(Transfer, "payroll", note):
        raise Conflict(f"{dept.id} payroll for {label} already ran")
    seats = [(seat_of(pos, a.user), a.user, pos.salary) for pos in dept.positions if pos.salary > 0
             for a in pos.appointments if a.status == "active" and not a.agent]
    total = sum(s for _, _, s in seats)
    fees = len(seats) * active(symbol).fee
    need = total + fees
    if balance(fund, symbol) < need:
        raise Conflict(f"fund {fund.id} holds {balance(fund, symbol)} {symbol}, payroll needs {need}")
    p = period()
    refuse_overspend(p, spending(fund, "payroll", total, fees))  # all or none
    batch = [reserve(p, fund, user, symbol, salary, "payroll", f"{note}: {user}", payroll=note, seat=seat, salary=salary,
                     user=user) for seat, user, salary in seats]
    results = []
    for t in batch:
        results.append((yield from send(t)))
    return {"transfers": results, "seats": len(batch), "total": total}


def batch_terms(args):
    """``limit``, ``withhold``, ``kinds`` and the seconds between which a seat is paid, or None for the seats held now."""
    limit, share = args["limit"], args.get("withhold") or 0
    if type(limit) is not int or not 1 <= limit <= PAYROLL_MOST:
        raise Fail(f"limit is a whole number from 1 to {PAYROLL_MOST}")
    if type(share) is not int or not 0 <= share < ONE:
        raise Fail(f"withhold is a whole number from 0 to {ONE - 1}")
    if share and not (isinstance(args.get("kinds"), list) and args["kinds"]):
        raise Fail("withhold needs kinds, the kinds of invoice a salary may pay")
    kinds = kinds_of(args)
    if share:
        limit = min(limit, WITHHOLD_MOST)
    if not args.get("since") and not args.get("until"):
        return limit, share, kinds, None
    try:
        start, end = (localtime.day_bounds(localtime.day_number(args.get(k)))[0] // localtime.NS for k in ("since", "until"))
    except ValueError as e:
        raise Fail(str(e))
    if start >= end:
        raise Fail("since is before until")
    return limit, share, kinds, (start, end)


def seat_of(position, user):
    """What a payroll transfer names the seat it pays by."""
    return f"{position.id}:{user}"


def paid_seats(dept, span):
    """The ``(seat, user, salary)`` of each seat of ``dept`` to pay, at today's salary: those held now, or between the two
    seconds of ``span``. Who left a seat and took it again in between holds it once."""
    def held(a):
        if span is None:
            return a.status == "active"
        return (a.started_at or 0) < span[1] and (a.status == "active" or (a.ended_at or 0) > span[0])

    return [(seat_of(pos, user), user, pos.salary) for pos in dept.positions
            for user in dict.fromkeys(a.user for a in pos.appointments if not a.agent and held(a))]


def paid_before(seats, unnamed):
    """The seats paid whole by the transfers of a release that did not record the seat: ``unnamed`` has their amounts by
    user. Each paid the seat of that salary, or, when the salary has changed since, one of the user's others."""
    found = set()
    for exact in (True, False):
        for seat, user, salary in seats:
            amounts = unnamed.get(user, [])
            if amounts and salary and seat not in found and (salary in amounts or not exact):
                amounts.remove(salary if exact else amounts[0])
                found.add(seat)
    return found


def payable(note, seats, limit, funds, fee, share, debts):
    """Of ``seats``, the ``(seat, user, salary, rest, cuts)`` to pay now: at most ``limit`` not yet paid whole under the
    payroll ``note``, in order, passing over what ``funds`` cannot cover; and how many are left unpaid after them. ``rest``
    is what the seat is still owed of its ``salary``, and ``cuts`` the ``(invoice id, amount)`` of it that pay the user's
    ``debts``, within ``share`` of the salary. A transfer that failed gave its money back, so it is owed again; one whose
    outcome is not known is not."""
    paid, salaries, unnamed = {}, {}, {}
    for t in each(Transfer, "payroll", note):
        if t.status in ("failed", "cancelled"):
            continue
        if t.seat:
            paid[t.seat], salaries[t.seat] = paid.get(t.seat, 0) + t.amount, t.salary
        else:
            unnamed.setdefault(t.to, []).append(t.amount)
    done = paid_before(seats, unnamed)
    owed = {user: [list(d) for d in rows] for user, rows in debts.items()}
    chosen, left, moves = [], 0, PAYROLL_MOST
    for seat, user, salary in seats:
        salary = salaries.get(seat, salary)  # the one it began to be paid at
        rest = salary - paid.get(seat, 0)
        if seat in done or rest <= 0:
            continue
        cuts, room = [], 0 if seat in paid else salary * share // ONE
        for debt in owed.get(user, []):
            part = min(debt[1], room)
            if part > 0:
                cuts.append((debt[0], part))
                debt[1] -= part
                room -= part
        cost = rest + fee * (1 + len(cuts))
        if len(chosen) < limit and cost <= funds and moves > len(cuts):
            chosen.append((seat, user, salary, rest, cuts))
            funds, moves = funds - cost, moves - 1 - len(cuts)
        else:
            left += 1
    return chosen, left


def debts_of(user, symbol, kinds):
    """The overdue invoices of ``user`` in ``symbol`` of one of ``kinds``, the oldest first, as ``(invoice id, what is
    missing)``. The ledger is asked first: whoever has paid owes nothing, and an invoice past its date is overdue, though
    nobody checked it yet. A generator."""
    rows = sorted((i for i in each(Invoice, "payer", f"User:{user}")
                   if i.symbol == symbol and i.reason.partition(":")[0] in kinds
                   and (i.status == "overdue" or (i.status == "pending" and 0 < i.due_at < chain.now()))),
                  key=lambda i: (i.due_at, int(i._id)))
    found = []
    for i in [r.id for r in rows[:DEBTS]]:
        if (yield from refresh(find(Invoice, i))) != "overdue":
            continue
        held = yield from held_by(find(Invoice, i), find(Token, symbol).ledger)
        inv = find(Invoice, i)
        coming = sum(t.amount for t in inv.transfers if t.status in ("sending", "pending", "unconfirmed"))
        if inv.amount > held + coming:
            found.append((i, inv.amount - held - coming))
    return found


def finished(note, span, add=False):
    """Whether everyone who held a seat in ``span``, two seconds, was paid under the payroll ``note``, a time that is over;
    or, with ``add``, remember it. Kept with its span: another span of the same payroll is not done by it."""
    t, key = Treasury["1"], f"{note} {span[0]}-{span[1]}"
    done = t.payrolls_done if t is not None else []
    if add and t is not None and key not in done:
        t.payrolls_done = [*done, key][-DONE_KEPT:]
    return key in done


def recover_stopped(note):
    """Take out of ``sending`` the transfers of the payroll ``note`` that a batch booked and stopped sending: a trap after
    one of its ledger answers, or an upgrade, ends its loop, and nothing else sends the rest. A batch is taken for
    stopped once nothing of it has moved, no transfer booked nor sent, for IN_FLIGHT, the time an answer may still
    come: until then it may be running, and a transfer it will still send is not touched. One whose call went out is
    ``unconfirmed``, settled by the ledger's log as any (transfer_revert); one never sent is reversed, and its seat is
    owed again."""
    rows = list(each(Transfer, "payroll", note))
    if not any(t.status == "sending" for t in rows):
        return
    if chain.now() < max(max(t.at or 0, t.sent_at or 0) for t in rows) + IN_FLIGHT:
        return
    for t in rows:
        if t.status == "sending":
            out_of_sending(t, "its batch stopped")


def out_of_sending(t, why):
    """Take ``t``, left ``sending`` by a message that ended before its result was kept, out of it: ``unconfirmed`` when
    its call went out (``sent_at``), to be settled by the ledger's log as any; reversed when it never went out. Its
    caller has made sure that nothing still running will send it or take its answer (IN_FLIGHT)."""
    if t.sent_at:
        t.status, t.reply = "unconfirmed", f"{why} before the ledger's answer was kept"
    else:
        reverse(t, f"{why} before it was sent")


def pay_batch(c, dept, fund, symbol, note, args):
    """payroll_run with a ``limit``. First what an earlier batch of ``note`` left sending, when it stopped
    (``recover_stopped``). A generator."""
    limit, share, kinds, span = batch_terms(args)
    nothing = {"transfers": [], "seats": 0, "total": 0, "unpaid": 0}
    c.quiet = True  # until it pays someone: the audit log keeps the passes that did
    recover_stopped(note)
    if span and finished(note, span):
        return nothing
    paid_in = {t.symbol for t in each(Transfer, "payroll", note) if t.status not in ("failed", "cancelled")}
    other = next((s for s in paid_in if s != symbol), None)
    if other:  # what a seat was paid is counted in the token it was paid in, never in another
        raise Conflict(f"{note} is paid in {other}: a payroll is paid in one token, and this call names {symbol}")
    fee = (find(Token, symbol) if paid_in else active(symbol)).fee

    def choose(debts):
        return payable(note, paid_seats(dept, span), limit, balance(find(Fund, fund.id), symbol), fee, share, debts)

    chosen, left = choose({})
    if chosen and share:
        debts = {}
        try:
            for user in dict.fromkeys(user for _, user, *_ in chosen):
                debts[user] = yield from debts_of(user, symbol, kinds)
        except Fail:
            raise
        except Exception as e:  # noqa: BLE001  a ledger that does not answer: nobody is paid, and the next call tries again
            raise Unavailable(f"the ledger did not answer: {str(e)[:200]}")
        dept, fund = find(Department, dept.id), find(Fund, fund.id)  # the ledger's answers ended the message
        chosen, left = choose(debts)
    if not chosen:
        made = list(each(Transfer, "payroll", note))
        # Done only when it paid somebody: a span in which nobody held a seat marks nothing, or the right one later
        # would find it done
        if not left and span and span[1] <= chain.now() and made and all(
                t.status in ("completed", "failed", "cancelled") for t in made):
            finished(note, span, add=True)
        return {**nothing, "unpaid": left}
    p, batch, refusal, total = period(), [], None, 0
    for seat, user, salary, rest, cuts in chosen:
        try:
            refuse_overspend(p, spending(fund, "payroll", rest, fee * (1 + len(cuts))))
        except Fail as e:  # the budget has no room for this one: it may for a smaller salary
            refusal, left = refusal or e, left + 1
            continue
        part = {"payroll": note, "seat": seat, "salary": salary, "user": user}
        pay = reserve(p, fund, user, symbol, rest - sum(n for _, n in cuts), "payroll", f"{note}: {user}", **part)
        batch.append((pay.id, [withhold(p, fund, find(Invoice, i), symbol, n, part) for i, n in cuts]))
        total += rest
    if not batch:
        raise refusal
    c.quiet, results, touched = False, [], []
    for pay, cuts in batch:
        sent = [(yield from send(find(Transfer, pay)))]
        for cut in cuts:
            if sent[0]["status"] == "failed":  # not paid, so nothing is withheld: the next call pays the whole salary
                if find(Transfer, cut).status == "sending":  # a recovery may have reversed it already
                    reverse(find(Transfer, cut), "the salary was not paid", status="cancelled")
                continue
            sent.append((yield from send(find(Transfer, cut))))
            touched.append(find(Transfer, cut).invoice.id)
        results += sent
        left += any(out["status"] == "failed" for out in sent)
    for i in dict.fromkeys(touched):
        try:
            yield from refresh(find(Invoice, i))
        except Exception:  # noqa: BLE001  the salaries are paid: the next check of the invoice finds its money
            continue
    return {"transfers": results, "seats": len(batch), "total": total, "unpaid": left}


def withhold(p, fund, inv, symbol, amount, part):
    """Book ``amount`` of a salary as paid to the realm's account of ``inv``, an invoice of its employee's, where its check
    finds it as any payment. ``part`` is what every transfer of that salary records. Returns the transfer's id."""
    t = reserve(p, fund, f"Invoice:{inv.id}", symbol, amount, "payroll", f"{part['payroll']}: {part['user']}, withheld for {inv.id}",
                **part)
    t.invoice = inv
    return t.id


def statements_of(period, args):
    """The statements a report of ``period`` freezes now: the ledger's running ones, and the issuer's ``adjustments``
    beside them."""
    s = period.statements
    statements = {"accounts": dict(sorted(s["accounts"].items())),
                  "fund_balances": dict(sorted(s["fund_balances"].items())), "debit": s["debit"], "credit": s["credit"]}
    if args.get("adjustments") is not None:
        if not isinstance(args["adjustments"], dict):
            raise Fail("adjustments is a map of the figures the issuer adds")
        statements["adjustments"] = args["adjustments"]
    return statements


def reporting(user, args, grant):
    p, kind = find(FiscalPeriod, args["period"]), args.get("kind", "period_close")
    s = statements_of(p, args)
    previous = [r for r in p.reports if r.kind == kind]
    return you_sign(f"Issues a {quoted(kind)} report of fiscal period {quoted(p.id)}, "
                    + (f"which replaces report {previous[-1].id}" if previous else "the first of its kind"),
                    ("Report totals", f"debit {s['debit']}, credit {s['credit']}"),
                    ("Report fund balances", readable(s["fund_balances"])),
                    ("Report accounts", readable(s["accounts"])),
                    ("Report adjustments", readable(s["adjustments"]) if "adjustments" in s else "none"),
                    ("Report source hash", "sha256:" + p.source_hash))


@op("treasury.manage", signing=True, returns="report", summary=reporting, title="Issue a financial report")
def report_issue(c, args):
    """Freeze the statements of fiscal ``period`` as a report of ``kind`` (default period_close), with a hash chained
    over its ledger entries in id order, superseding the previous one of that kind. The issuer may add figures the
    ledger does not keep, as a map of ``adjustments``; they stand beside the ledger's in the statements and outside
    the hash. Returns ``report``, ``source_hash``, ``supersedes``."""
    p, kind = find(FiscalPeriod, args["period"]), args.get("kind", "period_close")
    statements = statements_of(p, args)
    previous = [r for r in p.reports if r.kind == kind]
    r = FinancialReport(id=next_id(FinancialReport, "FR"), kind=kind, period=p, as_of=chain.now(),
                        statements=statements, source_hash="sha256:" + p.source_hash,
                        issued_by=c.user, supersedes=previous[-1].id if previous else "")
    return {"report": r.id, "source_hash": r.source_hash, "supersedes": r.supersedes}


# --- loans ----------------------------------------------------------------------------------------

def period_of(term):
    """A loan's ``term`` as the Period it is: a ``count`` of ``unit``, one of day, working_day, month or year."""
    if not isinstance(term, dict) or type(term.get("count")) is not int or term.get("unit") not in PERIOD_UNITS:
        raise Fail(f"a term is a count of {', '.join(PERIOD_UNITS)}")
    return {"count": term["count"], "unit": term["unit"]}


def treasury_row():
    return Treasury["1"] or Treasury(id="1")


@op("org.manage_budget", governed=realm_wide, returns="loan")
def loan_create(c, args):
    """Record that the realm borrowed ``amount`` from the outside body ``lender`` for ``term`` at ``rate``,
    for the fund ``fund``, in the accounting currency, with optional ``facts`` for legislation. The money moves
    outside the realm; this records the debt. Returns ``loan``."""
    amount, symbol = positive(args), currency()
    if not symbol:
        raise Conflict("the realm has no accounting currency")
    find(Fund, args["fund"])
    find(External, args["lender"])
    if treasury_row().debt_outstanding + amount > MONEY_MAX:
        raise Fail(f"the debt of the realm would pass the largest amount of money, {MONEY_MAX}")
    loan = Loan(id=next_id(Loan, "LOAN"), lender=args["lender"], amount=amount, symbol=symbol,
                term=period_of(args["term"]), rate=int(args["rate"]), fund=args["fund"], outstanding=amount,
                facts=args.get("facts") or {})
    treasury_row().debt_outstanding += amount
    return {"loan": loan.id}


@op("org.manage_budget", returns="loan")
def loan_repay(c, args):
    """Record that ``amount`` of the ``loan`` was repaid, with optional ``reason``. A repayment never exceeds what is
    outstanding; the loan that reaches zero is repaid. Returns ``loan``."""
    loan, amount = find(Loan, args["loan"]), positive(args)
    if amount > loan.outstanding:
        raise Conflict(f"{loan.id} has {loan.outstanding} outstanding, less than {amount}")
    loan.outstanding -= amount
    if loan.outstanding == 0:
        loan.status = "repaid"
    treasury_row().debt_outstanding -= amount
    return {"loan": loan.id}


@op("treasury.view", read=True, returns="loans")
def loan_list(c, args):
    """One page of the realm's loans (``from``, ``count``), optionally only those with ``status`` active or repaid;
    ``next`` continues it. A page can hold fewer matches than ``count``: follow ``next``."""
    rows, nxt = page(Loan, args, lambda loan: args.get("status") in (None, loan.status))
    return {"loans": [view(loan) for loan in rows], "next": nxt}


# --- payment accounts -----------------------------------------------------------------------------

def account_owner(user, args):
    org = args.get("organization")
    if not org:
        return f"User:{user}"
    auth.refuse_unless_acting_admin(find(Organization, org), user)
    return f"Organization:{org}"


def adding_account(user, args, grant):
    """What a payout account added for ``user`` changes: the realm pays an owner at the first account that names the token."""
    owner, symbol = account_owner(user, args), args.get("symbol", "")
    who = "you" if owner == f"User:{user}" else owner
    if not symbol:
        return [{"label": "What changes", "value": "It names no token, so no payment is sent to it"}]
    now = address(owner, symbol)
    paid = f"Realm payments to {who} in {quoted(symbol)}"
    if any(a.symbol == symbol for a in each(PaymentAccount, "owner", owner)):
        effect = f"{paid} keep going to {quoted(now)}; this account comes after it"
    else:
        effect = f"{paid} will go to {quoted(args['address'])} instead of {quoted(now)}"
    return [{"label": "What changes", "value": effect}]


def removing_account(user, args, grant):
    """What removing a payout account of ``user`` changes: where the realm pays the owner in that token afterwards."""
    a = find(PaymentAccount, args["account"])
    if a.owner != account_owner(user, args):
        raise Forbidden(f"{a.id} is not yours")
    who = "you" if a.owner == f"User:{user}" else a.owner
    after = next((b.address for b in each(PaymentAccount, "owner", a.owner) if b.symbol == a.symbol and b.id != a.id),
                 a.owner.removeprefix("User:"))
    account = f"{quoted(a.address)} on {quoted(a.network)}" + (f" ({quoted(a.label)})" if a.label else "")
    paid = f"Realm payments to {who} in {quoted(a.symbol) if a.symbol else 'any token'}"
    return [{"label": "Payout account", "value": account},
            {"label": "What changes", "value": f"{paid} will go to {quoted(after)} instead of {quoted(a.address)}"}]


def valid_address(args):
    """The ``address`` of a payout account is a valid account id, the text of a principal that somebody can spend from
    (``lost``): the realm pays it by an ICRC-1 transfer to that principal, so the address of another network, such as a
    Bitcoin address, cannot be paid."""
    if not chain.is_principal(args["address"]):
        raise Fail(f"{quoted(str(args['address'])[:60])} is not a valid account id: enter the principal of the account "
                   f"that should receive the token, as {PRINCIPAL_TEXT}. The realm pays by ICRC-1 transfer, so an "
                   "address on another network, such as a Bitcoin address, cannot be paid")
    if lost(args["address"]):
        raise Fail(f"{lost(args['address'])}. Enter the principal of an account you can spend from")


@op("self.data_manage", returns="account", check=valid_address, summary=adding_account, title="Add a payout account")
def payment_account_add(c, args):
    """Add a payout account (``network``, ``address``, optional ``symbol`` and ``label``) for you, or for
    ``organization`` if you administer it. Transfers in ``symbol`` are paid to it. The ``address`` is the text of a
    principal. Returns ``account``."""
    a = PaymentAccount(id=next_id(PaymentAccount, "PA"), owner=account_owner(c.user, args), network=args["network"],
                       address=args["address"], symbol=args.get("symbol", ""), label=args.get("label", ""))
    return {"account": a.id}


@op("self.data_manage", returns="account", summary=removing_account, title="Remove a payout account")
def payment_account_remove(c, args):
    """Remove your payout ``account``, or with ``organization`` one of an organization you administer. Returns the
    ``account`` as it was."""
    a = find(PaymentAccount, args["account"])
    if a.owner != account_owner(c.user, args):
        raise Forbidden(f"{a.id} is not yours")
    gone = view(a)
    a.delete()
    return {"account": gone}


# --- court-ordered token actions ------------------------------------------------------------------

def ledger_memo(args):
    """The memo a court-ordered call leaves on the ledger: the first 64 characters of its ``reason``."""
    return str(args.get("reason", ""))[:64]


def forcing_transfer(user, args, grant):
    token = find(Token, args["symbol"])
    return you_sign(f"By court order, moves {money(positive(args), token.id)} from {quoted(args['from'])} to "
                    f"{quoted(args['to'])} on the ledger of {token.id}", ("Ledger memo", quoted(ledger_memo(args))))


@op("token.force_transfer", signing=True, governed=realm_wide, parties=lambda a: {a.get("from", ""), a.get("to", "")},
    returns="transfer", summary=forcing_transfer, title="Move tokens by court order")
def token_force_transfer(c, args):
    """By court order, move ``amount`` of ``symbol`` from principal ``from`` to principal ``to`` on the token's ledger,
    with optional ``reason`` as memo. Returns ``transfer``, ``status`` and ``ledger_tx``."""
    token, amount = find(Token, args["symbol"]), positive(args)
    arg = (f'(record {{ from = {account(args["from"])}; to = {account(args["to"])}; amount = {amount} : nat; '
           f'memo = opt {text(ledger_memo(args))} }})')
    p = period()
    t = Transfer(id=next_id(Transfer, "TR"), sender=args["from"], to=args["to"], symbol=token.id, amount=amount,
                 status="sending", at=chain.now())
    reply = yield from chain.call(token.ledger, "force_transfer", arg)
    # Read again after the call: the period read before it would write back the statements booked meanwhile.
    t, p = find(Transfer, t.id), open_or_none(FiscalPeriod["id", p.id]) if p else None
    status, tx = outcome(reply)
    if status != "completed":
        t.status, t.reply = status, reply[:200]
        return {"transfer": t.id, "status": t.status, "error": reply[:200]}
    post(p, [("asset", "custody", amount, 0, None), ("asset", "custody", 0, amount, None)], token.id,
         f"court-ordered {t.id}: {args['from']} to {args['to']}", transfer=t)
    t.status, t.ledger_tx = "completed", tx
    return {"transfer": t.id, "status": t.status, "ledger_tx": tx}


def freezing_account(user, args, grant):
    token = find(Token, args["symbol"])
    return you_sign(f"{'Freezes' if args.get('frozen', True) else 'Unfreezes'} {quoted(args['account'])} "
                    f"on the ledger of {token.id}", ("Ledger memo", quoted(ledger_memo(args))))


@op("token.freeze", signing=True, governed=realm_wide, parties=lambda a: {a.get("account", "")},
    summary=freezing_account, title="Freeze or unfreeze a token account")
def token_freeze(c, args):
    """Freeze principal ``account`` on the ``symbol`` ledger with optional ``reason``; ``frozen`` false unfreezes it."""
    token = find(Token, args["symbol"])
    method = "freeze_account" if args.get("frozen", True) else "unfreeze_account"
    reply = yield from chain.call(token.ledger, method,
                                  f'(record {{ account = {account(args["account"])}; '
                                  f'reason = opt {text(ledger_memo(args))} }})')
    if outcome(reply)[0] != "completed":
        raise Fail(f"{method} not confirmed: {reply[:200]}")
    return {"account": args["account"], "frozen": method == "freeze_account"}
