from datetime import timedelta

from app.domain.facts import ChargeFacts
from app.domain.policy import refundable_cents

# Charges of the same amount within this window are treated as duplicates
DUPLICATE_GAP=timedelta(minutes=10)

def find_duplicates(charges:list[ChargeFacts],gap:timedelta=DUPLICATE_GAP) -> list[ChargeFacts]:
    """Finds duplicate succeeded charges for a customer.
    Rule: matching amount within 10 minutes of the first charge in a cluster; skips charges already refunded in full."""
    duplicates:list[ChargeFacts]=[]
    by_amount:dict[int,list[ChargeFacts]]={}
    for c in charges:
        by_amount.setdefault(c.amount_cents,[]).append(c)

    for same_amount in by_amount.values():
        same_amount.sort(key=lambda c:c.created_at)
        original=None
        for c in same_amount:
            if original is None or c.created_at - original.created_at > gap:
                original =c # start a new cluster; keep this as the original charge
            else:
                duplicates.append(c)


    # Exclude charges that have already been fully refunded
    duplicates=[c for c in duplicates if refundable_cents(c)>0]
    return sorted(duplicates,key=lambda c:c.created_at)