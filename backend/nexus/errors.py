class NexusError(Exception):
    """Base for failures the recovery engine knows how to classify."""

    kind = "internal"
    retryable = True


class ModelUnavailable(NexusError):
    kind = "model_unavailable"


class ModelTimeout(NexusError):
    kind = "model_timeout"


class RateLimited(NexusError):
    kind = "rate_limited"

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class InvalidOutput(NexusError):
    kind = "invalid_output"


class ToolFailure(NexusError):
    kind = "tool_failure"


class ToolTimeout(ToolFailure):
    kind = "tool_timeout"


class PermissionDenied(NexusError):
    kind = "permission_denied"
    retryable = False


class BudgetExceeded(NexusError):
    kind = "budget_exceeded"
    retryable = False


class StepLimit(NexusError):
    kind = "step_limit"


class VerificationRejected(NexusError):
    kind = "verification_rejected"


class NoAgentAvailable(NexusError):
    kind = "no_agent"
    retryable = False


class InvalidTransition(NexusError):
    kind = "invalid_transition"
    retryable = False


class ApprovalRequired(Exception):
    """Control flow: the task must wait for a human decision."""

    def __init__(self, approval_id: str):
        super().__init__(approval_id)
        self.approval_id = approval_id
