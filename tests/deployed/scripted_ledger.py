"""A ledger for PocketIC whose answers a test sets while it runs: what it answers a transfer with, the balance it shows
every account, and the balance of one account apart (the capital's, which books a sweep once its account holds it).

It is a hand-assembled WebAssembly module, as mock_ledger is, of four methods: ``icrc1_balance_of``, ``icrc1_transfer``,
``mock_set``, which takes raw bytes (no Candid): a slot number, then what the slot holds, and ``mock_transfers``, the
number of transfers it was asked for, as four raw bytes. ``icrc1_balance_of`` answers the caller named in slot 2 with
slot 3 and anyone else with slot 1; ``icrc1_transfer`` answers with slot 0. It has no ICRC-3 log, so a capital books what
its account holds beyond its books (api.sweeps.held_beyond_books), and a quarter never sends again a transfer that had
no answer (api.sweeps.attempt).
"""
from ic.principal import Principal

from mock_ledger import candid_nat, candid_ok_nat, leb, name, section, vec

TRANSFER, BALANCE, OWNER, OWNER_BALANCE = 0, 1, 2, 3  # the slots
SLOT = 1024  # slot k is at (k + 1) * SLOT: its length (an i32), then its bytes
SCRATCH_CALLER, COUNT, SCRATCH_ARG = 8192, 12288, 16384


def sleb(n):
    """``n`` as a signed LEB128 number: what ``i32.const`` takes."""
    out = bytearray()
    while True:
        low, n = n & 0x7F, n >> 7
        if (n == 0 and not low & 0x40) or (n == -1 and low & 0x40):
            out.append(low)
            return bytes(out)
        out.append(low | 0x80)


def const(n):
    return b"\x41" + sleb(n)


def call(index):
    return b"\x10" + leb(index)


GET, SET = b"\x20", b"\x21"  # local.get, local.set
LOAD, LOAD8, STORE = b"\x28\x02\x00", b"\x2d\x00\x00", b"\x36\x02\x00"
ADD, SUB, MUL, NE, GE_U = b"\x6a", b"\x6b", b"\x6c", b"\x47", b"\x4f"
IF, BLOCK, LOOP, END, BR, BR_IF, RETURN = b"\x04\x40", b"\x02\x40", b"\x03\x40", b"\x0b", b"\x0c", b"\x0d", b"\x0f"
# imports: 0 msg_reply_data_append, 1 msg_reply, 2 msg_arg_data_size, 3 msg_arg_data_copy, 4 msg_caller_size,
# 5 msg_caller_copy; then 6 balance_of, 7 transfer, 8 mock_set, 9 reply_slot, 10 transfers
REPLY_SLOT = 9


def body(locals_i32, code):
    func = (vec([leb(locals_i32) + b"\x7f"]) if locals_i32 else vec([])) + code + END
    return leb(len(func)) + func


def reply_slot():
    """(slot) -> (): reply with what the slot holds."""
    base = GET + b"\x00" + const(1) + ADD + const(SLOT) + MUL + SET + b"\x01"
    return body(1, base + GET + b"\x01" + const(4) + ADD + GET + b"\x01" + LOAD + call(0) + call(1))


def balance_of():
    """The owner's balance to the owner, the one of everyone else to anyone else."""
    owner = (OWNER + 1) * SLOT
    code = (call(4) + SET + b"\x00"
            + const(SCRATCH_CALLER) + const(0) + GET + b"\x00" + call(5)
            + GET + b"\x00" + const(owner) + LOAD + NE + IF + const(BALANCE) + call(REPLY_SLOT) + RETURN + END
            + const(0) + SET + b"\x01"
            + BLOCK + LOOP
            + GET + b"\x01" + GET + b"\x00" + GE_U + BR_IF + b"\x01"
            + GET + b"\x01" + const(SCRATCH_CALLER) + ADD + LOAD8
            + GET + b"\x01" + const(owner + 4) + ADD + LOAD8
            + NE + IF + const(BALANCE) + call(REPLY_SLOT) + RETURN + END
            + GET + b"\x01" + const(1) + ADD + SET + b"\x01"
            + BR + b"\x00" + END + END
            + const(OWNER_BALANCE) + call(REPLY_SLOT))
    return body(2, code)


