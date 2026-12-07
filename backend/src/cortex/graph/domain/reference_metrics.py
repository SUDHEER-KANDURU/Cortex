"""Honest reference-resolution metrics (pure, deterministic).

Internal references are those that point at code inside the repository. The
internal resolution rate is ``internal_resolved / internal_total`` and is
``None`` (not 100%) when there are no internal references. External references
(stdlib, third-party packages, builtins) are counted separately and never
inflate the internal rate.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from cortex.graph.domain.references import GraphReference, Resolution


@dataclass(frozen=True)
class ReferenceMetrics:
    internal_resolved: int = 0
    internal_ambiguous: int = 0
    internal_unresolved: int = 0
    external: int = 0
    #: References skipped because a per-function or parser cap was hit.
    not_analyzed_cap: int = 0
    coverage_gaps: int = 0

    @property
    def internal_total(self) -> int:
        return self.internal_resolved + self.internal_ambiguous + self.internal_unresolved

    @property
    def internal_resolution_rate(self) -> float | None:
        total = self.internal_total
        if total <= 0:
            return None
        return self.internal_resolved / total

    def as_dict(self) -> dict[str, int | float | None]:
        rate = self.internal_resolution_rate
        return {
            "internal_resolved": self.internal_resolved,
            "internal_ambiguous": self.internal_ambiguous,
            "internal_unresolved": self.internal_unresolved,
            "internal_total": self.internal_total,
            "external_references": self.external,
            "references_not_analyzed_cap": self.not_analyzed_cap,
            "coverage_gaps": self.coverage_gaps,
            "internal_resolution_rate": None if rate is None else round(rate, 4),
        }


def compute_reference_metrics(
    resolved_internal: int,
    references: Iterable[GraphReference],
    not_analyzed_cap: int = 0,
    coverage_gaps: int = 0,
) -> ReferenceMetrics:
    """Combine resolved-internal edge references with non-edge references.

    ``resolved_internal`` counts references that became edges (plus any that
    resolved to their own source and so produced no edge). Each reference is in
    exactly one of the two inputs, so nothing is double counted.
    """
    ambiguous = unresolved = external = 0
    for ref in references:
        if ref.resolution is Resolution.AMBIGUOUS:
            ambiguous += 1
        elif ref.resolution is Resolution.UNRESOLVED:
            unresolved += 1
        elif ref.resolution is Resolution.RESOLVED_EXTERNAL:
            external += 1
    return ReferenceMetrics(
        internal_resolved=max(0, int(resolved_internal)),
        internal_ambiguous=ambiguous,
        internal_unresolved=unresolved,
        external=external,
        not_analyzed_cap=max(0, int(not_analyzed_cap)),
        coverage_gaps=max(0, int(coverage_gaps)),
    )
