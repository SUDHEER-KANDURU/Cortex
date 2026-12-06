"""Wire the default production pipeline stages."""

from cortex.pipeline.application.orchestrator import PipelineOrchestrator


def build_default_pipeline() -> PipelineOrchestrator:
    """Build the default pipeline with all five stages in order."""

    from cortex.pipeline.infrastructure.stages import (
        GitHubFetchStage,
        ASTParseStage,
        VibeDetectStage,
        GraphBuildStage,
        ArtifactGenerateStage,
    )

    return PipelineOrchestrator(stages=[
        GitHubFetchStage(),
        ASTParseStage(),
        VibeDetectStage(),
        GraphBuildStage(),
        ArtifactGenerateStage(),
    ])