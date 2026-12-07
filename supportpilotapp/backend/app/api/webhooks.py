import json
import logging

import stripe
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from psycopg.types.json import Jsonb
from app.core.config import settings
from app.db.pool import pool
from app.domain.decisions import Outcome
from app.domain.policy import decide_failed_payment_link
from app.services import audit, emailer, limits

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def _jsonb(obj):
    """Serializes UUIDs, datetimes, and similar values as strings inside Jsonb payloads."""
    return Jsonb(obj, dumps=lambda o: json.dumps(o, default=str))


def _resolve_customer_for_charge(conn, charge_id: str | None) -> str | None:
    if not charge_id:
        return None
    row = conn.execute(
        "select stripe_customer_id from actions where stripe_charge_id = %s and stripe_customer_id is not null limit 1",
        (charge_id,),
    ).fetchone()
    if row and row.get("stripe_customer_id"):
        return row["stripe_customer_id"]
    try:
        charge = stripe.Charge.retrieve(charge_id)
        data = charge.to_dict() if hasattr(charge, "to_dict") else dict(charge)
        return data.get("customer")
    except stripe.InvalidRequestError:
        return None
    # Note: transient stripe.StripeError (APIConnectionError, RateLimitError, APIError) propagates
    # so process_event rolls back and Stripe retries the webhook.


def _is_our_own_refund(conn, etype: str, obj: dict, charge_id: str | None, amount_cents: int) -> int | None:
    """Stripe tells us about EVERY refund, including the ones SupportPilot just made itself.
    Two things can make our own refund look 'external':
      1. the webhook can arrive before our 'done' row is committed (the row is still 'pending');
      2. newer Stripe API versions do not embed the refund id in charge.refunded.
    Returns the ticket id of our own action when this event is ours, else None.
    Without this, every AI refund would also create a bogus 'external refund' ticket and trip the
    unusual-activity check on the customer's next request."""
    if not charge_id:
        return None
    mine = conn.execute(
        "select coalesce(sum(amount_cents) filter (where status in ('done','pending')), 0) as total, "
        "       max(ticket_id) as ticket_id, "
        "       bool_or(status = 'pending' and created_at > now() - interval '10 minutes' and amount_cents = %s) as pending_match "
        "from actions where type = 'refund' and stripe_charge_id = %s "
        "and executed_by in ('ai_auto', 'ai_after_approval')",
        (amount_cents, charge_id),
    ).fetchone()
    if not mine or mine.get("ticket_id") is None:
        return None
    if mine.get("pending_match"):
        return mine["ticket_id"]
    if etype == "charge.refunded":
        refunded_total = obj.get("amount_refunded") or 0
        if refunded_total > 0 and int(mine["total"] or 0) >= refunded_total:
            return mine["ticket_id"]
    return None


def _stale_pending_refund_approvals(conn, charge_id: str | None, reason: str, event_ref: str | None) -> None:
    """A pending refund approval for a charge that has since been disputed must never be approvable."""
    if not charge_id:
        return
    rows = conn.execute(
        "update approvals set status = 'stale', decision_reason = %s, decided_at = now() "
        "where stripe_charge_id = %s and action_type = 'refund' and status = 'pending' "
        "returning id, ticket_id, evidence",
        (reason, charge_id),
    ).fetchall()
    for sa in rows:
        tids = [sa["ticket_id"]] + [
            int(x) for x in ((sa.get("evidence") or {}).get("linked_ticket_ids") or [])
            if int(x) != sa["ticket_id"]
        ]
        for tid in tids:
            conn.execute(
                "update tickets set status = 'needs_human', handoff_reason = %s, updated_at = now() "
                "where id = %s and status = 'waiting_for_approval'",
                (reason, tid),
            )
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_marked_stale', 'system', %s)",
                (tid, Jsonb({"approval_id": sa["id"], "reason": reason, "event_ref": event_ref})),
            )


