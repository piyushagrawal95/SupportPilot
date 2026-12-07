import hmac
import threading
import time
from collections import OrderedDict

import stripe
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from app.auth import current_user
from app.config import settings
from app.db import pool

stripe.api_key = settings.stripe_secret_key

router = APIRouter(tags=["billing"])

_BILLING_CACHE_TTL_SECONDS = 45.0
_BILLING_CACHE_MAX = 512
_CACHE_LOCK = threading.Lock()
_STATUS_CACHE: OrderedDict[str, tuple[float, dict]] = OrderedDict()
_SUMMARY_CACHE: OrderedDict[str, tuple[float, dict]] = OrderedDict()


def _cache_get(store: OrderedDict[str, tuple[float, dict]], user_id: str) -> dict | None:
    now = time.time()
    with _CACHE_LOCK:
        entry = store.get(user_id)
        if not entry:
            return None
        expires_at, payload = entry
        if now >= expires_at:
            store.pop(user_id, None)
            return None
        store.move_to_end(user_id)
        return dict(payload)


def _cache_set(store: OrderedDict[str, tuple[float, dict]], user_id: str, payload: dict) -> None:
    now = time.time()
    with _CACHE_LOCK:
        store[user_id] = (now + _BILLING_CACHE_TTL_SECONDS, dict(payload))
        store.move_to_end(user_id)
        while len(store) > _BILLING_CACHE_MAX:
            store.popitem(last=False)


def invalidate_billing_cache(user_id: str | None = None) -> None:
    """Clears cached Stripe status/summary for one user (or all users when None)."""
    with _CACHE_LOCK:
        if user_id is None:
            _STATUS_CACHE.clear()
            _SUMMARY_CACHE.clear()
        else:
            _STATUS_CACHE.pop(str(user_id), None)
            _SUMMARY_CACHE.pop(str(user_id), None)


def get_or_create_stripe_customer(user: dict) -> str:
    with pool.connection() as conn:
        conn.execute(
            "insert into customers(cloudnotes_user_id,email) values(%s::uuid,%s) on conflict (cloudnotes_user_id) do nothing",
            (user["id"], user["email"]),
        )

        row = conn.execute(
            "select id, stripe_customer_id from customers "
            "where cloudnotes_user_id = %s::uuid for update",
            (user["id"],),
        ).fetchone()

        if row["stripe_customer_id"]:
            return row["stripe_customer_id"]

        cust = stripe.Customer.create(
            email=user["email"],
            metadata={"cloudnotes_user_id": user["id"]},
            idempotency_key=f"create-customer-{user['id']}",
        )

        conn.execute("update customers set stripe_customer_id=%s where id=%s", (cust.id, row["id"]))

        return cust.id


@router.post("/checkout")
def create_checkout(user=Depends(current_user)):
    try:
        customer_id = get_or_create_stripe_customer(user)

        # A second subscription means being charged twice (the exact thing support has to undo).
        # "past_due" and "trialing" are still live subscriptions, so they block a new checkout too.
        for live_status in ("active", "trialing", "past_due"):
            if stripe.Subscription.list(customer=customer_id, status=live_status, limit=1).data:
                raise HTTPException(
                    status_code=409,
                    detail="You already have a subscription. If a payment failed, please update your card instead of subscribing again.",
                )

        session = stripe.checkout.Session.create(
            mode="subscription",
            customer=customer_id,
            line_items=[{"price": settings.stripe_price_id, "quantity": 1}],
            success_url=f"{settings.frontend_url}/?checkout=success",
            cancel_url=f"{settings.frontend_url}/?checkout=cancelled",
        )
    except stripe.StripeError:
        raise HTTPException(status_code=502, detail="Payment Provider error,please try again")

    invalidate_billing_cache(str(user["id"]))
    return {"url": session.url}


def _extract_period_end(sub) -> int | None:
    """Reads period end timestamp from top-level fields or items.data[0] (Stripe flexible billing)."""
    for attr in ("cancel_at", "current_period_end"):
        val = sub.get(attr) if isinstance(sub, dict) else getattr(sub, attr, None)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return int(val)
    items = sub.get("items") if isinstance(sub, dict) else getattr(sub, "items", None)
    data = items.get("data") if isinstance(items, dict) else getattr(items, "data", None)
    if isinstance(data, list) and data:
        first = data[0]
        val = first.get("current_period_end") if isinstance(first, dict) else getattr(first, "current_period_end", None)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return int(val)
    return None


