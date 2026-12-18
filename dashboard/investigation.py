"""V3 alert context shared by V4, V5 and V6, plus synthetic rehearsal fixtures.

time_seconds is the first second of the flagged hour. The alert becomes available
at that hour's end; selecting an alert does not move the shared simulation clock.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class InvestigationContext:
    entity_type: str
    entity_id: str
    time_seconds: int

    def __post_init__(self) -> None:
        if self.entity_type not in ("user", "host"):
            raise ValueError("Entity type must be user or host")
        if not isinstance(self.entity_id, str) or not self.entity_id.strip():
            raise ValueError("Entity ID must be a non-empty string")
        if isinstance(self.time_seconds, bool) or not isinstance(self.time_seconds, int) or self.time_seconds < 1:
            raise ValueError("Relative time must be a positive integer in seconds")


def synthetic_alerts() -> dict[str, InvestigationContext]:
    """Return invented alert selections that refer to the V4 fixture."""
    return {
        "Mock alert A · user U_SYN_01 · relative second 86401": InvestigationContext("user", "U_SYN_01", 86401),
        "Mock alert B · host C_SYN_03 · relative second 90001": InvestigationContext("host", "C_SYN_03", 90001),
    }
