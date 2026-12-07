from datetime import datetime,timezone
import stripe
from app.core.config import settings
from app.domain.facts import ChargeFacts

stripe.api_key = settings.stripe_secret_key

class CustomerNotLinked(Exception):
    """Raised when a CloudNotes user does not yet have a Stripe customer record."""

def get_stripe_customer_id(conn,cloudnotes_user_id:str)->str:
    """Looks up the Stripe customer ID from the verified CloudNotes user UUID."""
    row=conn.execute("select stripe_customer_id from customers where cloudnotes_user_id=%s::uuid",(cloudnotes_user_id,)).fetchone()
    if not row or not row["stripe_customer_id"]:
        raise CustomerNotLinked(cloudnotes_user_id)
    return row["stripe_customer_id"]

def _plain(obj) -> dict:
    """Converts a Stripe API object to a plain dict across Stripe SDK versions."""
    return obj.to_dict() if hasattr(obj,"to_dict") else dict(obj)

def _ts(unix:int) -> datetime:
    return datetime.fromtimestamp(unix,tz=timezone.utc)

def find_period(charge:dict, invoices:list[dict]) -> tuple[datetime| None,datetime | None]:
    """Resolves the billing period covered by a charge from matching invoice line items."""
    pi=charge.get("payment_intent")
    inv_id=charge.get("invoice")
    for inv in invoices:
        matched = (
            (inv_id is not None and inv.get("id") == inv_id)
            or inv.get("charge") == charge["id"]
            or (pi is not None and inv.get("payment_intent") == pi)
        )
        if not matched:
            for p in (inv.get("payments") or {}).get("data", []):
                if pi is not None and (p.get("payment") or {}).get("payment_intent") == pi:
                    matched = True
                    break
        if not matched:
            continue
        lines = (inv.get("lines") or {}).get("data", [])
        if lines and lines[0].get("period"):
            per = lines[0]["period"]
            return _ts(per["start"]), _ts(per["end"])
    return None, None

