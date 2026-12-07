import hashlib
import secrets

from psycopg.types.json import Jsonb

APPROVAL_HOURS = 48


def _orch():
    from app.services import orchestrator as orch
    return orch


def _request_approval(
    ticket_id,
    charge,
    amount_cents,
    use_case,
    rule,
    reason,
    is_dup,
    also,
    action_type="refund",
    mode=None,
    *,
    customer_id: int | None = None,
    customer_ref: str | None = None,
    requested_amount_cents: int | None = None,
    customer_reason: str | None = None,
) -> dict:
    """Generates approval with per-approver unique tokens, links duplicate-ticket requests to the existing
    pending approval, resolves approvers dynamically, and sends emails outside the DB connection."""
    orch = _orch()
    charge_id = charge.charge_id if charge else None
    if action_type == "refund" and (not charge_id or not isinstance(amount_cents, int) or amount_cents <= 0):
        with orch.pool.connection() as conn:
            orch._log(
                conn,
                ticket_id,
                "approval_error",
                "system",
                {
                    "error": "Cannot create refund approval without a valid verified Stripe charge and positive amount",
                    "charge_id": charge_id,
                    "amount_cents": amount_cents,
                },
            )
        return orch._end(
            ticket_id,
            f"I couldn't verify an eligible Stripe payment for this refund request, so I've handed ticket #{ticket_id} over to our support team to check directly.",
            "needs_human",
            use_case=use_case,
            handoff_reason="Missing verified Stripe charge or positive refund amount for approval",
        )

    evidence = {"charge_id": charge_id, "amount_cents": amount_cents, "rule": rule, "reason": reason, "conversation_id": ticket_id}
    if customer_id is not None:
        evidence["customer_id"] = customer_id
    if customer_ref is not None:
        evidence["customer_ref"] = customer_ref
    if isinstance(requested_amount_cents, int) and requested_amount_cents > 0:
        evidence["requested_amount_cents"] = requested_amount_cents
    if customer_reason:
        evidence["customer_reason"] = str(customer_reason)[:300]
    if charge is not None:
        orig_amt = getattr(charge, "amount_cents", None)
        prev_ref = getattr(charge, "refunded_cents", None)
        if isinstance(orig_amt, int) and not isinstance(orig_amt, bool):
            evidence["original_charge_amount_cents"] = orig_amt
        if isinstance(prev_ref, int) and not isinstance(prev_ref, bool):
            evidence["previously_refunded_cents"] = prev_ref
    if mode:
        evidence["mode"] = mode

    if action_type == "cancel_subscription" and mode == "reactivate":
        suggestion = f"Reactivate subscription (remove scheduled cancellation, {rule}): {reason}"
    elif action_type == "cancel_subscription":
        suggestion = f"Cancel subscription ({rule}): {reason}"
    else:
        suggestion = f"Refund {orch.replies.money(amount_cents)} ({rule}): {reason}"

    email_jobs: list[dict] = []
    with orch.pool.connection() as conn:
        stg = conn.execute("select approver_emails from settings where id=1").fetchone()
        approver_emails: list[str] = []
        if stg and stg.get("approver_emails"):
            approver_emails = [e.strip() for e in stg["approver_emails"] if e and e.strip()]

        if not approver_emails:
            approvers = conn.execute(
                "select email from staff_users where role = 'approver' order by id asc"
            ).fetchall()
            approver_emails = [a["email"].strip() for a in approvers if a.get("email")]

        if not approver_emails:
            admins = conn.execute(
                "select email from staff_users where role = 'admin' order by id asc"
            ).fetchall()
            approver_emails = [a["email"].strip() for a in admins if a.get("email")]

        if not approver_emails:
            orch._log(conn, ticket_id, "approval_error", "system",
                      {"error": "No approver or admin accounts configured in system"})
            return orch._end(
                ticket_id,
                "Your request requires supervisor approval, but no active approvers are currently configured in SupportPilot. I have transferred this ticket to our senior operations team to assist you directly.",
                "needs_human",
                use_case=use_case,
                handoff_reason="No approvers configured in system",
            )

        primary_approver = approver_emails[0]
        evidence["approver_emails"] = approver_emails
        evidence["approver_email"] = primary_approver
        evidence["linked_ticket_ids"] = [ticket_id]

        # Random non-shared placeholder hash on approvals row; real per-approver tokens live in approval_tokens
        placeholder_hash = hashlib.sha256(secrets.token_bytes(32)).hexdigest()

        if charge_id:
            conn.execute(
                "update approvals set status = 'expired' "
                "where stripe_charge_id = %s and action_type = %s and status = 'pending' and expires_at < now()",
                (charge_id, action_type),
            )

        row = conn.execute(
            "insert into approvals (ticket_id, action_type, stripe_charge_id, amount_cents, evidence, "
            "ai_suggestion, token_hash, approver_email, expires_at) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, now() + make_interval(hours => %s)) "
            "on conflict (stripe_charge_id, action_type) "
            "where status='pending' and stripe_charge_id is not null do nothing returning id",
            (ticket_id, action_type, charge_id, amount_cents, Jsonb(evidence),
             suggestion, placeholder_hash, primary_approver, APPROVAL_HOURS),
        ).fetchone()
        is_new = row is not None
        if not is_new:
            row = conn.execute(
                "select id, evidence from approvals where stripe_charge_id=%s and action_type=%s and status='pending'",
                (charge_id, action_type),
            ).fetchone()
            existing_ev = dict(row.get("evidence") or {})
            linked = list(existing_ev.get("linked_ticket_ids") or [])
            if ticket_id not in linked:
                linked.append(ticket_id)
            existing_ev["linked_ticket_ids"] = linked
            conn.execute(
                "update approvals set approver_email = coalesce(approver_email, %s), evidence = %s where id = %s",
                (primary_approver, Jsonb(existing_ev), row["id"]),
            )

        approval_id = row["id"]

        # Create a distinct token per approver so we always know exactly who decided and forwarded emails aren't misattributed
        per_approver_tokens: list[tuple[str, str]] = []
        for target_email in approver_emails:
            raw_tok = secrets.token_urlsafe(32)
            tok_hash = hashlib.sha256(raw_tok.encode()).hexdigest()
            conn.execute(
                "insert into approval_tokens (approval_id, approver_email, token_hash) values (%s, %s, %s)",
                (approval_id, target_email, tok_hash),
            )
            per_approver_tokens.append((target_email, raw_tok))

        orch._log(conn, ticket_id, "approval_requested", "ai",
                  {"approval_id": approval_id, "new": is_new, "action_type": action_type, **evidence})

        if action_type == "cancel_subscription" and mode == "reactivate":
            action_label = "Subscription Reactivation"
        elif action_type == "cancel_subscription":
            action_label = "Cancellation"
        else:
            action_label = f"Refund {orch.replies.money(amount_cents)}"
        for target_email, raw_tok in per_approver_tokens:
            approval_link = f"{orch.settings.frontend_url}/approve?token={raw_tok}"
            email_jobs.append({
                "dedupe_key": f"approval_req:{approval_id}:{ticket_id}:{target_email}",
                "to_email": target_email,
                "subject": f"Approval Required: {action_label} for Ticket #{ticket_id}",
                "text": (
                    f"Hello {target_email},\n\nSupportPilot requested approval for {action_label}.\n"
                    f"Rule: {rule}\nReason: {reason}\n\n"
                    f"Click your personal link to review and decide in SupportPilot:\n{approval_link}\n\n"
                    f"This link is unique to your account and expires in 48 hours.\n\nSupportPilot Automated Operations"
                ),
                "ticket_id": ticket_id,
            })

        if action_type == "cancel_subscription":
            text = orch.replies.cancellation_needs_approval(amount_cents, ticket_id, mode=mode) + also
        else:
            text = orch.replies.needs_approval(amount_cents, ticket_id, is_dup) + also
        out = orch._end(
            ticket_id,
            text,
            "waiting_for_approval",
            use_case=use_case,
            conn=conn,
            defer_email_jobs=email_jobs,
        )

    for job in email_jobs:
        orch.emailer.send_once(orch.pool, **job)

    return out
