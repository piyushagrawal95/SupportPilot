"""Customer notification email copy; reuses the exact chat reply text so chat and email never diverge."""

HUMAN_STATUSES = ("waiting_for_approval", "needs_human", "waiting_for_agent")


def for_status(ticket_id: int, status: str, reply_text: str) -> tuple[str, str] | None:
    """Returns (subject, body) for email-worthy ticket statuses, or None if no email should be sent."""
    footer = f"\n\nTicket #{ticket_id}\nCloudNotes Support"
    if status == "resolved_by_ai":
        return (f"Update on your CloudNotes request #{ticket_id}", reply_text + footer)
    if status in HUMAN_STATUSES:
        return (f"We received your request #{ticket_id}", reply_text + footer)
    return None