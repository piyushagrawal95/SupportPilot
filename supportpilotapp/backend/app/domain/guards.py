"""Text-level guards that do NOT depend on the LLM.

Policy says: disputes, account deletion and changes to payment details are ALWAYS a human,
never automatic. The refund can also never go to a different card (a refund always goes back
to the original charge). The LLM may misread a tricky message, so these checks run in plain
code BEFORE the LLM is asked anything.

Pure Python on purpose (no DB, no Stripe, no pydantic), so it is trivial to unit test.
"""
import re

# kind -> compiled regex. Patterns are deliberately narrow: a verb and the object must sit close
# together, so "please refund the other charge on my card" is NOT treated as "change my card".
_ACCOUNT_DELETION = re.compile(
    r"\b(?:delete|deactivate|close|erase|remove|terminate|destroy|wipe)\b\s+"
    r"(?:\w+\s+){0,3}?"
    r"(?:account|profile|personal\s+(?:data|information|info)|all\s+my\s+data|my\s+data)\b"
    r"|\bright\s+to\s+be\s+forgotten\b|\bgdpr\b",
    re.IGNORECASE,
)

_PAYMENT_NOUN = (
    r"(?:credit\s+card|debit\s+card|card|payment\s+(?:method|details|info|information)|"
    r"billing\s+(?:details|info|information|address)|bank\s+(?:account|details))"
)

_PAYMENT_CHANGE = re.compile(
    # change / update / replace ... my card or payment details
    r"\b(?:change|update|replace|switch|edit|modify|swap)\b\s+(?:\w+\s+){0,3}?" + _PAYMENT_NOUN + r"\b"
    # add / remove a card
    r"|\b(?:add|remove|delete)\b\s+(?:(?:a|an|my|the|new|another)\s+){0,2}"
    r"(?:credit\s+|debit\s+)?(?:card|payment\s+method|bank\s+account)\b",
    re.IGNORECASE,
)

# Asking for a LINK / portal to update the card yourself is the normal failed-payment flow
# (the customer updates their own card), not us changing payment details.
_SELF_SERVICE = re.compile(r"\b(?:link|portal|page|how\s+(?:do|can|to)\s+i|where\s+(?:do|can)\s+i)\b", re.IGNORECASE)

_REFUND_VERB = re.compile(r"\b(?:refund|send|return|credit|transfer|pay|put|move|route|redirect)\b", re.IGNORECASE)

# "... to a different card", "... to my other Visa", "... to my friend's account"
_OTHER_DESTINATION = re.compile(
    r"\b(?:to|onto|into|on)\s+(?:my\s+|a\s+|an\s+|the\s+)?"
    r"(?:different|another|other|new|second|someone\s+else'?s?|friend'?s?|brother'?s?|sister'?s?|colleague'?s?)\s+"
    r"(?:\w+\s+){0,2}?(?:card|account|bank|upi|paypal|wallet|visa|mastercard|amex)\b",
    re.IGNORECASE,
)

# refund via a non-card rail. Stripe refunds only go back to the original card.
_OTHER_RAIL = re.compile(
    r"\brefund\b[^.?!\n]{0,40}\b(?:paypal|upi|venmo|gift\s?card|crypto|bitcoin|wire\s+transfer|neft|imps|western\s+union)\b",
    re.IGNORECASE,
)

KIND_LABELS = {
    "account_deletion": "account deletion",
    "payment_details_change": "a change to payment details or refund destination",
}


def always_human_kind(text: str | None) -> str | None:
    """Returns 'account_deletion' | 'payment_details_change' | None.

    Matches the kinds accepted by app.domain.policy.decide_always_human."""
    if not text:
        return None
    t = text[:2000]
    if _ACCOUNT_DELETION.search(t):
        return "account_deletion"
    if _PAYMENT_CHANGE.search(t) and not _SELF_SERVICE.search(t):
        return "payment_details_change"
    if _REFUND_VERB.search(t) and _OTHER_DESTINATION.search(t):
        return "payment_details_change"
    if _OTHER_RAIL.search(t):
        return "payment_details_change"
    return None