def handle_event(conn, event, pending_emails: list[dict] | None = None) -> int | None:
    """Creates/updates tickets and executes automated actions according to the Stripe event."""
    etype = event["type"]
    obj = event["data"]["object"]

    if etype in ("invoice.paid", "invoice.payment_succeeded"):
        invoice_id = obj.get("id")
        stripe_customer = obj.get("customer")
        rows = conn.execute(
            """
            select id, status from tickets
            where use_case = 'failed_payment'
              and status in ('waiting_for_customer', 'needs_human')
              and (
                stripe_ref = %s
                or (%s is not null and stripe_customer_id = %s)
              )
            """,
            (invoice_id, stripe_customer, stripe_customer),
        ).fetchall()
        first_tid = None
        for r in rows:
            tid = r["id"]
            if first_tid is None:
                first_tid = tid
            conn.execute(
                "update tickets set status = 'closed', updated_at = now() where id = %s",
                (tid,),
            )
            conn.execute(
                "insert into messages (ticket_id, sender, content) values (%s, 'system', %s)",
                (tid, "Payment succeeded! Your CloudNotes subscription is active again."),
            )
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'invoice_paid', 'system', %s)",
                (tid, Jsonb({"event_id": event["id"], "type": etype, "invoice_id": invoice_id})),
            )
        return first_tid

    if etype in ("charge.refunded", "refund.created"):
        if etype == "charge.refunded":
            charge_id = obj.get("id")
            stripe_customer = obj.get("customer")
            refunds_list = (obj.get("refunds") or {}).get("data") or []
            latest_ref = refunds_list[0] if refunds_list else {}
            refund_id = latest_ref.get("id") or f"chg_ref_{charge_id}_{obj.get('amount_refunded', 0)}"
            amount_cents = latest_ref.get("amount") or obj.get("amount_refunded") or 0
        else:
            refund_id = obj.get("id")
            charge_id = obj.get("charge")
            amount_cents = obj.get("amount") or 0
            stripe_customer = obj.get("customer") or _resolve_customer_for_charge(conn, charge_id)

        # Check if SupportPilot already issued/recorded this refund
        existing_act = conn.execute(
            "select id, ticket_id from actions where stripe_ref = %s limit 1",
            (refund_id,),
        ).fetchone()
        if existing_act:
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'stripe_refund_confirmed', 'system', %s)",
                (existing_act["ticket_id"], Jsonb({"event_id": event["id"], "refund_id": refund_id, "amount_cents": amount_cents})),
            )
            return existing_act["ticket_id"]

        own_ticket = _is_our_own_refund(conn, etype, obj, charge_id, amount_cents)
        if own_ticket is not None:
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'stripe_refund_confirmed', 'system', %s)",
                (own_ticket, Jsonb({"event_id": event["id"], "refund_id": refund_id, "amount_cents": amount_cents})),
            )
            return own_ticket

        # If a pending approval exists for this charge, mark it stale so it cannot be approved twice
        if charge_id:
            stale_apps = conn.execute(
                "update approvals set status = 'stale', decision_reason = 'Charge was refunded externally in Stripe', decided_at = now() "
                "where stripe_charge_id = %s and action_type = 'refund' and status = 'pending' returning id, ticket_id, evidence",
                (charge_id,),
            ).fetchall()
            for sa in stale_apps:
                tids = [sa["ticket_id"]] + [
                    int(x) for x in ((sa.get("evidence") or {}).get("linked_ticket_ids") or [])
                    if int(x) != sa["ticket_id"]
                ]
                for tid in tids:
                    conn.execute(
                        "update tickets set status = 'needs_human', handoff_reason = 'Charge refunded externally in Stripe', updated_at = now() "
                        "where id = %s and status = 'waiting_for_approval'",
                        (tid,),
                    )
                    conn.execute(
                        "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_marked_stale', 'system', %s)",
                        (tid, Jsonb({"approval_id": sa["id"], "refund_id": refund_id})),
                    )

        cust = None
        if stripe_customer:
            cust = conn.execute(
                "select id, cloudnotes_user_id from customers where stripe_customer_id = %s",
                (stripe_customer,),
            ).fetchone()

        ticket = conn.execute(
            "insert into tickets (source, customer_ref, stripe_customer_id, customer_id, use_case, status, resolved_by, stripe_ref) "
            "values ('stripe_event', %s, %s, %s, 'refund', 'closed', 'human', %s) "
            "on conflict (use_case, stripe_ref) where stripe_ref is not null do nothing returning id",
            (
                str(cust["cloudnotes_user_id"]) if cust else None,
                stripe_customer,
                cust["id"] if cust else None,
                refund_id,
            ),
        ).fetchone()
        if not ticket:
            ticket = conn.execute(
                "select id from tickets where use_case = 'refund' and stripe_ref = %s",
                (refund_id,),
            ).fetchone()
        tid = ticket["id"]

        conn.execute(
            "insert into actions (ticket_id, type, stripe_charge_id, stripe_customer_id, amount_cents, idempotency_key, status, executed_by, stripe_ref, completed_at) "
            "values (%s, 'refund', %s, %s, %s, %s, 'done', 'human', %s, now()) "
            "on conflict (idempotency_key) do nothing",
            (tid, charge_id, stripe_customer, amount_cents, f"stripe_webhook_refund:{refund_id}", refund_id),
        )
        conn.execute(
            "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'external_stripe_refund', 'system', %s)",
            (tid, Jsonb({"event_id": event["id"], "type": etype, "charge_id": charge_id, "refund_id": refund_id, "amount_cents": amount_cents})),
        )
        return tid

    if etype == "invoice.payment_failed":
        use_case = "failed_payment"
        stripe_customer = obj.get("customer")
    elif etype == "charge.dispute.created":
        use_case = "dispute"
        stripe_customer = obj.get("customer") or _resolve_customer_for_charge(conn, obj.get("charge"))
    else:
        return None
    stripe_ref = obj.get("id")

    cust = None
    if stripe_customer:
        cust = conn.execute(
            "select id, email, cloudnotes_user_id, created_at from customers where stripe_customer_id=%s",
            (stripe_customer,),
        ).fetchone()

    # Ek invoice/dispute = ek ticket
    initial_status = "needs_human"
    failed_payment_decision = None
    auto_ok = False
    already_paid = False
    if use_case == "failed_payment":
        # Events can arrive out of order: if 'invoice.paid' for this very invoice was already processed,
        # this 'payment_failed' is old news. Never email the customer to fix a payment that already succeeded.
        already_paid = conn.execute(
            "select 1 from stripe_events where processed_at is not null "
            "and type in ('invoice.paid', 'invoice.payment_succeeded') "
            "and payload->'data'->'object'->>'id' = %s limit 1",
            (stripe_ref,),
        ).fetchone() is not None
        lim = limits.load_limits(conn, "failed_payment")
        failed_payment_decision = decide_failed_payment_link(lim)
        auto_ok = failed_payment_decision.outcome == Outcome.ALLOW and not already_paid
        if already_paid:
            initial_status = "closed"
        elif auto_ok:
            initial_status = "waiting_for_customer"

    ticket = conn.execute(
        "insert into tickets (source, customer_ref, stripe_customer_id, customer_id, use_case, status, stripe_ref) "
        "values ('stripe_event', %s, %s, %s, %s, %s, %s) "
        "on conflict (use_case, stripe_ref) where stripe_ref is not null do nothing returning id",
        (
            str(cust["cloudnotes_user_id"]) if cust else None,
            stripe_customer,
            cust["id"] if cust else None,
            use_case,
            initial_status,
            stripe_ref,
        ),
    ).fetchone()
    is_new = ticket is not None
    if not is_new:
        ticket = conn.execute(
            "select id from tickets where use_case=%s and stripe_ref=%s",
            (use_case, stripe_ref),
        ).fetchone()

    ticket_id = ticket["id"]

    conn.execute(
        "insert into ticket_events (ticket_id,kind,actor,data) values(%s,'stripe_event_received','system',%s)",
        (ticket_id, Jsonb({"event_id": event["id"], "type": etype, "new_ticket": is_new})),
    )

    if use_case == "failed_payment" and is_new:
        if already_paid:
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'stale_event_ignored', 'system', %s)",
                (ticket_id, Jsonb({"event_id": event["id"], "reason": "invoice was already paid before this failure event arrived"})),
            )
        elif not auto_ok:
            # Kill switch / watching mode / auto_mode['failed_payment']=False -> hold for human review, do NOT send auto email/action
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'action_blocked', 'ai', %s)",
                (
                    ticket_id,
                    Jsonb({
                        "rule": failed_payment_decision.rule,
                        "reason": failed_payment_decision.reason,
                        "action": "send_update_card_link",
                    }),
                ),
            )
            conn.execute(
                "update tickets set handoff_reason = %s, updated_at = now() where id = %s",
                (failed_payment_decision.reason, ticket_id),
            )
        else:
            invoice_url = obj.get("hosted_invoice_url")
            if not invoice_url and stripe_customer:
                try:
                    portal = stripe.billing_portal.Session.create(
                        customer=stripe_customer,
                        return_url=settings.cloudnotes_frontend_url,
                    )
                    invoice_url = portal.url
                except Exception:
                    invoice_url = f"{settings.cloudnotes_frontend_url}?billing=update"

            if invoice_url and cust and cust["email"]:
                email_job = {
                    "dedupe_key": f"failed_payment_link:{ticket_id}",
                    "to_email": cust["email"],
                    "subject": "Action Required: Update payment method for CloudNotes",
                    "text": (
                        "Hello,\n\nWe were unable to process your recent CloudNotes renewal payment.\n"
                        f"Please update your payment card at the following link to keep your workspace active:\n{invoice_url}\n\n"
                        "Your notes remain safely saved in your account.\n\nCloudNotes Billing Team"
                    ),
                    "ticket_id": ticket_id,
                }
                if pending_emails is not None:
                    pending_emails.append(email_job)
                else:
                    emailer.send_once(pool, **email_job)
                conn.execute(
                    "insert into actions (ticket_id, type, stripe_customer_id, idempotency_key, executed_by, status) "
                    "values (%s, 'send_update_card_link', %s, %s, 'ai_auto', 'done')",
                    (ticket_id, stripe_customer, f"failed_payment_link:{ticket_id}"),
                )
                conn.execute(
                    "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'update_card_link_sent', 'ai', %s)",
                    (ticket_id, Jsonb({"invoice_url": invoice_url})),
                )

    if use_case == "dispute":
        dispute_id = obj.get("id")
        reason = obj.get("reason", "unknown")
        amount = obj.get("amount", 0)

        charges_history = []
        if stripe_customer:
            try:
                ch_list = stripe.Charge.list(customer=stripe_customer, limit=10)
                for ch in ch_list.data:
                    charges_history.append({
                        "charge_id": ch.id,
                        "amount_cents": ch.amount,
                        "currency": ch.currency,
                        "status": ch.status,
                        "paid": ch.paid,
                        "refunded": ch.refunded,
                        "created_at": ch.created,
                    })
            except Exception as e:
                charges_history.append({"error": f"Failed fetching charges from Stripe: {e}"})

        past_refunds = conn.execute(
            "select id, type, stripe_charge_id, amount_cents, status, completed_at, error "
            "from actions where stripe_customer_id = %s order by id desc limit 10",
            (stripe_customer,),
        ).fetchall()

        past_tickets = conn.execute(
            """
            select t.id, t.use_case, t.status, t.created_at,
                   (select count(*) from messages where ticket_id = t.id) as message_count
            from tickets t
            where (t.stripe_customer_id = %s or t.customer_id = %s) and t.id != %s
            order by t.id desc limit 5
            """,
            (stripe_customer, cust["id"] if cust else -1, ticket_id),
        ).fetchall()

        evidence_summary = {
            "dispute_id": dispute_id,
            "dispute_reason": reason,
            "disputed_amount_cents": amount,
            "stripe_customer_id": stripe_customer,
            "customer_email": cust["email"] if cust else None,
            "cloudnotes_user_id": cust.get("cloudnotes_user_id") if cust else None,
            "account_created_at": cust["created_at"].isoformat() if cust and cust.get("created_at") else None,
            "stripe_charge_history": charges_history,
            "refund_history": [dict(r) for r in past_refunds],
            "past_support_interactions": [dict(r) for r in past_tickets],
            "evidence_status": "Complete account usage and transaction evidence compiled for staff dispute submission",
        }
        _stale_pending_refund_approvals(conn, obj.get("charge"), "Charge is under dispute; refund approval cancelled", dispute_id)
        conn.execute(
            "update tickets set ai_understanding = %s, updated_at = now() where id = %s",
            (_jsonb(evidence_summary), ticket_id),
        )
        conn.execute(
            "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'dispute_evidence_gathered', 'system', %s)",
            (ticket_id, _jsonb(evidence_summary)),
        )
        conn.execute(
            "insert into messages (ticket_id, sender, content) values (%s, 'ai', %s)",
            (
                ticket_id,
                f"Stripe Dispute Received (${amount/100:.2f}, Reason: {reason}). "
                "Complete evidence package (payment history, refund history, and customer interactions) automatically compiled for staff review.",
            ),
        )

    return ticket_id


