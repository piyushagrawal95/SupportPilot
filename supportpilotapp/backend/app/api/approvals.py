import hashlib
from datetime import datetime, timezone
from typing import Literal
import stripe
from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from app.core.security import get_current_staff, require_roles
from app.db.pool import pool
from app.services import actions, audit, emailer, replies

router = APIRouter(prefix="/approvals", tags=["approvals"])

class ApprovalDecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]
    reason: str = Field(min_length=2, max_length=1000)
    approver_email: str | None = None


def _public(row) -> dict:
    """Approval row as sent to the browser. Token hashes never leave the server."""
    d = dict(row)
    d.pop("token_hash", None)
    return d


def _all_linked_ticket_ids(primary_ticket_id: int, evidence: dict | None) -> list[int]:
    ids = [int(primary_ticket_id)]
    for raw_id in (evidence or {}).get("linked_ticket_ids") or []:
        try:
            tid = int(raw_id)
            if tid not in ids:
                ids.append(tid)
        except (TypeError, ValueError):
            continue
    return ids


def _collect_ticket_emails(conn, ticket_ids: list[int]) -> dict[int, str]:
    rows = conn.execute(
        "select t.id as ticket_id, c.email "
        "from tickets t left join customers c on t.customer_id = c.id "
        "where t.id = any(%s)",
        (ticket_ids,),
    ).fetchall()
    return {r["ticket_id"]: r["email"] for r in rows if r.get("email")}


ALLOWED_STATUS_FILTERS = frozenset({
    "all", "pending", "approved", "rejected", "failed", "stale", "expired", "cancelled"
})


@router.get("")
def list_approvals(
    status_filter: str | None = Query(default="pending", alias="status"),
    limit: int = Query(default=100, le=500),
    _: dict = Depends(get_current_staff),
):
    normalized_filter = (status_filter or "pending").strip().lower()
    if normalized_filter not in ALLOWED_STATUS_FILTERS:
        raise HTTPException(status_code=400, detail=f"Invalid status filter: {status_filter}")

    with pool.connection() as conn:
        where = "1=1"
        params = []
        if normalized_filter != "all":
            where += " and a.status = %s"
            params.append(normalized_filter)

        sql = f"""
            select a.*,
                   t.customer_id,
                   a.ticket_id as conversation_id,
                   t.customer_ref,
                   t.stripe_customer_id,
                   t.use_case,
                   coalesce(c.email, c2.email) as customer_email,
                   su.name as decided_by_name,
                   act.action_status,
                   act.stripe_ref,
                   act.action_error,
                   act.action_completed_at
            from approvals a
            join tickets t on a.ticket_id = t.id
            left join customers c on t.customer_id = c.id
            left join customers c2 on c2.cloudnotes_user_id::text = t.customer_ref
            left join staff_users su on a.decided_by = su.id
            left join lateral (
                select status as action_status,
                       stripe_ref,
                       error as action_error,
                       completed_at as action_completed_at
                from actions
                where approval_id = a.id
                   or (ticket_id = a.ticket_id and stripe_charge_id = a.stripe_charge_id and a.stripe_charge_id is not null)
                order by id desc
                limit 1
            ) act on true
            where {where}
            order by a.created_at desc
            limit %s
        """
        params.append(limit)
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [_public(r) for r in rows]


@router.get("/{approval_id}")
def get_approval(approval_id: int, _: dict = Depends(get_current_staff)):
    with pool.connection() as conn:
        row = conn.execute(
            """
            select a.*,
                   t.customer_id,
                   a.ticket_id as conversation_id,
                   t.customer_ref,
                   t.stripe_customer_id,
                   t.use_case,
                   coalesce(c.email, c2.email) as customer_email,
                   su.name as decided_by_name,
                   act.action_status,
                       act.stripe_ref,
                       act.action_error,
                       act.action_completed_at
            from approvals a
            join tickets t on a.ticket_id = t.id
            left join customers c on t.customer_id = c.id
            left join customers c2 on c2.cloudnotes_user_id::text = t.customer_ref
            left join staff_users su on a.decided_by = su.id
            left join lateral (
                select status as action_status,
                       stripe_ref,
                       error as action_error,
                       completed_at as action_completed_at
                from actions
                where approval_id = a.id
                   or (ticket_id = a.ticket_id and stripe_charge_id = a.stripe_charge_id and a.stripe_charge_id is not null)
                order by id desc
                limit 1
            ) act on true
            where a.id = %s
            """,
            (approval_id,),
        ).fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Approval not found")
        return _public(row)


