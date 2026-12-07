from dataclasses import dataclass
from enum import Enum  #Enumeration (helps us manage predefined values)

class Outcome(str,Enum):
    ALLOW="allow"
    NEEDS_APPROVAL="needs_approval"
    BLOCK="block"
    HUMAN_ONLY="human_only"

@dataclass(frozen=True)
class Decision:
    outcome:Outcome
    rule:str        # Policy rule identifier, e.g. "REFUND_WINDOW_7_DAYS"
    reason:str      # Human-readable explanation shown to staff or customers
    amount_cents:int = 0 # Refund amount allowed or suggested by policy