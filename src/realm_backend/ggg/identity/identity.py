from ic_python_db import Integer, ManyToOne, String

from core.db import Row


class Identity(Row):
    __alias__ = "id"
    id = String()
    human = ManyToOne("Human", "identities")
    kind = String(default="")
    category = String(default="")  # a subdivision of the kind, such as a long-term residence permit
    issuer = String(default="")
    ref = String(default="")
    status = String(default="pending")  # pending | verified | rejected
    verified_at = Integer(default=0)
    expires_at = Integer(default=0)
    # The identifier a verifier the realm trusts gives for the person here (a passport's nullifier, hex): one person's
    # among that issuer's verified identities (core.verifiers). Empty for a proof a person reviewed.
    subject = String(default="")
    # "<verifier canister>:<request number>": the request the realm made at a verifier it trusts for this identity
    # (core.verifiers.ask). The verifier's answer counts for this identity only if it answers that request.
    request = String(default="")


class VerifierRequest(Row):
    """On a capital: a request it made at a verifier for one of its quarters (core.verifiers). The capital is the realm's
    one requester, so that a person has one identifier in the whole realm; only the quarter it made the request for
    reads the answer, and the identity is the quarter's. No person, no answer: which quarter asked, nothing more."""
    __alias__ = "id"
    id = String()  # "<verifier canister>:<request number>"
    quarter = String(default="")
    issuer = String(default="")
    made_at = Integer(default=0)
