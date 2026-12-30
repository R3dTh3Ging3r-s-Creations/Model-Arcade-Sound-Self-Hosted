"""Pure Q01 policy. Called only with eligible candidates from one resource pool."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DispatchCandidate:
    job_id: str
    position: int


@dataclass(frozen=True)
class DispatchDecision:
    candidate: DispatchCandidate | None
    next_priority_streak: int


def choose_dispatch(
    normal: DispatchCandidate | None,
    priority: DispatchCandidate | None,
    *,
    enabled: bool = False,
    priority_streak: int = 0,
) -> DispatchDecision:
    """Choose among oldest eligible jobs of each tier; never acquires resources.

    Before integration, the caller must commit the decision and pool streak
    atomically with a successful claim. A peek or failed claim spends no turn.
    """
    if type(priority_streak) is not int or not 0 <= priority_streak <= 2:
        raise ValueError("Invalid priority streak")
    if not enabled:
        return DispatchDecision(min(
            (c for c in (normal, priority) if c is not None),
            key=lambda c: c.position,
            default=None,
        ), 0)
    if normal is None:
        # No eligible normal work to protect. Reset after a successful claim;
        # preserve streak on no decision so a poll cannot spend/reset a turn.
        return DispatchDecision(priority, 0 if priority is not None else priority_streak)
    if priority is None or priority_streak == 2:
        return DispatchDecision(normal, 0)
    return DispatchDecision(priority, priority_streak + 1)


CREATOR_QUEUE_REASON = {
    "queued": "waiting_for_worker",
    "running": "rendering",
    "ready": "ready",
    "failed": "failed",
    "cancelled": "cancelled",
}
