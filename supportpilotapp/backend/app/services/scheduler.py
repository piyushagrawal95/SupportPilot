import asyncio
import logging
import stripe
from psycopg.types.json import Jsonb
from app.core.config import settings
from app.services import emailer

log = logging.getLogger(__name__)


def _resolve_approver_emails(conn) -> list[str]:
    stg = conn.execute("select approver_emails from settings where id = 1").fetchone()
    if stg and (isinstance(stg, dict) or hasattr(stg, "get")) and stg.get("approver_emails"):
        emails = [e.strip() for e in stg["approver_emails"] if e and e.strip()]
        if emails:
            return emails

    rows = conn.execute("select email from staff_users where role = 'approver' order by id asc").fetchall()
    emails = [r["email"].strip() for r in rows if r.get("email") and r["email"].strip()]
    if emails:
        return emails

    admin_rows = conn.execute("select email from staff_users where role = 'admin' order by id asc").fetchall()
    return [r["email"].strip() for r in admin_rows if r.get("email") and r["email"].strip()]


def _resolve_admin_emails(conn) -> list[str]:
    rows = conn.execute("select email from staff_users where role = 'admin' order by id asc").fetchall()
    return [r["email"].strip() for r in rows if r.get("email") and r["email"].strip()]


def _customer_email_job(conn, tid: int, dedupe_key: str, subject: str, text: str) -> dict | None:
    """Email job for the customer of ticket `tid` (None if we do not have their email)."""
    row = conn.execute(
        "select c.email from tickets t join customers c on t.customer_id = c.id where t.id = %s", (tid,)
    ).fetchone()
    if row and row.get("email"):
        return {"dedupe_key": dedupe_key, "to_email": row["email"], "subject": subject,
                "text": f"{text}\n\nTicket #{tid}\nCloudNotes Support", "ticket_id": tid}
    return None


def _all_linked_tids(primary_tid: int, evidence: dict | None) -> list[int]:
    tids = [int(primary_tid)]
    for raw in (evidence or {}).get("linked_ticket_ids") or []:
        try:
            v = int(raw)
            if v not in tids:
                tids.append(v)
        except (TypeError, ValueError):
            continue
    return tids


def reconcile_stranded_approvals(conn, *, email_jobs: list[dict] | None = None, min_age_seconds: int = 60) -> list[dict]:
    """Safely reconciles tickets stuck in 'waiting_for_approval' that have no pending approval row.
    Never creates duplicate approvals and never auto-executes a refund."""
    stranded = conn.execute(
        """
        select t.id, t.customer_id, t.handoff_reason, c.email as customer_email
        from tickets t
        left join customers c on t.customer_id = c.id
        where t.status = 'waiting_for_approval'
          and t.updated_at <= now() - make_interval(secs => %s)
          and not exists (
              select 1 from approvals a
              where a.status = 'pending'
                and (
                    a.ticket_id = t.id
                    or (a.evidence->'linked_ticket_ids') @> to_jsonb(t.id::int)
                )
          )
        order by t.id asc
        """,
        (min_age_seconds,),
    ).fetchall()

    reconciled: list[dict] = []
    for row in stranded:
        tid = row["id"]
        done_act = conn.execute(
            "select id, type, stripe_ref from actions where ticket_id = %s and status = 'done' order by id desc limit 1",
            (tid,),
        ).fetchone()
        latest_app = conn.execute(
            """
            select id, status, decision_reason
            from approvals
            where ticket_id = %s
               or (evidence->'linked_ticket_ids') @> to_jsonb(%s::int)
            order by id desc
            limit 1
            """,
            (tid, tid),
        ).fetchone()

        if done_act and latest_app and latest_app["status"] == "approved":
            new_status = "closed"
            reason = "Completed action verified during approval reconciliation"
            msg = f"Your request on ticket #{tid} has already been completed. No further approval is needed."
            conn.execute(
                "update tickets set status = 'closed', resolved_by = coalesce(resolved_by, 'ai_after_approval'), updated_at = now() where id = %s",
                (tid,),
            )
        else:
            new_status = "needs_human"
            app_state = latest_app["status"] if latest_app else "missing"
            reason = f"Approval reconciliation: no active pending approval exists (approval status: {app_state})"
            msg = (
                f"Your request on ticket #{tid} requires direct team review because its approval item is no longer active. "
                "I've escalated it to our senior support queue so a team member can follow up shortly."
            )
            conn.execute(
                "update tickets set status = 'needs_human', handoff_reason = %s, updated_at = now() where id = %s",
                (reason, tid),
            )

        conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'system', %s)", (tid, msg))
        conn.execute(
            "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_reconciled', 'system', %s)",
            (tid, Jsonb({
                "new_status": new_status,
                "reason": reason,
                "latest_approval_id": latest_app["id"] if latest_app else None,
                "latest_approval_status": latest_app["status"] if latest_app else None,
            })),
        )
        if email_jobs is not None and row.get("customer_email") and new_status == "needs_human":
            email_jobs.append({
                "dedupe_key": f"ticket:{tid}:approval_reconciled",
                "to_email": row["customer_email"],
                "subject": f"Update on your support request #{tid}",
                "text": f"{msg}\n\nTicket #{tid}\nCloudNotes Support",
                "ticket_id": tid,
            })
        reconciled.append({"ticket_id": tid, "new_status": new_status, "reason": reason})

    return reconciled


