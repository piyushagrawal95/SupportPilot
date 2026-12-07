"""Customer-facing reply builders"""
from datetime import datetime, timezone


def money(cents: int) -> str:
    """Formats integer cents as dollars (e.g. 2000 -> '$20.00') without floating-point math."""
    return f"${cents // 100}.{cents % 100:02d}"


def format_utc_date(ts: int | None) -> str | None:
    """Formats a Unix timestamp as a UTC date string like '2 Jan 2027'."""
    if ts is None:
        return None
    dt = datetime.fromtimestamp(int(ts), tz=timezone.utc)
    return f"{dt.day} {dt.strftime('%b %Y')}"


# --- Action confirmed by Stripe (used only after Stripe verification) ---
def refund_done(amount_cents:int,is_duplicate:bool):
    if is_duplicate:
        return (f"We found a duplicate charge of {money(amount_cents)}   and have refunded it. It will reach your card in a few days")
    return (f"Your refund of {money(amount_cents)} has been issued. It will reach your card in few days")

def refund_already_done(amount_cents:int) -> str:
    return (f"That payment was already refunded ({money(amount_cents)}), so there is nothing more to do. It will reach your card in few days")

def needs_approval(amount_cents: int, ticket_id: int, is_duplicate: bool) -> str:
    start = (f"I've confirmed the duplicate charge of {money(amount_cents)}."
             if is_duplicate else
             f"Your request qualifies for a refund of {money(amount_cents)}.")
    return (f"{start} Our team needs to approve it before I can send it. "
            f"Your ticket number is #{ticket_id}. You'll get an update here and by email, "
            "usually within a few hours.")

def cancellation_needs_approval(amount_cents: int, ticket_id: int, mode: str | None = None) -> str:
    if mode == "reactivate":
        return (f"Your request to remove the scheduled cancellation and keep your subscription active "
                f"requires approval from our team. Your ticket number is #{ticket_id}. "
                "You'll get an update here and by email, usually within a few hours.")
    if amount_cents > 0:
        return (f"Your request to cancel immediately with a prorated refund of {money(amount_cents)} "
                f"requires approval from our team. Your ticket number is #{ticket_id}. "
                "You'll get an update here and by email, usually within a few hours.")
    return (f"Your subscription cancellation request has been received and requires approval from our team. "
            f"Your ticket number is #{ticket_id}. You'll get an update here and by email, "
            "usually within a few hours.")


def cancellation_reply_from_state(
    sub_state: dict | None,
    *,
    mode: str,
    amount_cents: int = 0,
    just_executed: bool = True,
    wants_immediate_denied_old_charge: bool = False,
    wants_immediate_requested: bool = False,
    approved_by_team: bool = False,
    ticket_id: int | None = None,
) -> tuple[str, str, str | None, str | None]:
    """Builds the cancellation reply strictly from the verified Stripe subscription state.
    Returns (reply_text, ticket_status, resolved_by, handoff_reason)."""
    st = (sub_state or {}).get("status")
    cap_end = bool((sub_state or {}).get("cancel_at_period_end", False))

    if st in ("active", "trialing", "past_due") and cap_end:
        date_str = format_utc_date((sub_state or {}).get("period_end_ts"))
        on_date = f" on {date_str}" if date_str else " at the end of your current billing period"
        if wants_immediate_denied_old_charge:
            text = (
                "You asked to cancel immediately; because your latest payment is older than 30 days, "
                "an immediate refund and immediate cancellation cannot be issued. "
                f"However, your subscription is scheduled to cancel{on_date}, and you keep access until then with no further charges."
            )
        elif wants_immediate_requested:
            text = (
                "You asked to cancel immediately; because no unused billing period remains to refund, "
                f"your subscription is scheduled to cancel{on_date}, and you keep access until then with no further charges."
            )
        elif approved_by_team:
            text = (
                f"Your subscription cancellation has been approved by our team and is scheduled to cancel{on_date}, "
                "and you keep access until then."
            )
        else:
            text = f"Your subscription is scheduled to cancel{on_date}, and you keep access until then."
        return text, "resolved_by_ai", ("ai_after_approval" if approved_by_team else "ai"), None

    if st == "canceled":
        date_str = format_utc_date((sub_state or {}).get("canceled_at_ts"))
        if mode == "immediate" and just_executed:
            date_note = f" (effective {date_str})" if date_str else ""
            if amount_cents > 0:
                refund_note = f", and a refund of {money(amount_cents)} for the unused portion has been issued"
            else:
                refund_note = " with $0.00 additional refund because your payment was already refunded"
            prefix = (
                "You asked to cancel immediately; your subscription cancellation has been approved by our team and completed"
                if approved_by_team
                else "You asked to cancel immediately; your subscription has been cancelled immediately"
            )
            return f"{prefix}{date_note}{refund_note}.", "resolved_by_ai", ("ai_after_approval" if approved_by_team else "ai"), None

        date_note = f" on {date_str}" if date_str else ""
        return (
            f"Your subscription is already cancelled{date_note}, so no scheduled cancellation is needed.",
            "resolved_by_ai",
            ("ai_after_approval" if approved_by_team else "ai"),
            None,
        )

    target = f"ticket #{ticket_id}" if ticket_id is not None else "this"

    if st in ("active", "trialing", "past_due"):
        return (
            f"I couldn't confirm the cancellation in Stripe, so I've handed {target} over to our support team to complete it for you.",
            "needs_human",
            None,
            "stripe did not confirm scheduled cancellation",
        )

    return (
        f"I couldn't find an active cancelable subscription on your account, so I've handed {target} over to our support team to check your billing directly.",
        "needs_human",
        None,
        "no cancelable subscription confirmed in Stripe",
    )