def transfer():
    """Counts the transfer, then answers it."""
    return body(0, const(COUNT) + const(COUNT) + LOAD + const(1) + ADD + STORE + const(TRANSFER) + call(REPLY_SLOT))


def transfers():
    return body(0, const(COUNT) + const(4) + call(0) + call(1))


def mock_set():
    """Slot ``arg[0]`` holds ``arg[1:]``; replies with Candid's empty answer, the data segment's first six bytes."""
    code = (call(2) + SET + b"\x00"
            + const(SCRATCH_ARG) + const(0) + const(1) + call(3)
            + const(SCRATCH_ARG) + LOAD8 + const(1) + ADD + const(SLOT) + MUL + SET + b"\x01"
            + GET + b"\x01" + GET + b"\x00" + const(1) + SUB + STORE
            + GET + b"\x01" + const(4) + ADD + const(1) + GET + b"\x00" + const(1) + SUB + call(3)
            + const(0) + const(6) + call(0) + call(1))
    return body(2, code)


def wasm():
    i32 = b"\x7f"
    types = [b"\x60" + vec([i32, i32]) + vec([]), b"\x60" + vec([]) + vec([]), b"\x60" + vec([]) + vec([i32]),
             b"\x60" + vec([i32, i32, i32]) + vec([]), b"\x60" + vec([i32]) + vec([])]
    imports = [(n, t) for n, t in (("msg_reply_data_append", 0), ("msg_reply", 1), ("msg_arg_data_size", 2),
                                   ("msg_arg_data_copy", 3), ("msg_caller_size", 2), ("msg_caller_copy", 3))]
    return b"\x00asm\x01\x00\x00\x00" + b"".join([
        section(1, vec(types)),
        section(2, vec([name("ic0") + name(n) + b"\x00" + leb(t) for n, t in imports])),
        section(3, vec([leb(1), leb(1), leb(1), leb(4), leb(1)])),
        section(5, vec([b"\x00\x01"])),
        section(7, vec([name("canister_query icrc1_balance_of") + b"\x00" + leb(6),
                        name("canister_update icrc1_transfer") + b"\x00" + leb(7),
                        name("canister_update mock_set") + b"\x00" + leb(8),
                        name("canister_query mock_transfers") + b"\x00" + leb(10)])),
        section(10, vec([balance_of(), transfer(), mock_set(), reply_slot(), transfers()])),
        section(11, vec([b"\x00" + const(0) + END + vec([b"DIDL\x00\x00"[i:i + 1] for i in range(6)])])),
    ])


class ScriptedLedger:
    """The ledger canister on ``pic``, answering a transfer with block 1 and every balance with ``balance`` until told
    otherwise."""

    def __init__(self, pic, controller, balance):
        self.pic, self.controller = pic, controller
        canister = pic.create_canister()
        pic.add_cycles(canister, 10**12)
        pic.install_code(canister, wasm(), [])
        self.canister, self.id = canister, canister.to_str()
        self.answers(candid_ok_nat(1))
        self._set(BALANCE, candid_nat(balance))

    def _set(self, slot, data):
        assert len(data) < SLOT - 4
        self.pic.set_sender(Principal.from_str(self.controller))
        self.pic.update_call(self.canister, "mock_set", bytes([slot]) + data)

    def answers(self, transfer_reply):
        """What it answers every transfer with from now on: Candid, as mock_ledger's answers."""
        self._set(TRANSFER, transfer_reply)

    def transfers(self):
        """How many transfers it was asked for: a stopped ledger is asked nothing."""
        self.pic.set_sender(Principal.from_str(self.controller))
        return int.from_bytes(bytes(self.pic.query_call(self.canister, "mock_transfers", b"")), "little")

    def shows(self, owner, balance):
        """The balance it shows ``owner`` (a principal), whoever else asks seeing the one it was given."""
        self._set(OWNER, Principal.from_str(owner).bytes)
        self._set(OWNER_BALANCE, candid_nat(balance))