@router.post("/{approval_id}/decide")
def decide_approval(
    approval_id: int,
    body: ApprovalDecisionIn,
    current_user: dict = Depends(require_roles(["approver", "admin"])),
):
    staff_id = current_user["id"]
    staff_name = current_user.get("name") or current_user.get("email") or "Approver"
    email_jobs: list[dict] = []
    result_payload: dict | None = None

    with pool.connection() as conn:
        # Advisory session lock guarantees strict serialization without invalid DB states
        conn.execute("select pg_advisory_lock(hashtext('approval_decide_' || %s))", (str(approval_id),))
        try:
            a = conn.execute(
                "select a.*, coalesce(t.stripe_customer_id, c2.stripe_customer_id) as stripe_customer_id, "
                "t.use_case, t.assigned_agent_id, coalesce(c.email, c2.email) as customer_email "
                "from approvals a "
                "join tickets t on a.ticket_id = t.id "
                "left join customers c on t.customer_id = c.id "
                "left join customers c2 on c2.cloudnotes_user_id::text = t.customer_ref "
                "where a.id = %s",
                (approval_id,),
            ).fetchone()

            if not a:
                raise HTTPException(status_code=404, detail="Approval not found")

            linked_tids = _all_linked_ticket_ids(a["ticket_id"], a.get("evidence"))

            # Check expiry
            now = datetime.now(timezone.utc)
            exp = a["expires_at"]
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp and exp < now:
                conn.execute("update approvals set status = 'expired' where id = %s", (approval_id,))
                for tid in linked_tids:
                    conn.execute(
                        "update tickets set status = 'needs_human', handoff_reason = coalesce(handoff_reason, 'Approval request expired'), updated_at = now() where id = %s and status = 'waiting_for_approval'",
                        (tid,),
                    )
                    conn.execute(
                        "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_expired', 'system', %s)",
                        (tid, Jsonb({"approval_id": approval_id})),
                    )
                conn.commit()
                raise HTTPException(status_code=400, detail="This approval request has expired")

            if a["status"] != "pending":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Approval has already been decided: {a['status']}",
                )

            if a.get("assigned_agent_id") == staff_id and current_user.get("role") != "admin":
                audit.record_audit(
                    conn,
                    actor_type="staff",
                    actor_id=staff_id,
                    actor_role=current_user.get("role"),
                    actor_email=current_user.get("email"),
                    action="approval_self_decide_blocked",
                    target_type="approval",
                    target_id=approval_id,
                    ticket_id=a["ticket_id"],
                    status="denied",
                )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Separation of duties: an assigned agent cannot approve their own ticket operation.",
                )

            ticket_id = a["ticket_id"]
            amount_cents = a["amount_cents"] or 0
            action_type = a.get("action_type") or "refund"
            ticket_emails = _collect_ticket_emails(conn, linked_tids)

            if body.decision == "approved":
                if action_type == "cancel_subscription":
                    evidence = a.get("evidence") or {}
                    mode = evidence.get("mode") or "period_end"
                    if mode == "reactivate":
                        res = actions.execute_reactivation(
                            pool,
                            ticket_id=ticket_id,
                            stripe_customer_id=a["stripe_customer_id"],
                            executed_by="ai_after_approval",
                            approval_id=approval_id,
                            conn=conn,
                        )
                    else:
                        res = actions.execute_cancellation(
                            pool,
                            ticket_id=ticket_id,
                            stripe_customer_id=a["stripe_customer_id"],
                            mode=mode,
                            refund_amount_cents=amount_cents,
                            charge_id=a["stripe_charge_id"],
                            executed_by="ai_after_approval",
                            approval_id=approval_id,
                            conn=conn,
                        )
                    if res.status in ("done", "already_done"):
                        sub_state = None
                        verify_err = None
                        try:
                            sub_state = actions.verify_subscription_state(a["stripe_customer_id"], subscription_id=res.stripe_ref)
                        except stripe.StripeError as e:
                            verify_err = str(e)

                        if verify_err is not None:
                            new_app_status = "failed"
                            err_text = f"Could not verify subscription state in Stripe: {verify_err}"
                            conn.execute(
                                """
                                update approvals
                                set status = %s,
                                    decided_by = %s,
                                    decision_reason = %s,
                                    decided_at = now()
                                where id = %s
                                """,
                                (new_app_status, staff_id, f"{body.reason} | Execution {new_app_status}: {err_text}", approval_id),
                            )
                            for tid in linked_tids:
                                cust_msg = (
                                    f"Our team reviewed your subscription cancellation request on ticket #{tid}, "
                                    "but we could not verify the subscription status with Stripe right now. "
                                    "Our support team has been notified and will follow up with you by email shortly."
                                )
                                conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'ai', %s)", (tid, cust_msg))
                                conn.execute(
                                    "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_execution_failed', %s, %s)",
                                    (tid, f"human:{staff_id}", Jsonb({"approver_name": staff_name, "error": err_text, "action_type": "cancel_subscription", "approval_status": new_app_status})),
                                )
                                conn.execute(
                                    "update tickets set status = 'needs_human', handoff_reason = %s, updated_at = now() where id = %s",
                                    (f"Approval execution {new_app_status}: {err_text}", tid),
                                )
                                if tid in ticket_emails:
                                    email_jobs.append({
                                        "dedupe_key": f"ticket:{tid}:approval_exec_failed",
                                        "to_email": ticket_emails[tid],
                                        "subject": f"Update on your cancellation request #{tid}",
                                        "text": f"{cust_msg}\n\nTicket #{tid}\nCloudNotes Support",
                                        "ticket_id": tid,
                                    })
                            conn.commit()
                            result_payload = {"ok": False, "status": "execution_failed", "approval_status": new_app_status, "error": err_text}
                        else:
                            if mode == "reactivate":
                                reply_text, ticket_status, _, handoff_reason = replies.reactivation_reply_from_state(
                                    sub_state,
                                    just_executed=(res.status == "done"),
                                    approved_by_team=True,
                                    ticket_id=ticket_id,
                                )
                            else:
                                reply_text, ticket_status, _, handoff_reason = replies.cancellation_reply_from_state(
                                    sub_state,
                                    mode=mode,
                                    amount_cents=amount_cents,
                                    just_executed=(res.status == "done"),
                                    approved_by_team=True,
                                    ticket_id=ticket_id,
                                )
                            if ticket_status == "needs_human":
                                conn.execute(
                                    """
                                    update approvals
                                    set status = 'stale',
                                        decided_by = %s,
                                        decision_reason = %s,
                                        decided_at = now()
                                    where id = %s
                                    """,
                                    (staff_id, f"{body.reason} | Execution stale: {handoff_reason}", approval_id),
                                )
                                for tid in linked_tids:
                                    conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'ai', %s)", (tid, reply_text))
                                    conn.execute(
                                        "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_execution_failed', %s, %s)",
                                        (tid, f"human:{staff_id}", Jsonb({"approver_name": staff_name, "error": handoff_reason, "action_type": "cancel_subscription", "approval_status": "stale"})),
                                    )
                                    conn.execute(
                                        "update tickets set status = 'needs_human', handoff_reason = %s, updated_at = now() where id = %s",
                                        (handoff_reason, tid),
                                    )
                                    if tid in ticket_emails:
                                        email_jobs.append({
                                            "dedupe_key": f"ticket:{tid}:approval_exec_failed",
                                            "to_email": ticket_emails[tid],
                                            "subject": f"Update on your cancellation request #{tid}",
                                            "text": f"{reply_text}\n\nTicket #{tid}\nCloudNotes Support",
                                            "ticket_id": tid,
                                        })
                                conn.commit()
                                result_payload = {"ok": False, "status": "execution_failed", "approval_status": "stale", "error": handoff_reason}
                            else:
                                conn.execute(
                                    """
                                    update approvals
                                    set status = 'approved',
                                        decided_by = %s,
                                        decision_reason = %s,
                                        decided_at = now()
                                    where id = %s
                                    """,
                                    (staff_id, body.reason, approval_id),
                                )
                                for tid in linked_tids:
                                    conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'ai', %s)", (tid, reply_text))
                                    conn.execute("update tickets set status = 'resolved_by_ai', resolved_by = 'ai_after_approval', updated_at = now() where id = %s", (tid,))
                                    conn.execute(
                                        "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_approved', %s, %s)",
                                        (tid, f"human:{staff_id}", Jsonb({"approver_name": staff_name, "reason": body.reason, "mode": mode, "amount_cents": amount_cents, "stripe_status": (sub_state or {}).get("status"), "cancel_at_period_end": (sub_state or {}).get("cancel_at_period_end")})),
                                    )
                                    if tid in ticket_emails:
                                        email_jobs.append({
                                            "dedupe_key": f"ticket:{tid}:approved_cancellation",
                                            "to_email": ticket_emails[tid],
                                            "subject": f"Cancellation approved for ticket #{tid}",
                                            "text": f"{reply_text}\n\nTicket #{tid}\nCloudNotes Support",
                                            "ticket_id": tid,
                                        })
                                conn.commit()
                                result_payload = {
                                    "ok": True,
                                    "status": "approved",
                                    "action_type": "cancel_subscription",
                                    "action_status": res.status,
                                    "stripe_ref": (sub_state or {}).get("id") or res.stripe_ref,
                                }
                    else:
                        new_app_status = "stale" if res.status == "rejected" else "failed"
                        err_text = res.reason or res.message
                        conn.execute(
                            """
                            update approvals
                            set status = %s,
                                decided_by = %s,
                                decision_reason = %s,
                                decided_at = now()
                            where id = %s
                            """,
                            (new_app_status, staff_id, f"{body.reason} | Execution {new_app_status}: {err_text}", approval_id),
                        )
                        for tid in linked_tids:
                            cust_msg = (
                                f"Our team reviewed your subscription cancellation request on ticket #{tid}, "
                                "but we could not complete it automatically because your billing state changed or encountered an issue. "
                                "Our support team has been notified and will follow up with you by email shortly."
                            )
                            conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'ai', %s)", (tid, cust_msg))
                            conn.execute(
                                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_execution_failed', %s, %s)",
                                (tid, f"human:{staff_id}", Jsonb({"approver_name": staff_name, "error": err_text, "action_type": "cancel_subscription", "approval_status": new_app_status})),
                            )
                            conn.execute(
                                "update tickets set status = 'needs_human', handoff_reason = %s, updated_at = now() where id = %s",
                                (f"Approval execution {new_app_status}: {err_text}", tid),
                            )
                            if tid in ticket_emails:
                                email_jobs.append({
                                    "dedupe_key": f"ticket:{tid}:approval_exec_failed",
                                    "to_email": ticket_emails[tid],
                                    "subject": f"Update on your cancellation request #{tid}",
                                    "text": f"{cust_msg}\n\nTicket #{tid}\nCloudNotes Support",
                                    "ticket_id": tid,
                                })
                        conn.commit()
                        result_payload = {"ok": False, "status": "execution_failed", "approval_status": new_app_status, "error": err_text}
                else:
                    # refund: strict backend validation before invoking Stripe refund execution
                    if not a.get("stripe_charge_id") or not a.get("stripe_customer_id") or amount_cents <= 0:
                        res = actions.ActionResult(
                            "rejected",
                            "Missing verified Stripe charge, customer ownership, or positive refund amount",
                        )
                    else:
                        res = actions.execute_refund(
                            pool,
                            ticket_id=ticket_id,
                            stripe_customer_id=a["stripe_customer_id"],
                            charge_id=a["stripe_charge_id"],
                            amount_cents=amount_cents,
                            executed_by="ai_after_approval",
                            approval_id=approval_id,
                            use_case=a["use_case"],
                            conn=conn,
                        )
                    if res.status in ("done", "already_done"):
                        conn.execute(
                            """
                            update approvals
                            set status = 'approved',
                                decided_by = %s,
                                decision_reason = %s,
                                decided_at = now()
                            where id = %s
                            """,
                            (staff_id, body.reason, approval_id),
                        )
                        reply_text = f"Your refund of {replies.money(amount_cents)} has been approved by our team and issued. It will reach your card in a few days."
                        for tid in linked_tids:
                            conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'ai', %s)", (tid, reply_text))
                            conn.execute("update tickets set status = 'resolved_by_ai', resolved_by = 'ai_after_approval', updated_at = now() where id = %s", (tid,))
                            conn.execute(
                                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_approved', %s, %s)",
                                (tid, f"human:{staff_id}", Jsonb({"approver_name": staff_name, "reason": body.reason, "amount_cents": amount_cents, "stripe_ref": res.stripe_ref})),
                            )
                            if tid in ticket_emails:
                                email_jobs.append({
                                    "dedupe_key": f"ticket:{tid}:approved_refund",
                                    "to_email": ticket_emails[tid],
                                    "subject": f"Refund approved for ticket #{tid}",
                                    "text": f"{reply_text}\n\nTicket #{tid}\nCloudNotes Support",
                                    "ticket_id": tid,
                                })
                        conn.commit()
                        result_payload = {"ok": True, "status": "approved", "refund_status": res.status, "stripe_ref": res.stripe_ref}
                    else:
                        new_app_status = "stale" if res.status == "rejected" else "failed"
                        err_text = res.reason or res.message
                        conn.execute(
                            """
                            update approvals
                            set status = %s,
                                decided_by = %s,
                                decision_reason = %s,
                                decided_at = now()
                            where id = %s
                            """,
                            (new_app_status, staff_id, f"{body.reason} | Execution {new_app_status}: {err_text}", approval_id),
                        )
                        for tid in linked_tids:
                            if res.status == "rejected":
                                cust_msg = (
                                    f"Our team reviewed your refund request on ticket #{tid}, and it appears this payment's status has already changed on Stripe "
                                    "(for example, already refunded). Our support team is taking a closer look and will follow up with you by email."
                                )
                            else:
                                cust_msg = (
                                    f"Our team approved your refund request on ticket #{tid}, but we couldn't complete the refund automatically right now. "
                                    "Our support team has been notified and will follow up with you by email shortly."
                                )
                            conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'ai', %s)", (tid, cust_msg))
                            conn.execute(
                                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_execution_failed', %s, %s)",
                                (tid, f"human:{staff_id}", Jsonb({"approver_name": staff_name, "error": err_text, "action_type": "refund", "approval_status": new_app_status})),
                            )
                            conn.execute(
                                "update tickets set status = 'needs_human', handoff_reason = %s, updated_at = now() where id = %s",
                                (f"Approval execution {new_app_status}: {err_text}", tid),
                            )
                            if tid in ticket_emails:
                                email_jobs.append({
                                    "dedupe_key": f"ticket:{tid}:approval_exec_failed",
                                    "to_email": ticket_emails[tid],
                                    "subject": f"Update on your refund request #{tid}",
                                    "text": f"{cust_msg}\n\nTicket #{tid}\nCloudNotes Support",
                                    "ticket_id": tid,
                                })
                        conn.commit()
                        result_payload = {"ok": False, "status": "execution_failed", "approval_status": new_app_status, "error": err_text}

            else:
                # Rejected: keep internal body.reason ONLY in DB/events, send customer-safe fixed template
                conn.execute(
                    """
                    update approvals
                    set status = 'rejected',
                        decided_by = %s,
                        decision_reason = %s,
                        decided_at = now()
                    where id = %s
                    """,
                    (staff_id, body.reason, approval_id),
                )
                action_label = "subscription cancellation" if action_type == "cancel_subscription" else "refund"
                for tid in linked_tids:
                    decline_msg = (
                        f"Our team reviewed your {action_label} request on ticket #{tid} and was unable to approve it automatically. "
                        "A member of our support team will review your case and follow up with you by email shortly."
                    )
                    conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'ai', %s)", (tid, decline_msg))
                    conn.execute("update tickets set status = 'needs_human', updated_at = now() where id = %s", (tid,))
                    conn.execute(
                        "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'approval_rejected', %s, %s)",
                        (tid, f"human:{staff_id}", Jsonb({"approver_name": staff_name, "reason": body.reason})),
                    )
                    if tid in ticket_emails:
                        email_jobs.append({
                            "dedupe_key": f"ticket:{tid}:rejected_approval",
                            "to_email": ticket_emails[tid],
                            "subject": f"Update on your request #{tid}",
                            "text": f"{decline_msg}\n\nTicket #{tid}\nCloudNotes Support",
                            "ticket_id": tid,
                        })
                conn.commit()
                result_payload = {"ok": True, "status": "rejected"}

        finally:
            try:
                conn.execute("select pg_advisory_unlock(hashtext('approval_decide_' || %s))", (str(approval_id),))
            except Exception:
                pass

    for job in email_jobs:
        emailer.send_once(pool, **job)

    audit.record_audit(
        pool,
        actor_type="staff",
        actor_id=staff_id,
        actor_role=current_user.get("role"),
        actor_email=current_user.get("email"),
        action=f"approval_{body.decision}",
        target_type="approval",
        target_id=approval_id,
        ticket_id=a["ticket_id"] if a else None,
        status="ok" if (result_payload or {}).get("ok") else "failed",
        details={
            "decision": body.decision,
            "reason": body.reason,
            "result_status": (result_payload or {}).get("status"),
        },
    )

    return result_payload