def reactivation_confirm_prompt(sub_state: dict | None, ticket_id: int | None = None) -> tuple[str, str, str | None, str | None]:
    """Builds the pre-confirmation prompt strictly from live Stripe subscription state (without mutating Stripe)."""
    st = (sub_state or {}).get("status")
    cap_end = bool((sub_state or {}).get("cancel_at_period_end", False))

    if st in ("active", "trialing", "past_due") and cap_end:
        date_str = format_utc_date((sub_state or {}).get("period_end_ts"))
        on_date = f" on {date_str}" if date_str else " at the end of your current billing period"
        text = (
            f"Your CloudNotes Pro subscription is currently scheduled to cancel{on_date}. "
            f"If you'd like to keep your subscription active, it will continue uninterrupted and renew at $20.00/month{on_date}. "
            "Please confirm if you'd like me to remove the scheduled cancellation."
        )
        return text, "open", None, None

    if st in ("active", "trialing", "past_due"):
        date_str = format_utc_date((sub_state or {}).get("period_end_ts"))
        renew_note = f" (next renewal on {date_str})" if date_str else ""
        return (
            f"Your subscription is already active{renew_note} and is not scheduled to cancel, so no changes are needed.",
            "resolved_by_ai",
            "ai",
            None,
        )

    if st == "canceled":
        date_str = format_utc_date((sub_state or {}).get("canceled_at_ts"))
        date_note = f" on {date_str}" if date_str else ""
        return (
            f"Your subscription is already canceled{date_note}, so a scheduled cancellation cannot be removed. "
            "Please start a new subscription from your billing settings if you'd like to resubscribe.",
            "resolved_by_ai",
            "ai",
            None,
        )

    target = f"ticket #{ticket_id}" if ticket_id is not None else "this"
    return (
        f"I couldn't find an active subscription on your account, so I've handed {target} over to our support team to check your billing directly.",
        "needs_human",
        None,
        "no subscription confirmed in Stripe",
    )


def reactivation_reply_from_state(
    sub_state: dict | None,
    *,
    just_executed: bool = True,
    approved_by_team: bool = False,
    ticket_id: int | None = None,
) -> tuple[str, str, str | None, str | None]:
    """Builds the reactivation reply strictly from verified Stripe subscription state.
    Never claims success unless Stripe confirms cancel_at_period_end is False and subscription is active."""
    st = (sub_state or {}).get("status")
    cap_end = bool((sub_state or {}).get("cancel_at_period_end", False))

    if st in ("active", "trialing", "past_due") and not cap_end:
        date_str = format_utc_date((sub_state or {}).get("period_end_ts"))
        renew_note = f" Your next billing cycle will continue on {date_str} at $20.00/month." if date_str else ""
        if just_executed:
            prefix = (
                "Your request has been approved by our team, the scheduled cancellation has been removed, and your CloudNotes Pro subscription remains active."
                if approved_by_team
                else "The scheduled cancellation has been removed, and your CloudNotes Pro subscription remains active."
            )
            return (
                f"{prefix}{renew_note}",
                "resolved_by_ai",
                ("ai_after_approval" if approved_by_team else "ai"),
                None,
            )
        return (
            f"Your subscription is already active and is not scheduled to cancel.{renew_note}",
            "resolved_by_ai",
            ("ai_after_approval" if approved_by_team else "ai"),
            None,
        )

    if st == "canceled":
        date_str = format_utc_date((sub_state or {}).get("canceled_at_ts"))
        date_note = f" on {date_str}" if date_str else ""
        return (
            f"Your subscription is already canceled{date_note} in Stripe and cannot be reactivated by removing a scheduled cancellation. "
            "Please start a new subscription from your billing settings if you'd like to resubscribe.",
            "resolved_by_ai",
            ("ai_after_approval" if approved_by_team else "ai"),
            None,
        )

    target = f"ticket #{ticket_id}" if ticket_id is not None else "this"
    return (
        f"I couldn't confirm removal of the scheduled cancellation in Stripe, so I've handed {target} over to our support team to assist you.",
        "needs_human",
        None,
        "stripe did not confirm removal of scheduled cancellation",
    )

