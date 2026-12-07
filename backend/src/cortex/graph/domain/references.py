"""Reference records — every source reference that did NOT become a graph edge.

The knowledge graph only contains edges for references that resolved to an
internal node (a wrong edge is worse than a missing one). Everything else is
recorded here instead of being dropped, so coverage metrics can be honest and
the UI can show exactly what was external, ambiguous or unresolved.

Each source reference is represented exactly once: either as a resolved
internal edge (see ``GraphEdge.properties``: ``source_file``, ``source_line``,
``resolution_reason``, ``confidence``, ``reference_count``) or as one
:class:`GraphReference` here, never both.

Zero dependencies on frameworks or infrastructure.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import Enum


class Resolution(str, Enum):
    """Outcome of resolving one reference."""

    RESOLVED_INTERNAL = "RESOLVED_INTERNAL"  # becomes an edge, never a row here
    RESOLVED_EXTERNAL = "RESOLVED_EXTERNAL"  # stdlib / third-party / builtin
    AMBIGUOUS = "AMBIGUOUS"  # several internal candidates, none chosen
    UNRESOLVED = "UNRESOLVED"  # looks internal, no target found


class ReferenceKind(str, Enum):
    CALL = "CALL"
    IMPORT = "IMPORT"
    INHERIT = "INHERIT"


#: Resolutions that may be stored as a GraphReference row.
NON_EDGE_RESOLUTIONS = frozenset(
    {Resolution.RESOLVED_EXTERNAL, Resolution.AMBIGUOUS, Resolution.UNRESOLVED}
)


def make_reference_id(
    job_id: str,
    source_node_id: str,
    kind: ReferenceKind,
    target_name: str,
    source_line: int | None,
) -> str:
    """Deterministic id: the same occurrence always gets the same id."""
    raw = f"{job_id}|{source_node_id}|{kind.value}|{target_name}|{source_line or 0}"
    return "ref_" + hashlib.sha256(raw.encode()).hexdigest()[:20]


@dataclass(frozen=True)
class GraphReference:
    """One reference occurrence that is not an internal graph edge."""

    id: str
    job_id: str
    source_node_id: str
    source_file: str
    source_line: int | None
    kind: ReferenceKind
    target_name: str
    resolution: Resolution
    reason: str
    #: Sorted internal candidates (``file::qualified_name``); AMBIGUOUS only.
    candidates: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.resolution not in NON_EDGE_RESOLUTIONS:
            raise ValueError(
                f"GraphReference cannot hold resolution {self.resolution.value}; "
                "resolved internal references are graph edges"
            )
        if self.resolution is Resolution.AMBIGUOUS and len(self.candidates) < 2:
            raise ValueError("AMBIGUOUS reference needs at least two candidates")
        if self.resolution is not Resolution.AMBIGUOUS and self.candidates:
            raise ValueError("only AMBIGUOUS references carry candidates")
        if not self.reason:
            raise ValueError("a reference must carry a resolution reason")
        if self.source_line is not None and self.source_line < 1:
            raise ValueError("source_line is 1-based")
