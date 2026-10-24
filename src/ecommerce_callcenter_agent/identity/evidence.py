"""Evidence supplied by trusted host code, never parsed from an AgentRequest."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal


@dataclass(frozen=True)
class IdentityEvidence:
    session_id: str
    customer_ref: str
    source: Literal["trusted_adapter", "internal_demo"]
    expires_at: datetime

    def valid(self) -> bool:
        return (bool(self.session_id and self.customer_ref)
                and self.source in ("trusted_adapter", "internal_demo")
                and self.expires_at.tzinfo is not None
                and self.expires_at > datetime.now(timezone.utc))