@router.get("/token/{raw_token}")
def get_approval_by_token(raw_token: str):
    token_hash = hashlib.sha256(raw_token.strip().encode()).hexdigest()
    with pool.connection() as conn:
        a = conn.execute(
            """
            select a.id, a.ticket_id, a.action_type, a.stripe_charge_id, a.amount_cents,
                   a.evidence, a.ai_suggestion, a.status, a.expires_at,
                   coalesce(at.approver_email, a.approver_email) as token_approver_email,
                   t.use_case, c.email as customer_email
            from approvals a
            join tickets t on a.ticket_id = t.id
            left join customers c on t.customer_id = c.id
            left join approval_tokens at on at.approval_id = a.id and at.token_hash = %s
            where at.token_hash = %s or a.token_hash = %s
            """,
            (token_hash, token_hash, token_hash),
        ).fetchone()

        if not a:
            raise HTTPException(status_code=404, detail="Invalid approval link")

        now = datetime.now(timezone.utc)
        exp = a.get("expires_at")
        if exp:
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if now > exp:
                raise HTTPException(status_code=410, detail="This approval link has expired")

        out = dict(a)
        # The link holder only needs the case itself, not the full list of other approvers' emails.
        out["evidence"] = {k: v for k, v in (out.get("evidence") or {}).items() if k not in ("approver_emails",)}
        return out


