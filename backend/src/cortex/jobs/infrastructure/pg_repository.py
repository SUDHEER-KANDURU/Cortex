"""SQLite/PostgreSQL job repository using SQLAlchemy async engine."""

from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
)
from sqlalchemy import select, update, func
from cortex.db import get_engine
from cortex.jobs.domain.entities import Job, JobStatus, ArtifactType, STATUS_PREDECESSORS
from cortex.jobs.domain.interfaces import AbstractJobRepository
from cortex.schema.models import JobModel
from shared.exceptions import NotFoundError, InfrastructureError, ValidationError
import structlog
from shared.github_url import parse_github_url, repository_key

logger = structlog.get_logger()


def _model_to_entity(model: JobModel) -> Job:
    return Job(
        id=model.id,
        repo_url=model.repo_url,
        artifact_type=ArtifactType(model.artifact_type),
        status=JobStatus(model.status),
        error_message=model.error_message,
        options=model.options,
        user_id=model.user_id,
        progress_stage=model.progress_stage,
        progress_percent=model.progress_percent or 0,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _entity_to_model(job: Job) -> JobModel:
    return JobModel(
        id=job.id,
        repo_url=job.repo_url,
        artifact_type=job.artifact_type.value,
        status=job.status.value,
        error_message=job.error_message,
        options=job.options,
        user_id=job.user_id,
        progress_stage=job.progress_stage,
        progress_percent=job.progress_percent,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


class PostgresJobRepository(AbstractJobRepository):
    """Works with both SQLite (dev) and PostgreSQL (production).
    Set DATABASE_URL in .env to switch backends."""

    def __init__(self, database_url: str) -> None:
        # Use the shared engine singleton — avoids creating a separate
        # connection pool for every repository that points at the same DB.
        self._engine = get_engine(database_url)
        # Fix 2 — use async_sessionmaker instead of deprecated sessionmaker
        self._session_factory = async_sessionmaker(
            self._engine,
            expire_on_commit=False,
        )

    async def save(self, job: Job) -> Job:
        async with self._session_factory() as session:
            try:
                model = _entity_to_model(job)
                session.add(model)
                await session.commit()
                await session.refresh(model)
                logger.info("job_saved", job_id=job.id)
                return _model_to_entity(model)
            except Exception as e:
                await session.rollback()
                raise InfrastructureError(f"Failed to save job {job.id}: {e}")

    async def get_by_id(self, job_id: str) -> Job | None:
        async with self._session_factory() as session:
            result = await session.execute(
                select(JobModel).where(JobModel.id == job_id)
            )
            model = result.scalar_one_or_none()
            return _model_to_entity(model) if model else None

    async def get_all(self, user_id: str | None = None) -> list[Job]:
        async with self._session_factory() as session:
            stmt = select(JobModel).order_by(JobModel.created_at.desc())
            if user_id is not None:
                stmt = stmt.where(JobModel.user_id == user_id)
            result = await session.execute(stmt)
            return [_model_to_entity(m) for m in result.scalars().all()]

    async def get_by_status(
        self, status: JobStatus, user_id: str | None = None
    ) -> list[Job]:
        async with self._session_factory() as session:
            stmt = (
                select(JobModel)
                .where(JobModel.status == status.value)
                .order_by(JobModel.created_at.desc())
            )
            if user_id is not None:
                stmt = stmt.where(JobModel.user_id == user_id)
            result = await session.execute(stmt)
            return [_model_to_entity(m) for m in result.scalars().all()]

    async def get_by_repo_url(
        self, repo_url: str, user_id: str | None = None
    ) -> list[Job]:
        key = repository_key(repo_url)
        stored_url = func.lower(JobModel.repo_url)
        try:
            parse_github_url(repo_url)
        except ValueError:
            matches = func.rtrim(stored_url, "/") == key
        else:
            www_key = key.replace("https://github.com/", "https://www.github.com/", 1)
            matches = stored_url.in_(
                [base + suffix for base in (key, www_key) for suffix in ("", "/", ".git", ".git/")]
            )
        async with self._session_factory() as session:
            stmt = (
                select(JobModel)
                .where(matches)
                .order_by(JobModel.created_at.desc())
            )
            if user_id is not None:
                stmt = stmt.where(JobModel.user_id == user_id)
            result = await session.execute(stmt)
            return [_model_to_entity(m) for m in result.scalars() if repository_key(m.repo_url) == key]

    async def get_by_artifact_type(self, artifact_type: ArtifactType) -> list[Job]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(JobModel).where(
                    JobModel.artifact_type == artifact_type.value
                )
            )
            return [_model_to_entity(m) for m in result.scalars().all()]

    async def update_status(
        self,
        job_id: str,
        status: JobStatus,
        error_message: str | None = None,
        *,
        expected_statuses: tuple[JobStatus, ...],
        expected_updated_at: datetime | None = None,
    ) -> Job:
        async with self._session_factory() as session:
            try:
                values: dict = {
                    "status": status.value,
                    "updated_at": datetime.now(timezone.utc),  # Fix 1
                }
                if error_message is not None:
                    values["error_message"] = error_message

                allowed_from = STATUS_PREDECESSORS[status].intersection(expected_statuses)
                statement = update(JobModel).where(
                    JobModel.id == job_id,
                    JobModel.status.in_([item.value for item in allowed_from]),
                )
                if expected_updated_at is not None:
                    statement = statement.where(JobModel.updated_at == expected_updated_at)
                result = await session.execute(statement.values(**values).returning(JobModel))
                model = result.scalar_one_or_none()
                if model is not None:
                    job = _model_to_entity(model)
                    await session.commit()
                    return job

                current = await session.get(JobModel, job_id)
                if current is None:
                    raise NotFoundError(f"Job not found: {job_id}")
                if current.status == status.value:
                    return _model_to_entity(current)
                raise ValidationError(f"Job changed before transition to {status.value}")

            except (NotFoundError, ValidationError):
                raise
            except Exception as e:
                await session.rollback()
                raise InfrastructureError(f"Failed to update job {job_id}: {e}")

    async def update_progress(
        self, job_id: str, stage: str, percent: int
    ) -> None:
        """Persist live progress for a running job.

        Best-effort: progress is a UX signal, not a state transition, so a
        failure here must never abort the pipeline. Clamps percent to 0–100.
        """
        percent = max(0, min(100, int(percent)))
        async with self._session_factory() as session:
            try:
                await session.execute(
                    update(JobModel)
                    .where(JobModel.id == job_id, JobModel.status == JobStatus.RUNNING.value)
                    .values(
                        progress_stage=stage,
                        progress_percent=percent,
                        updated_at=datetime.now(timezone.utc),
                    )
                )
                await session.commit()
            except Exception as e:
                await session.rollback()
                logger.warning("job_progress_update_failed", job_id=job_id, error=str(e))

    async def delete(self, job_id: str) -> None:
        async with self._session_factory() as session:
            try:
                result = await session.execute(
                    select(JobModel).where(JobModel.id == job_id)
                )
                model = result.scalar_one_or_none()
                if not model:
                    raise NotFoundError(f"Job not found: {job_id}")
                await session.delete(model)
                await session.commit()
            except NotFoundError:
                raise
            except Exception as e:
                await session.rollback()
                raise InfrastructureError(f"Failed to delete job {job_id}: {e}")

    async def count_by_status(
        self, user_id: str | None = None
    ) -> dict[JobStatus, int]:
        """Fix 3 — proper GROUP BY COUNT query instead of full table scan.
        Scoped to a single user when user_id is provided."""
        async with self._session_factory() as session:
            stmt = (
                select(JobModel.status, func.count(JobModel.id))
                .group_by(JobModel.status)
            )
            if user_id is not None:
                stmt = stmt.where(JobModel.user_id == user_id)
            result = await session.execute(stmt)
            counts: dict[JobStatus, int] = {s: 0 for s in JobStatus}
            for status_val, count in result.all():
                counts[JobStatus(status_val)] = count
            return counts
