from dataclasses import dataclass
from datetime import datetime

@dataclass(frozen=True)
class ChargeFacts:
    """Verified facts about a single Stripe charge."""
    charge_id:str
    amount_cents:int        # original charge amount
    refunded_cents:int      # total refunded on this charge so far
    created_at:datetime     # payment timestamp (timezone-aware)
    period_start:datetime | None=None # billing period covered by this charge
    period_end:datetime | None=None

@dataclass(frozen=True)
class CustomerHistory:
    """Customer history loaded from our local database."""
    auto_refund_in_last_30_days:bool  # whether AI issued an auto refund in the last 30 days

@dataclass(frozen=True)
class Limits:
    """Snapshot of policy settings and today's auto-refund total."""
    auto_refund_limit_cents:int         # $50 = 5000 cents
    daily_cap_cents:int                 # $500 = 50000 cents
    auto_refunded_today_cents:int       # total auto-refunded by AI today
    ai_enabled:bool                     # kill switch
    watching_mode:bool                  # True = AI may only suggest
    auto_mode_for_case:bool             # whether auto mode is enabled for this use case