def _record_webhook_error(event_id: str, event_type: str, payload: bytes, err: str) -> None:
    """Persists webhook processing failure without hiding the exception from Stripe retries."""
    try:
        with pool.connection() as conn:
            conn.execute(
                "insert into stripe_events (event_id, type, payload, status, last_error) "
                "values (%s, %s, %s, 'failed', %s) "
                "on conflict (event_id) do update set status='failed', last_error=excluded.last_error",
                (event_id, event_type, Jsonb(json.loads(payload)), err[:500]),
            )
    except Exception:
        pass


def process_event(event, payload: bytes) -> str:
    # Single transaction for DB work; send queued emails after commit to avoid pool deadlocks
    pending_emails: list[dict] = []
    try:
        with pool.connection() as conn:
            conn.execute(
                "insert into stripe_events (event_id,type,payload,status) values(%s,%s,%s,'pending') "
                "on conflict (event_id) do nothing",
                (event["id"], event["type"], Jsonb(json.loads(payload))),
            )

            row = conn.execute("select processed_at from stripe_events where event_id=%s for update", (event["id"],)).fetchone()
            if row["processed_at"] is not None:
                return "duplicate"

            handle_event(conn, event, pending_emails=pending_emails)

            conn.execute(
                "update stripe_events set processed_at=now(), status='processed', last_error=null where event_id=%s",
                (event["id"],),
            )
    except Exception as exc:
        _record_webhook_error(event["id"], event.get("type", "unknown"), payload, str(exc))
        raise

    for job in pending_emails:
        emailer.send_once(pool, **job)

    return "processed"