#Policy ne mana kia
_DECLINE_TEXT = {
    "ALREADY_REFUNDED": "That payment has already been fully refunded.",
    "REFUND_WINDOW_EXPIRED": "That payment is more than 30 days old, and refunds are only possible within 30 days.",
    "NO_UNUSED_PORTION": "There is no unused part of that billing period left to refund.",
    "DUPLICATE_WINDOW_EXPIRED": "Duplicate charges have to be reported within 60 days, and this one is older.",
    "EXCEEDS_CHARGE_AMOUNT": "The requested refund amount is higher than the remaining refundable amount on your payment.",
}

def declined(rule: str, ticket_id: int, detail: str | None = None) -> str:
    why = detail if (rule == "EXCEEDS_CHARGE_AMOUNT" and detail) else _DECLINE_TEXT.get(rule, "That request doesn't meet our refund policy.")
    if rule == "EXCEEDS_CHARGE_AMOUNT" and detail:
        return (f"I can't process that full amount because {why}. "
                f"Your ticket number is #{ticket_id} if you'd like to request a refund within the eligible amount or have our team review it.")
    return (f"I'm sorry, I can't refund this. {why} "
            f"Your ticket number is #{ticket_id} if you'd like a person to take another look.")

# No matching records found in Stripe
def no_duplicate_found() -> str:
    return ("I checked your payments and I can't see a duplicate charge on your account. "
            "If you can tell me the date and amount you're looking at, I'll check again.")


def no_payments_found() -> str:
    return "I can't find any payments on your account yet, so there is nothing for me to refund."


def not_linked() -> str:
    return ("I can't find a billing account for you yet. "
            "Once you've subscribed, I'll be able to look at your payments.")

# ---------- Hand-off and non-automated flows ----------

def handoff(ticket_id: int) -> str:
    return ("I'm passing this to our team so a person can help you. "
            f"I've saved our conversation as ticket #{ticket_id}, and someone will email you within a few hours. "
            "You won't need to explain it again.")


def always_human(kind: str, ticket_id: int) -> str:
    """Account deletion / payment-details changes / refund to another card: only a person may do these."""
    what = {
        "account_deletion": "Deleting an account",
        "payment_details_change": "Changing payment details, or sending a refund anywhere except the original card,",
    }.get(kind, "This kind of request")
    return (f"{what} is always handled by a person on our team, never automatically. "
            f"I've saved our conversation as ticket #{ticket_id}, and someone will email you within a few hours. "
            "You won't need to explain it again.")


def not_automatic_yet(ticket_id: int) -> str:
    return (f"I can't do this one on my own, so I've passed it to our team as ticket #{ticket_id}. "
            "Someone will email you within a few hours.")


def ask_question(question:str|None, customer_text:str="")->str:
    if question:
        return question
    return ("Could you tell me a little more about what you need? For example a duplicate charge,a refund, cancelling your plan or a question about pricing")



def held(ticket_status: str, ticket_id: int) -> str:
    """Ticket is already held by staff; report honest status without re-running automation."""
    text = {
        "waiting_for_approval": "Your request is still waiting for approval from our team.",
        "waiting_for_agent": "We're connecting you to a person from our team.",
        "needs_human": "A person from our team is looking at this.",
    }.get(ticket_status, "Our team is handling this.")
    return f"{text} Your ticket number is #{ticket_id}. I'll update you here and by email."


def system_error(ticket_id: int) -> str:
    return (f"Something went wrong on our side. I've saved your request as ticket #{ticket_id} "
            "and our team will check it and follow up by email.")


def action_failed(ticket_id: int) -> str:
    return ("I couldn't confirm that refund, so I can't tell you it's done. "
            f"I've passed it to our team as ticket #{ticket_id}. They will check it and email you.")


def also_mentioned(intent_label: str) -> str:
    """Follow-up note when a message requested two actions and the secondary action remains."""
    return (f" Once this is done, send me another message about the {intent_label} "
            "and I'll look at it next.")