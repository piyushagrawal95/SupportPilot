from datetime import datetime,timezone
import stripe
from app.core.config import settings
from app.domain.facts import ChargeFacts

stripe.api_key = settings.stripe_secret_key

class CustomerNotLinked(Exception):
    """Is cloudnotes user ka Stripe customer abhi bana nahi h"""

def get_stripe_customer_id(conn,cloudnotes_user_id:str)->str:
    """Login (JWT) se aayi user id se Stripe customer nikalta hai"""
    row=conn.execute("select stripe_customer_id from customers where cloudnotes_user_id=%s::uuid",(cloudnotes_user_id,)).fetchone()
    if not row or not row["stripe_customer_id"]:
        raise CustomerNotLinked(cloudnotes_user_id)
    return row["stripe_customer_id"]

def _plain(obj) -> dict:
    """Stripe object ko plain dict banata hai (naye stripe versions m object dict nahi hota)"""
    return obj.to_dict() if hasattr(obj,"to_dict") else dict(obj)

def _ts(unix:int) -> datetime:
    return datetime.fromtimestamp(unix,tz=timezone.utc)

def find_period(charge:dict, invoices:list[dict]) -> tuple[datetime| None,datetime | None]:
    """Charge kis billing period ki thi?Invoice ki line se period milta hai"""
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

def charge_to_facts(charge:dict,invoices:list[dict]) -> ChargeFacts:
    start,end=find_period(charge,invoices)
    return ChargeFacts(
        charge_id=charge["id"],
        amount_cents=charge["amount"],
        refunded_cents=charge.get("amount_refunded",0),
        created_at=_ts(charge["created"]),
        period_start=start,
        period_end=end
    )


def fetch_charge_facts(stripe_customer_id: str) -> list[ChargeFacts]:
    """Stripe se is customer ke SUCCEEDED charges (naye pehle) laata hai.
    Customer ke shabdon pe kuch nahi, sirf Stripe ka data."""
    charges = [_plain(c) for c in stripe.Charge.list(customer=stripe_customer_id, limit=100).data]
    invoices = [_plain(i) for i in stripe.Invoice.list(customer=stripe_customer_id, limit=100).data]

    facts = []
    for c in charges:
        if c.get("status") != "succeeded" or not c.get("paid", False):
            continue
        # double check: charge sach me isi customer ka hai
        if c.get("customer") != stripe_customer_id:
            continue
        facts.append(charge_to_facts(c, invoices))
    return sorted(facts, key=lambda f: f.created_at, reverse=True)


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
            end_ts = sub.get("current_period_end")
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