def _num(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def sub_period(sub: dict) -> tuple[int | None, int | None]:
    """(period_start_ts, period_end_ts) of a subscription's CURRENT billing period.
    Old Stripe API versions keep these on the subscription, new ones (basil/clover) on items.data[0]."""
    start, end = _num(sub.get("current_period_start")), _num(sub.get("current_period_end"))
    if start is None or end is None:
        items = sub.get("items")
        data = items.get("data") if isinstance(items, dict) else None
        if isinstance(data, list) and data and isinstance(data[0], dict):
            start = start if start is not None else _num(data[0].get("current_period_start"))
            end = end if end is not None else _num(data[0].get("current_period_end"))
    return start, end


def _sub_unit_amount(sub: dict) -> int | None:
    items = sub.get("items")
    data = items.get("data") if isinstance(items, dict) else None
    if isinstance(data, list) and data and isinstance(data[0], dict):
        price = data[0].get("price") or {}
        unit = _num(price.get("unit_amount"))
        qty = _num(data[0].get("quantity")) or 1
        if unit is not None:
            return unit * qty
    return None


def period_from_subscriptions(charge: dict, subscriptions: list[dict] | None) -> tuple[datetime | None, datetime | None]:
    """Fallback when the invoice cannot be matched to the charge (new Stripe API versions removed
    invoice.charge / invoice.payment_intent). The payment that paid a billing period is created
    right at that period's start, for the same amount as the plan. Deliberately strict, so a
    one-off manual payment is never given a billing period (that would unlock a 'partial refund')."""
    created = _num(charge.get("created"))
    if created is None:
        return None, None
    for sub in subscriptions or []:
        start, end = sub_period(sub)
        if start is None or end is None or end <= start:
            continue
        if not (start - 86400 <= created <= start + 3 * 86400):
            continue
        unit = _sub_unit_amount(sub)
        if unit is not None and unit != charge.get("amount"):
            continue
        return _ts(start), _ts(end)
    return None, None


def charge_to_facts(charge:dict,invoices:list[dict],subscriptions:list[dict]|None=None) -> ChargeFacts:
    start,end=find_period(charge,invoices)
    if start is None and subscriptions:
        start,end=period_from_subscriptions(charge,subscriptions)
    return ChargeFacts(
        charge_id=charge["id"],
        amount_cents=charge["amount"],
        refunded_cents=charge.get("amount_refunded",0),
        created_at=_ts(charge["created"]),
        period_start=start,
        period_end=end
    )


def fetch_charge_facts(stripe_customer_id: str) -> list[ChargeFacts]:
    """Fetches SUCCEEDED charges (newest-first) directly from Stripe for this customer.
    Never relies on customer-supplied claims."""
    charges = [_plain(c) for c in stripe.Charge.list(customer=stripe_customer_id, limit=100).data]
    invoices = _list_invoices(stripe_customer_id)

    good = [c for c in charges
            # verify the charge belongs to this Stripe customer
            if c.get("status") == "succeeded" and c.get("paid", False) and c.get("customer") == stripe_customer_id]

    # Subscriptions are only needed when some charge could not be matched to an invoice period.
    subscriptions: list[dict] | None = None
    if any(find_period(c, invoices) == (None, None) for c in good):
        try:
            subscriptions = [_plain(s) for s in stripe.Subscription.list(
                customer=stripe_customer_id, status="all", limit=20).data]
        except stripe.StripeError:
            subscriptions = None

    facts = [charge_to_facts(c, invoices, subscriptions) for c in good]
    return sorted(facts, key=lambda f: f.created_at, reverse=True)


def _list_invoices(stripe_customer_id: str) -> list[dict]:
    """Invoices of this customer. Newer API versions only return the payment link when `payments`
    is expanded; older versions refuse that expand, so fall back to the plain list."""
    try:
        data = stripe.Invoice.list(customer=stripe_customer_id, limit=100, expand=["data.payments"]).data
    except stripe.InvalidRequestError:
        data = stripe.Invoice.list(customer=stripe_customer_id, limit=100).data
    return [_plain(i) for i in data]


def fetch_account_summary(conn, cloudnotes_user_id: str | None) -> str:
    """Returns a short read-only summary of THIS logged-in customer's Stripe plan and latest payment
    for general/plan questions. Strictly bound to authenticated cloudnotes_user_id."""
    if not cloudnotes_user_id:
        return "Plan: Not signed in / unknown."
    try:
        scid = get_stripe_customer_id(conn, cloudnotes_user_id)
    except CustomerNotLinked:
        return "Plan: Starter Free Tier ($0/month, up to 10 notes). No Stripe subscription linked yet."

    parts: list[str] = []
    try:
        subs = [_plain(s) for s in stripe.Subscription.list(customer=scid, limit=5).data]
        priority = {"active": 0, "past_due": 1, "trialing": 2, "canceled": 3}
        subs.sort(key=lambda s: priority.get(s.get("status", ""), 99))
        if subs:
            sub = subs[0]
            st = sub.get("status", "unknown")
            cancel_end = sub.get("cancel_at_period_end", False)
            end_ts = sub_period(sub)[1]
            end_str = _ts(end_ts).strftime("%Y-%m-%d") if end_ts else "unknown"
            if st in ("active", "trialing"):
                note = f"scheduled to cancel on {end_str}" if cancel_end else f"renews on {end_str}"
                parts.append(f"Current Plan: CloudNotes Pro ($20/month), status={st}, {note}.")
            elif st == "past_due":
                parts.append(f"Current Plan: CloudNotes Pro ($20/month), status=past_due (latest renewal payment failed; billing period ends {end_str}).")
            else:
                parts.append(f"Current Plan: Starter Free Tier (previous Pro subscription status={st}).")
        else:
            parts.append("Current Plan: Starter Free Tier ($0/month, no active paid subscription).")
    except Exception:
        parts.append("Subscription status could not be loaded from Stripe right now.")

    try:
        charges = [_plain(c) for c in stripe.Charge.list(customer=scid, limit=3).data]
        succeeded = [c for c in charges if c.get("customer") == scid and c.get("status") == "succeeded" and c.get("paid", False)]
        if succeeded:
            latest = succeeded[0]
            amt = latest["amount"] / 100
            ref_amt = latest.get("amount_refunded", 0) / 100
            dt = _ts(latest["created"]).strftime("%Y-%m-%d")
            ref_txt = f", ${ref_amt:.2f} refunded" if ref_amt > 0 else ""
            parts.append(f"Latest succeeded payment: ${amt:.2f} on {dt}{ref_txt}.")
    except Exception:
        pass

    return " ".join(parts)