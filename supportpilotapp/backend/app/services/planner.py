"""Planner: decides how to handle a customer message.

Pure logic (no DB, Stripe, or LLM calls) so it is easy to test deterministically:
- route(): routes a parsed message to handoff / ask / unsupported / handle / answer
- plan_refund(): selects the relevant Stripe charge and delegates the decision to policy.py
"""
from dataclasses import dataclass
from datetime import datetime

from app.domain.decisions import Decision
from app.domain.duplicates import find_duplicates
from app.domain.facts import ChargeFacts, CustomerHistory, Limits
from app.domain.policy import decide_cancellation, decide_duplicate_refund, decide_reactivation, decide_refund_request
from app.services.understand import Understanding

# When a message has multiple intents, handle them in this priority order
PRIORITY = ["duplicate_charge", "refund_request", "reactivate_subscription", "cancel_subscription", "failed_payment_help"]

# Allowed values for tickets.use_case
USE_CASE = {
    "duplicate_charge": "duplicate_charge",
    "refund_request": "refund",
    "cancel_subscription": "cancellation",
    "reactivate_subscription": "cancellation",
    "failed_payment_help": "failed_payment",
}

# Customer-facing intent label ("send me another message about the ...")
LABEL = {
    "duplicate_charge": "duplicate charge",
    "refund_request": "refund",
    "cancel_subscription": "cancellation",
    "reactivate_subscription": "subscription reactivation",
    "failed_payment_help": "failed payment",
}

SUPPORTED = ("duplicate_charge", "refund_request", "cancel_subscription", "reactivate_subscription")   # Bug 13 fix: cancellation is supported



@dataclass(frozen=True)
class Route:
    kind: str                      # handoff | ask | unsupported | handle | answer
    intent: str | None = None
    use_case: str | None = None
    reason: str = ""               # handoff reason (shown to staff on the ticket)
    question: str | None = None    # clarifying question to ask the customer
    also: str | None = None        # secondary request label when a message asks for two things


def route(u: Understanding, prior_unclear: int) -> Route:
    """Chooses the routing outcome from parsed signals (human request, upset customer,
    legal/bank mention, LLM outage, or unclear after two attempts)."""
    if getattr(u, "llm_unavailable", False):
        return Route("handoff", reason="AI service temporarily unavailable")
    if u.asks_for_human:
        return Route("handoff", reason="customer asked for a person")
    if u.very_upset:
        return Route("handoff", reason="customer is very upset")
    if u.mentions_legal_or_bank:
        return Route("handoff", reason="customer mentioned legal action, their bank or a chargeback")
    if getattr(u, "asks_about_other_account", False):
        return Route("refuse_other_account", reason="customer asked about another person's or email's account")
    if not any(i in PRIORITY for i in u.intents) and (
        "general_question" in u.intents or "chitchat" in u.intents
    ):
        return Route("answer")

    known = [i for i in PRIORITY if i in u.intents]
    if not known:
        # First unclear attempt -> ask a clarifying question; second unclear attempt -> hand off to human.
        if prior_unclear >= 1:
            return Route("handoff", reason="AI could not work out the request after two tries")
        return Route("ask", question=u.question_for_customer)

    main = known[0]
    also = LABEL[known[1]] if len(known) > 1 else None
    kind = "handle" if main in SUPPORTED else "unsupported"
    return Route(kind, intent=main, use_case=USE_CASE[main], also=also)


@dataclass(frozen=True)
class Plan:
    kind: str                          # decide | no_payments | no_duplicate
    charge: ChargeFacts | None = None
    decision: Decision | None = None
    extra_duplicates: int = 0


def plan_refund(intent: str, charges: list[ChargeFacts], history: CustomerHistory,
                limits: Limits, now: datetime, wants_immediate: bool = False,
                target_period: str = "latest", requested_amount_cents: int | None = None) -> Plan:
    """Selects the applicable Stripe charge (newest-first from fetch_charge_facts) and applies policy.py."""
    if intent == "reactivate_subscription":
        return Plan("decide", None, decide_reactivation(limits))

    if not charges:
        return Plan("no_payments")

    if intent == "duplicate_charge":
        dups = find_duplicates(charges)
        if not dups:
            return Plan("no_duplicate")
        charge = dups[0]                      # oldest duplicate first
        return Plan("decide", charge, decide_duplicate_refund(charge, history, limits, now), extra_duplicates=max(0, len(dups) - 1))

    if intent == "refund_request":
        if target_period == "previous" and len(charges) > 1:
            charge = charges[1]               # previous month / prior charge
        else:
            charge = charges[0]               # latest charge
        return Plan(
            "decide",
            charge,
            decide_refund_request(charge, history, limits, now, requested_amount_cents=requested_amount_cents),
        )

    if intent == "cancel_subscription":
        charge = charges[0]
        return Plan("decide", charge, decide_cancellation(charge, wants_immediate, history, limits, now))

    raise ValueError(f"planner does not handle intent: {intent}")