@router.get("/status")
def get_billing_status(
    user=Depends(current_user),
    refresh: bool = Query(default=False),
):
    """Returns real subscription status from Stripe with a short per-user TTL cache.
    Never silently falls back to Free Tier on Stripe API errors."""
    uid = str(user["id"])
    force_refresh = refresh is True
    if not force_refresh:
        cached = _cache_get(_STATUS_CACHE, uid)
        if cached is not None:
            return cached

    with pool.connection() as conn:
        row = conn.execute(
            "select stripe_customer_id from customers where cloudnotes_user_id = %s::uuid",
            (user["id"],),
        ).fetchone()

    if not row or not row["stripe_customer_id"]:
        result = {
            "subscribed": False,
            "plan": "Free Tier",
            "price": "$0 / month",
            "billing_status": "none",
            "past_due": False,
            "cancel_at_period_end": False,
        }
        _cache_set(_STATUS_CACHE, uid, result)
        return result

    cust_id = row["stripe_customer_id"]
    try:
        subs = stripe.Subscription.list(customer=cust_id, limit=10)
    except stripe.StripeError:
        raise HTTPException(
            status_code=502,
            detail="Could not verify your subscription status with the payment provider. Please try again.",
        )

    # Prefer active > past_due > trialing so paying customers never appear as Free Tier
    by_priority = {"active": 0, "past_due": 1, "trialing": 2}
    matching = [s for s in (subs.data or []) if getattr(s, "status", None) in by_priority]
    matching.sort(key=lambda s: by_priority[s.status])

    if matching:
        sub = matching[0]
        is_past_due = sub.status == "past_due"
        result = {
            "subscribed": True,
            "plan": "CloudNotes Pro (Past Due)" if is_past_due else "CloudNotes Pro",
            "price": "$20 / month",
            "billing_status": sub.status,
            "past_due": is_past_due,
            "cancel_at_period_end": bool(getattr(sub, "cancel_at_period_end", False)),
            "current_period_end": _extract_period_end(sub),
        }
        _cache_set(_STATUS_CACHE, uid, result)
        return result

    result = {
        "subscribed": False,
        "plan": "Free Tier",
        "price": "$0 / month",
        "billing_status": "inactive",
        "past_due": False,
        "cancel_at_period_end": False,
    }
    _cache_set(_STATUS_CACHE, uid, result)
    return result


@router.get("/billing/summary")
def get_billing_summary(
    user=Depends(current_user),
    refresh: bool = Query(default=False),
):
    """Returns real masked Stripe billing details with per-user caching and single status lookup."""
    uid = str(user["id"])
    force_refresh = refresh is True
    if not force_refresh:
        cached_summary = _cache_get(_SUMMARY_CACHE, uid)
        if cached_summary is not None:
            return cached_summary

    status_info = get_billing_status(user, refresh=force_refresh)
    with pool.connection() as conn:
        row = conn.execute(
            "select stripe_customer_id from customers where cloudnotes_user_id = %s::uuid",
            (user["id"],),
        ).fetchone()
    if not row or not row["stripe_customer_id"]:
        summary = {**status_info, "recent_invoices": [], "payment_recovery_url": None}
        _cache_set(_SUMMARY_CACHE, uid, summary)
        return summary

    cust_id = row["stripe_customer_id"]
    recent_invoices = []
    recovery_url = None
    try:
        invs = stripe.Invoice.list(customer=cust_id, limit=5)
        for inv in (invs.data or []):
            st = getattr(inv, "status", None)
            hosted = getattr(inv, "hosted_invoice_url", None)
            if st in ("open", "uncollectible") and hosted and not recovery_url:
                recovery_url = hosted
            recent_invoices.append({
                "id": getattr(inv, "id", None),
                "amount_cents": getattr(inv, "amount_due", 0) or getattr(inv, "amount_paid", 0) or 0,
                "status": st,
                "created": getattr(inv, "created", None),
                "hosted_url": hosted,
            })
    except stripe.StripeError:
        pass
    summary = {
        **status_info,
        "recent_invoices": recent_invoices,
        "payment_recovery_url": recovery_url,
    }
    _cache_set(_SUMMARY_CACHE, uid, summary)
    return summary


class CacheInvalidateIn(BaseModel):
    user_id: str | None = None
    stripe_customer_id: str | None = None


@router.post("/billing/cache/invalidate")
def invalidate_billing_cache_endpoint(
    body: CacheInvalidateIn,
    x_internal_key: str | None = Header(default=None),
):
    """Internal endpoint so SupportPilot webhooks/actions can bust a customer's billing cache."""
    if not settings.supportpilot_key or not x_internal_key or not hmac.compare_digest(x_internal_key, settings.supportpilot_key):
        raise HTTPException(status_code=401, detail="Invalid internal key")

    uid = body.user_id
    if not uid and body.stripe_customer_id:
        with pool.connection() as conn:
            row = conn.execute(
                "select cloudnotes_user_id from customers where stripe_customer_id = %s limit 1",
                (body.stripe_customer_id,),
            ).fetchone()
            if row and row.get("cloudnotes_user_id"):
                uid = str(row["cloudnotes_user_id"])

    if uid:
        invalidate_billing_cache(uid)
    return {"ok": True, "invalidated_user_id": uid}
