"""Job domain entities — the core business objects.
Zero dependencies on frameworks, databases, or HTTP."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import uuid


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ArtifactType(str, Enum):
    FOLDER_STRUCTURE = "folder_structure"
    MODULE_BREAKDOWN = "module_breakdown"
    ARCHITECTURE_DIAGRAM = "architecture_diagram"
    DATABASE_SCHEMA = "database_schema"
    API_SPEC = "api_spec"
    LEARNING_PATH = "learning_path"
    INTERVIEW_QUESTIONS = "interview_questions"
    VIBE_CODE_DETECTION = "vibe_code_detection"
    ENGINEERING_REPORT = "engineering_report"


TERMINAL_STATUSES = {
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.CANCELLED,
}

STATUS_PREDECESSORS = {
    JobStatus.PENDING: frozenset(),
    JobStatus.RUNNING: frozenset({JobStatus.PENDING}),
    JobStatus.COMPLETED: frozenset({JobStatus.RUNNING}),
    JobStatus.FAILED: frozenset({JobStatus.PENDING, JobStatus.RUNNING}),
    JobStatus.CANCELLED: frozenset({JobStatus.PENDING, JobStatus.RUNNING}),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Job:
    repo_url: str
    artifact_type: ArtifactType
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: JobStatus = JobStatus.PENDING
    error_message: str | None = None
    options: dict[str, str] | None = None
    user_id: str | None = None  # Owner of the job — scopes list/get to a single account.
    # Live pipeline progress (P1-6): the human-readable stage currently running
    # (e.g. "Parsing source (2/5)") and a 0–100 percent estimate. These are
    # written by the orchestrator as each stage runs so the client can show
    # real progress instead of an opaque "running".
    progress_stage: str | None = None
    progress_percent: int = 0
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def is_terminal(self) -> bool:
        """Returns True if this job can no longer change status."""
        return self.status in TERMINAL_STATUSES

    def can_cancel(self) -> bool:
        """Returns True if this job can be cancelled."""
        return self.status in {JobStatus.PENDING, JobStatus.RUNNING}

    def can_retry(self) -> bool:
        """Returns True if this job can be retried."""
        return self.status == JobStatus.FAILED

    def mark_running(self) -> None:
        """Transition to RUNNING state."""
        self.status = JobStatus.RUNNING
        self.updated_at = _now()

    def mark_completed(self) -> None:
        """Transition to COMPLETED state."""
        self.status = JobStatus.COMPLETED
        self.updated_at = _now()

    def mark_failed(self, error_message: str) -> None:
        """Transition to FAILED state with an error message."""
        self.status = JobStatus.FAILED
        self.error_message = error_message
        self.updated_at = _now()

    def mark_cancelled(self) -> None:
        """Transition to CANCELLED state."""
        self.status = JobStatus.CANCELLED
        self.updated_at = _now()
