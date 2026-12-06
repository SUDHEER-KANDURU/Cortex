"""Job ownership checks shared by resource routes."""

from fastapi import Depends, HTTPException

from cortex.auth.domain.entities import User
from cortex.auth.presentation.dependencies import get_current_user
from cortex.jobs.application.use_cases import JobService
from cortex.jobs.domain.entities import Job
from cortex.jobs.infrastructure.dependencies import job_repository
from shared.exceptions import NotFoundError


async def require_job_owner(job_id: str, user: User = Depends(get_current_user)) -> Job:
    try:
        return await JobService(job_repository).get(job_id, owner_id=user.id)
    except NotFoundError as error:
        raise HTTPException(status_code=404, detail="Job not found") from error
