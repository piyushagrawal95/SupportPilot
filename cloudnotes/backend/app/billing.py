import stripe
from fastapi import APIRouter, Depends, HTTPException
from app.auth import current_user
from app.config import settings
from app.db import pool

stripe.api_key = settings.stripe_secret_key

router = APIRouter(tags=["billing"])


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
def get_billing_status(user=Depends(current_user)):
    """Returns real subscription status from Stripe including active, past_due, and trialing.
    Never silently falls back to Free Tier on Stripe API errors."""
    with pool.connection() as conn:
        row = conn.execute(
            "select stripe_customer_id from customers where cloudnotes_user_id = %s::uuid",
            (user["id"],),
        ).fetchone()

    if not row or not row["stripe_customer_id"]:
        return {
            "subscribed": False,
            "plan": "Free Tier",
            "price": "$0 / month",
            "billing_status": "none",
            "past_due": False,
            "cancel_at_period_end": False,
        }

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
        return {
            "subscribed": True,
            "plan": "CloudNotes Pro (Past Due)" if is_past_due else "CloudNotes Pro",
            "price": "$20 / month",
            "billing_status": sub.status,
            "past_due": is_past_due,
            "cancel_at_period_end": bool(getattr(sub, "cancel_at_period_end", False)),
            "current_period_end": _extract_period_end(sub),
        }

    return {
        "subscribed": False,
        "plan": "Free Tier",
        "price": "$0 / month",
        "billing_status": "inactive",
        "past_due": False,
        "cancel_at_period_end": False,
    }


@router.get("/billing/summary")
def get_billing_summary(user=Depends(current_user)):
    """Returns real masked Stripe billing details: subscription, latest invoices, failed invoice URL if past_due."""
    status_info = get_billing_status(user)
    with pool.connection() as conn:
        row = conn.execute(
            "select stripe_customer_id from customers where cloudnotes_user_id = %s::uuid",
            (user["id"],),
        ).fetchone()
    if not row or not row["stripe_customer_id"]:
        return {**status_info, "recent_invoices": [], "payment_recovery_url": None}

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
    return {
        **status_info,
        "recent_invoices": recent_invoices,
        "payment_recovery_url": recovery_url,
    }