def _perform_sync_checks(pool):
    """Synchronous worker running on threadpool; collects emails inside DB transaction and dispatches after release."""
    email_jobs: list[dict] = []

    with pool.connection() as conn:
        # Coordinate multi-instance schedulers via Postgres transaction advisory lock
        lock_row = conn.execute(
            "select pg_try_advisory_xact_lock(hashtext('supportpilot_scheduler_sync')) as locked"
        ).fetchone()
        if isinstance(lock_row, dict) and "locked" in lock_row and not lock_row["locked"]:
            return

        # 1. Check live chat 2-minute timeouts
        timed_out_tickets = conn.execute(
            """
            update tickets
            set status = 'needs_human',
                updated_at = now()
            where status = 'waiting_for_agent'
              and assigned_agent_id is null
              and updated_at < now() - interval '2 minutes'
            returning id
            """
        ).fetchall()

        for r in timed_out_tickets:
            tid = r["id"]
            msg = (
                "Our team isn't available right now. I've saved our conversation "
                f"as ticket #{tid}, and someone will email you within a few hours."
            )
            conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'system', %s)", (tid, msg))
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'agent_timeout', 'system', %s)",
                (tid, Jsonb({"reason": "No agent accepted within 2 minutes"})),
            )
            # The chat says "someone will email you", so the customer must really get that email.
            job = _customer_email_job(conn, tid, f"customer_email:{tid}:needs_human",
                                      f"We received your request #{tid}", msg)
            if job:
                email_jobs.append(job)
            # Also notify admins so timed-out hand-offs never sit silently in needs_human.
            for admin_email in _resolve_admin_emails(conn):
                email_jobs.append({
                    "dedupe_key": f"handoff_timeout_staff:{tid}:{admin_email}",
                    "to_email": admin_email,
                    "subject": f"Unclaimed live chat #{tid} moved to Needs Human",
                    "text": (
                        f"Ticket #{tid} waited 2 minutes in the live chat queue with no agent accepting "
                        f"and has been moved to 'needs_human'.\n\n"
                        f"Review in SupportPilot: {settings.frontend_url}/?ticket={tid}"
                    ),
                    "ticket_id": tid,
                })
            log.info("Ticket #%s timed out from waiting_for_agent to needs_human", tid)

        # 1b. Release assigned live chats if the agent went away/offline and left customer waiting (>3 min)
        stale_assigned = conn.execute(
            """
            select t.id, t.assigned_agent_id
            from tickets t
            join staff_users su on t.assigned_agent_id = su.id
            where t.status = 'open'
              and t.assigned_agent_id is not null
              and t.updated_at < now() - interval '3 minutes'
              and (
                su.availability = 'away'
                or su.last_seen_at is null
                or su.last_seen_at < now() - interval '3 minutes'
              )
              and (
                select sender from messages where ticket_id = t.id order by id desc limit 1
              ) = 'customer'
            """
        ).fetchall()

        for sa in stale_assigned:
            tid = sa["id"]
            conn.execute(
                "update tickets set assigned_agent_id = null, status = 'needs_human', "
                "handoff_reason = 'Assigned agent went offline / did not respond', updated_at = now() "
                "where id = %s",
                (tid,),
            )
            msg = (
                f"Our support agent appears to be unavailable right now. I've saved our conversation as ticket #{tid} "
                "and placed it in our priority queue so another team member can follow up shortly."
            )
            conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'system', %s)", (tid, msg))
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'agent_unassigned_timeout', 'system', %s)",
                (tid, Jsonb({"previous_agent_id": sa["assigned_agent_id"], "reason": "Assigned agent went offline"})),
            )

        # 2. 48-hour approval expiry sweep: mark expired, move linked tickets to needs_human, inform customer
        expired_approvals = conn.execute(
            """
            update approvals
            set status = 'expired'
            where status = 'pending'
              and expires_at < now()
            returning id, ticket_id, amount_cents, action_type, evidence
            """
        ).fetchall()

        for exp in expired_approvals:
            aid = exp["id"]
            tids = _all_linked_tids(exp["ticket_id"], exp.get("evidence"))
            cust_rows = conn.execute(
                "select t.id as ticket_id, c.email from tickets t "
                "left join customers c on t.customer_id = c.id where t.id = any(%s)",
                (tids,),
            ).fetchall()
            email_by_tid = {cr["ticket_id"]: cr["email"] for cr in cust_rows if cr.get("email")}

            for tid in tids:
                conn.execute(
                    "update tickets set status = 'needs_human', "
                    "handoff_reason = coalesce(handoff_reason, 'Approval request expired after 48 hours'), "
                    "updated_at = now() where id = %s and status = 'waiting_for_approval'",
                    (tid,),
                )
                msg = (
                    f"Your request on ticket #{tid} took longer than expected for approval, so I've escalated it to our senior support team. "
                    "Someone will review it and follow up with you by email shortly."
                )
                conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'ai', %s)", (tid, msg))
                conn.execute(
                    "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_expired', 'system', %s)",
                    (tid, Jsonb({"approval_id": aid, "action_type": exp.get("action_type")})),
                )
                if tid in email_by_tid:
                    email_jobs.append({
                        "dedupe_key": f"ticket:{tid}:approval_expired",
                        "to_email": email_by_tid[tid],
                        "subject": f"Update on your request #{tid}",
                        "text": f"{msg}\n\nTicket #{tid}\nCloudNotes Support",
                        "ticket_id": tid,
                    })

        # 2b. Reconcile any stranded waiting_for_approval tickets that have no active pending approval row
        reconcile_stranded_approvals(conn, email_jobs=email_jobs, min_age_seconds=60)

        # Dynamic email resolution (NO fake hardcoded fallbacks)
        approver_emails = _resolve_approver_emails(conn)
        admin_emails = _resolve_admin_emails(conn)

        # 3. Check 12-hour pending approval reminders (send to ALL configured approvers)
        approvals_12h = conn.execute(
            """
            select a.id, a.ticket_id, a.amount_cents, a.token_hash, a.created_at
            from approvals a
            where a.status = 'pending'
              and a.created_at < now() - interval '12 hours'
              and not exists (
                  select 1 from ticket_events
                  where ticket_id = a.ticket_id and kind = 'approval_reminder_sent'
              )
            """
        ).fetchall()

        if approver_emails:
            for app in approvals_12h:
                aid = app["id"]
                tid = app["ticket_id"]
                amt = f"${(app['amount_cents'] or 0)/100:.2f}"
                for target_email in approver_emails:
                    email_jobs.append({
                        "dedupe_key": f"approval_reminder:{aid}:{target_email}",
                        "to_email": target_email,
                        "subject": f"Reminder: Approval pending for ticket #{tid} ({amt})",
                        "text": (
                            f"Hello {target_email},\n\nApproval #{aid} for ticket #{tid} ({amt}) has been pending for over 12 hours.\n"
                            f"Please review and decide in SupportPilot: {settings.frontend_url}/approvals\n\nSupportPilot Automated Governance"
                        ),
                        "ticket_id": tid,
                    })
                conn.execute(
                    "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_reminder_sent', 'system', %s)",
                    (tid, Jsonb({"approval_id": aid, "hours_pending": 12, "sent_to": approver_emails})),
                )
                log.info("Approval #%s 12-hour reminder queued for %s", aid, approver_emails)

        # 4. Check 24-hour pending approval admin escalations (send to ALL admins)
        approvals_24h = conn.execute(
            """
            select a.id, a.ticket_id, a.amount_cents, a.created_at
            from approvals a
            where a.status = 'pending'
              and a.created_at < now() - interval '24 hours'
              and not exists (
                  select 1 from ticket_events
                  where ticket_id = a.ticket_id and kind = 'approval_escalated_to_admin'
              )
            """
        ).fetchall()

        if admin_emails:
            for app in approvals_24h:
                aid = app["id"]
                tid = app["ticket_id"]
                amt = f"${(app['amount_cents'] or 0)/100:.2f}"
                for target_admin in admin_emails:
                    email_jobs.append({
                        "dedupe_key": f"approval_escalation:{aid}:{target_admin}",
                        "to_email": target_admin,
                        "subject": f"ESCALATION: Approval for ticket #{tid} ({amt}) overdue (>24h)",
                        "text": (
                            f"Hello Administrator,\n\nApproval #{aid} for ticket #{tid} ({amt}) has remained undecided for over 24 hours.\n"
                            f"This approval has been escalated for manager action: {settings.frontend_url}/approvals\n\nSupportPilot Escalation Service"
                        ),
                        "ticket_id": tid,
                    })
                conn.execute(
                    "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_escalated_to_admin', 'system', %s)",
                    (tid, Jsonb({"approval_id": aid, "hours_pending": 24, "sent_to": admin_emails})),
                )
                log.warning("Approval #%s escalated to admins %s (>24h overdue)", aid, admin_emails)

        # 5. Check failed-payment reminder after 2 days (verify Stripe invoice is not already paid)
        unpaid_tickets = conn.execute(
            """
            select t.id, t.customer_id, t.stripe_ref, c.email as customer_email,
                   te.data->>'invoice_url' as invoice_url
            from tickets t
            join customers c on t.customer_id = c.id
            left join ticket_events te on te.ticket_id = t.id and te.kind = 'update_card_link_sent'
            where t.use_case = 'failed_payment'
              and t.status = 'waiting_for_customer'
              and t.created_at < now() - interval '2 days'
              and not exists (
                  select 1 from ticket_events
                  where ticket_id = t.id and kind = 'failed_payment_reminder_sent'
              )
            """
        ).fetchall()

        for ut in unpaid_tickets:
            tid = ut["id"]
            c_email = ut["customer_email"]
            inv_id = ut.get("stripe_ref")
            if inv_id:
                try:
                    inv = stripe.Invoice.retrieve(inv_id)
                    inv_dict = inv.to_dict() if hasattr(inv, "to_dict") else dict(inv)
                    if inv_dict.get("paid") or inv_dict.get("status") == "paid":
                        conn.execute("update tickets set status = 'closed', updated_at = now() where id = %s", (tid,))
                        conn.execute(
                            "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'invoice_paid_detected', 'system', %s)",
                            (tid, Jsonb({"invoice_id": inv_id})),
                        )
                        continue
                except Exception:
                    pass

            inv_url = ut["invoice_url"] or f"{settings.cloudnotes_frontend_url}?billing=update"
            if c_email:
                email_jobs.append({
                    "dedupe_key": f"failed_payment_reminder:{tid}",
                    "to_email": c_email,
                    "subject": "Reminder: Please update payment card for CloudNotes",
                    "text": (
                        "Hello,\n\nThis is a friendly reminder to update your payment method for your CloudNotes subscription.\n"
                        f"Please use the following secure link to update your card:\n{inv_url}\n\n"
                        "Thank you,\nCloudNotes Billing Support"
                    ),
                    "ticket_id": tid,
                })
                conn.execute(
                    "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'failed_payment_reminder_sent', 'system', %s)",
                    (tid, Jsonb({"invoice_url": inv_url})),
                )
                log.info("Ticket #%s failed-payment reminder queued for %s", tid, c_email)

        # 6. Retry emails that failed (provider hiccup), were left 'pending', or got stuck in 'sending' after a crash.
        #    Attempt n waits n*2 minutes, at most 5 attempts, and only for a day.
        retry_rows = conn.execute(
            """
            select dedupe_key, ticket_id, to_email, subject, body from email_outbox
            where attempts < 5 and created_at > now() - interval '1 day'
              and ((status = 'failed' and coalesce(updated_at, created_at) < now() - attempts * interval '2 minutes')
                or (status = 'pending' and created_at < now() - interval '1 minute')
                or (status = 'sending' and coalesce(updated_at, created_at) < now() - interval '2 minutes'))
            order by id limit 20
            """
        ).fetchall()
        queued_keys = {j["dedupe_key"] for j in email_jobs}
        for rr in retry_rows:
            if rr["dedupe_key"] in queued_keys:
                continue
            email_jobs.append({"dedupe_key": rr["dedupe_key"], "to_email": rr["to_email"],
                               "subject": rr["subject"], "text": rr["body"], "ticket_id": rr["ticket_id"]})

    for job in email_jobs:
        if getattr(pool, "closed", False) is True:
            break
        emailer.send_once(pool, **job)


async def run_periodic_checks(pool):
    """Background task running every 20 seconds using threadpool."""
    while True:
        try:
            if getattr(pool, "closed", False) is True:
                break
            await asyncio.to_thread(_perform_sync_checks, pool)
        except asyncio.CancelledError:
            break
        except Exception:
            log.exception("Scheduler periodic checks encountered error")

        await asyncio.sleep(20)


def start_background_scheduler(pool):
    task = asyncio.create_task(run_periodic_checks(pool))
    return task


def stop_background_scheduler(task):
    if task:
        task.cancel()
