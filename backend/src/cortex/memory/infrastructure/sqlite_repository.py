"""SQLite repository memory repository using SQLAlchemy async engine.

Works with both SQLite (dev) and PostgreSQL (production) via
DATABASE_URL — same pattern as jobs/artifacts/chat repositories.
"""

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)
from sqlalchemy import select, delete, func, text
from cortex.db import get_engine
from shared.github_url import repository_key
from cortex.jobs.domain.entities import JobStatus
from cortex.memory.domain.entities import RepositorySummary, RepositoryFact
from cortex.memory.domain.interfaces import AbstractMemoryRepository
from cortex.schema.models import RepositorySummaryModel, RepositoryFactModel, JobModel
from shared.exceptions import InfrastructureError
import structlog

logger = structlog.get_logger()


def _summary_key(repo_url: str, owner_id: str | None) -> str:
    key = repository_key(repo_url)
    return f"owner:{owner_id}|{key}" if owner_id is not None else key


def _summary_model_to_entity(model: RepositorySummaryModel) -> RepositorySummary:
    return RepositorySummary(
        id=model.id,
        repo_url=model.repo_url.split("|", 1)[1] if model.repo_url.startswith("owner:") else model.repo_url,
        repo_name=model.repo_name,
        last_job_id=model.last_job_id,
        analysis_count=model.analysis_count,
        overall_score=model.overall_score,
        overall_grade=model.overall_grade,
        dominant_language=model.dominant_language,
        total_files=model.total_files,
        total_classes=model.total_classes,
        total_functions=model.total_functions,
        headline=model.headline,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _fact_model_to_entity(model: RepositoryFactModel) -> RepositoryFact:
    return RepositoryFact(
        id=model.id,
        repo_url=model.repo_url,
        job_id=model.job_id,
        category=model.category,
        text=model.text,
        source_symbol=model.source_symbol,
        source_file=model.source_file,
        created_at=model.created_at,
    )


class SQLiteMemoryRepository(AbstractMemoryRepository):
    """Works with both SQLite (dev) and PostgreSQL (production).
    Set DATABASE_URL in .env to switch backends."""

    def __init__(self, database_url: str) -> None:
        self._engine = get_engine(database_url)
        self._session_factory = async_sessionmaker(
            self._engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    async def get_summary_by_repo_url(self, repo_url: str, owner_id: str | None = None) -> RepositorySummary | None:
        async with self._session_factory() as db:
            result = await db.execute(
                select(RepositorySummaryModel).where(
                    func.lower(RepositorySummaryModel.repo_url) == _summary_key(repo_url, owner_id).lower()
                ).order_by(RepositorySummaryModel.updated_at.desc(), RepositorySummaryModel.id).limit(1)
            )
            model = result.scalars().first()
            return _summary_model_to_entity(model) if model else None

    async def save_summary(self, summary: RepositorySummary, owner_id: str | None = None) -> RepositorySummary:
        async with self._session_factory() as db:
            try:
                # Serialize this read/modify/write against concurrent SQLite writers.
                await db.execute(text("BEGIN IMMEDIATE"))
                incoming = await db.get(JobModel, summary.last_job_id)
                if incoming is None or incoming.user_id != owner_id or repository_key(incoming.repo_url) != repository_key(summary.repo_url):
                    raise InfrastructureError("Summary job is no longer available")
                summary.analysis_count = (await db.scalar(
                    select(func.count()).select_from(JobModel).where(
                        func.lower(JobModel.repo_url) == repository_key(summary.repo_url),
                        JobModel.user_id == owner_id,
                        JobModel.status == JobStatus.COMPLETED.value,
                    )
                )) or 1
                existing = await db.execute(
                    select(RepositorySummaryModel).where(
                        func.lower(RepositorySummaryModel.repo_url) == _summary_key(summary.repo_url, owner_id).lower()
                    ).order_by(RepositorySummaryModel.updated_at.desc(), RepositorySummaryModel.id).limit(1)
                )
                model = existing.scalars().first()
                if model is not None and model.last_job_id != incoming.id:
                    previous = await db.get(JobModel, model.last_job_id)
                    if previous is not None and (previous.created_at, previous.id) > (incoming.created_at, incoming.id):
                        model.analysis_count = summary.analysis_count
                        stored = _summary_model_to_entity(model)
                        await db.commit()
                        return stored

                if model is None:
                    model = RepositorySummaryModel(
                        id=summary.id,
                        repo_url=_summary_key(summary.repo_url, owner_id),
                        repo_name=summary.repo_name,
                        last_job_id=summary.last_job_id,
                        analysis_count=summary.analysis_count,
                        overall_score=summary.overall_score,
                        overall_grade=summary.overall_grade,
                        dominant_language=summary.dominant_language,
                        total_files=summary.total_files,
                        total_classes=summary.total_classes,
                        total_functions=summary.total_functions,
                        headline=summary.headline,
                        created_at=summary.created_at,
                        updated_at=summary.updated_at,
                    )
                    db.add(model)
                else:
                    model.last_job_id = summary.last_job_id
                    model.analysis_count = summary.analysis_count
                    model.overall_score = summary.overall_score
                    model.overall_grade = summary.overall_grade
                    model.dominant_language = summary.dominant_language
                    model.total_files = summary.total_files
                    model.total_classes = summary.total_classes
                    model.total_functions = summary.total_functions
                    model.headline = summary.headline
                    model.updated_at = summary.updated_at

                await db.commit()
                logger.info(
                    "repository_summary_saved",
                    repo_url=summary.repo_url,
                    analysis_count=summary.analysis_count,
                )
                return summary
            except Exception as e:
                await db.rollback()
                raise InfrastructureError(
                    f"Failed to save repository summary for {summary.repo_url}: {e}"
                ) from e

    async def list_summaries(self, limit: int = 50, owner_id: str | None = None) -> list[RepositorySummary]:
        async with self._session_factory() as db:
            result = await db.execute(
                select(RepositorySummaryModel)
                .join(JobModel, JobModel.id == RepositorySummaryModel.last_job_id)
                .where(JobModel.user_id == owner_id)
                .where(RepositorySummaryModel.repo_url.startswith(f"owner:{owner_id}|", autoescape=True) if owner_id is not None else ~RepositorySummaryModel.repo_url.startswith("owner:"))
                .order_by(RepositorySummaryModel.updated_at.desc())
                .limit(limit)
            )
            return [_summary_model_to_entity(m) for m in result.scalars().all()]

    async def add_facts(self, facts: list[RepositoryFact]) -> None:
        if not facts:
            return
        async with self._session_factory() as db:
            try:
                # Clear existing facts for this job to prevent duplicates on retry
                job_id = facts[0].job_id
                repo_url = facts[0].repo_url
                await db.execute(text("BEGIN IMMEDIATE"))
                if await db.get(JobModel, job_id) is None:
                    return
                await db.execute(
                    delete(RepositoryFactModel)
                    .where(RepositoryFactModel.job_id == job_id)
                )

                for fact in facts:
                    db.add(
                        RepositoryFactModel(
                            id=fact.id,
                            repo_url=fact.repo_url,
                            job_id=fact.job_id,
                            category=fact.category,
                            text=fact.text,
                            source_symbol=fact.source_symbol,
                            source_file=fact.source_file,
                            created_at=fact.created_at,
                        )
                    )
                await db.commit()
                logger.info(
                    "repository_facts_added",
                    repo_url=repo_url,
                    count=len(facts),
                )
            except Exception as e:
                await db.rollback()
                raise InfrastructureError(
                    f"Failed to save {len(facts)} repository facts: {e}"
                ) from e

    async def get_facts_for_repo(self, repo_url: str, owner_id: str | None = None) -> list[RepositoryFact]:
        async with self._session_factory() as db:
            result = await db.execute(
                select(RepositoryFactModel)
                .join(JobModel, JobModel.id == RepositoryFactModel.job_id)
                .where(func.lower(RepositoryFactModel.repo_url) == repository_key(repo_url), JobModel.user_id == owner_id)
                .order_by(RepositoryFactModel.created_at.desc())
                .limit(50)  # Cap at 50 most recent facts per repo
            )
            return [_fact_model_to_entity(m) for m in result.scalars().all()]

    async def search_facts(
        self, query_keywords: list[str], repo_url: str | None = None, limit: int = 10, owner_id: str | None = None
    ) -> list[RepositoryFact]:
        """Keyword search over stored facts. Scores by number of matched
        keywords found in the fact text, symbol, or file path — same
        approach as ContextRetriever's graph-node scoring, applied here
        to persisted facts instead of live graph nodes."""
        async with self._session_factory() as db:
            query = select(RepositoryFactModel).join(JobModel, JobModel.id == RepositoryFactModel.job_id).where(JobModel.user_id == owner_id)
            if repo_url:
                query = query.where(func.lower(RepositoryFactModel.repo_url) == repository_key(repo_url))
            result = await db.execute(query)
            all_facts = result.scalars().all()

            scored: list[tuple[int, RepositoryFactModel]] = []
            for model in all_facts:
                text_lower = model.text.lower()
                symbol_lower = (model.source_symbol or "").lower()
                file_lower = (model.source_file or "").lower()
                score = 0
                for kw in query_keywords:
                    if kw in symbol_lower:
                        score += 3
                    if kw in text_lower:
                        score += 2
                    if kw in file_lower:
                        score += 1
                if score > 0:
                    scored.append((score, model))

            scored.sort(key=lambda pair: pair[0], reverse=True)
            return [_fact_model_to_entity(m) for _, m in scored[:limit]]