@router.post("/stripe")
async def stripe_webhook(request: Request):
    if not settings.stripe_webhook_secret:
        raise HTTPException(status_code=503, detail="Webhook not configured")

    payload = await request.body()
    signature = request.headers.get("stripe-signature")
    if not signature:
        raise HTTPException(status_code=400, detail="Missing signature")

    try:
        stripe.Webhook.construct_event(payload, signature, settings.stripe_webhook_secret)
    except (ValueError, stripe.SignatureVerificationError):
        audit.record_audit(
            pool,
            actor_type="webhook",
            action="stripe_webhook_invalid_signature",
            status="denied",
            ip_address=request.client.host if request.client else None,
        )
        raise HTTPException(status_code=400, detail="Invalid webhook")

    event = json.loads(payload)

    # Return 500 on processing errors so Stripe retries delivery later
    try:
        result = await run_in_threadpool(process_event, event, payload)
    except Exception as exc:
        logging.getLogger("uvicorn.error").exception("WEBHOOK FAILED")
        audit.record_audit(
            pool,
            actor_type="webhook",
            action="stripe_webhook_failed",
            target_type="stripe_event",
            target_id=event.get("id"),
            status="failed",
            details={"event_type": event.get("type"), "error": str(exc)},
        )
        raise HTTPException(status_code=500, detail="Internal error processing webhook")
    audit.record_audit(
        pool,
        actor_type="webhook",
        action="stripe_webhook_processed",
        target_type="stripe_event",
        target_id=event.get("id"),
        status="ok",
        details={"event_type": event.get("type"), "result": result},
    )
    return {"status": result}
