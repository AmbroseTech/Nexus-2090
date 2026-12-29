import random
from dataclasses import dataclass

from nexus.errors import NexusError, RateLimited

FALLBACK_KINDS = {"model_unavailable", "model_timeout"}


@dataclass(frozen=True)
class Decision:
    action: str  # retry | reassign | dead_letter
    delay_s: float
    reason: str
    fallback_model: bool = False


def backoff(attempt: int, base: float, cap: float, jitter: float | None = None) -> float:
    """Exponential, capped, with up to 25% jitter so parallel tasks do not retry in step."""
    j = random.random() if jitter is None else jitter  # noqa: S311
    return round(min(cap, base * 2 ** max(0, attempt - 1)) * (1 + 0.25 * j), 3)


def decide(
    err: NexusError, attempt: int, max_attempts: int, has_alternative: bool, base: float, cap: float
) -> Decision:
    if not err.retryable:
        return Decision("dead_letter", 0, f"{err.kind} cannot be fixed by retrying")
    if attempt >= max_attempts:
        return Decision("dead_letter", 0, f"{attempt} attempts used")
    delay = backoff(attempt, base, cap)
    if isinstance(err, RateLimited) and err.retry_after:
        delay = max(delay, min(err.retry_after, cap))
    if err.kind in FALLBACK_KINDS:
        return Decision("retry", delay, f"{err.kind}: retry on a fallback model", fallback_model=True)
    if has_alternative and (err.kind in ("step_limit", "invalid_output") or attempt >= 2):
        return Decision("reassign", delay, f"{err.kind}: a different agent will try")
    return Decision("retry", delay, f"{err.kind}: retry with the failure as feedback")