@router.post("/token/{raw_token}/decide")
def decide_approval_by_token(raw_token: str, body: ApprovalDecisionIn):
    token_hash = hashlib.sha256(raw_token.strip().encode()).hexdigest()
    with pool.connection() as conn:
        a = conn.execute(
            """
            select a.id, a.approver_email, a.evidence, a.expires_at, a.status,
                   at.approver_email as token_approver_email
            from approvals a
            left join approval_tokens at on at.approval_id = a.id and at.token_hash = %s
            where at.token_hash = %s or a.token_hash = %s
            """,
            (token_hash, token_hash, token_hash),
        ).fetchone()
        if not a:
            raise HTTPException(status_code=404, detail="Invalid approval link")

        now = datetime.now(timezone.utc)
        exp = a.get("expires_at")
        if exp:
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if now > exp:
                raise HTTPException(status_code=410, detail="This approval link has expired")

        if a["status"] != "pending":
            raise HTTPException(status_code=400, detail=f"Approval request is already {a['status']}")

        approval_id = a["id"]
        bound_email = (a.get("token_approver_email") or a.get("approver_email") or "").strip()
        if not bound_email:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No authorized approver is bound to this approval link.",
            )

        u = conn.execute(
            "select id, name, role, email from staff_users where lower(email) = lower(%s)",
            (bound_email,),
        ).fetchone()
        if not u or u["role"] not in ("approver", "admin"):
            if u:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Staff user {u['email']} has role '{u['role']}'. Only approvers and admins are authorized to decide approvals.",
                )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No authorized approver (with approver or admin role) found for this approval link.",
            )

        approver = dict(u)
        if a.get("token_approver_email"):
            conn.execute(
                "update approval_tokens set used_at = now() where token_hash = %s and used_at is null",
                (token_hash,),
            )

    return decide_approval(approval_id, body, approver)


@router.post("/reconcile")
def reconcile_approvals(current_user: dict = Depends(require_roles(["admin"]))):
    """Admin endpoint to reconcile any stranded waiting_for_approval tickets lacking active pending approvals."""
    from app.services.scheduler import reconcile_stranded_approvals

    email_jobs: list[dict] = []
    with pool.connection() as conn:
        reconciled = reconcile_stranded_approvals(conn, email_jobs=email_jobs, min_age_seconds=0)
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action="approvals_reconciled",
            status="ok",
            details={"count": len(reconciled), "tickets": reconciled},
        )
    for job in email_jobs:
        emailer.send_once(pool, **job)
    return {"ok": True, "reconciled_count": len(reconciled), "reconciled": reconciled}
