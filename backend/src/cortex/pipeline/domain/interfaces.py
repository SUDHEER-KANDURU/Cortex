"""Pipeline stage interface — every stage implements this."""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cortex.pipeline.application.orchestrator import PipelineContext


class AbstractPipelineStage(ABC):
    """A single step in the analysis pipeline.
    Takes a context, does its work, returns the updated context."""

    @abstractmethod
    async def execute(self, context: "PipelineContext") -> "PipelineContext":
        """Execute this stage. Never raises — errors go into context."""
        ...