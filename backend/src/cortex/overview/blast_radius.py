"""Blast Radius — "What happens if I change this?"

Given a node (file, class, function, module), computes:
  1. Direct dependents (nodes that directly import/call this)
  2. Transitive dependents (all nodes reachable via reverse dependency edges)
  3. Affected modules (which modules are impacted)
  4. Affected tests (which tests exercise this code)
  5. Risk assessment (based on count + coupling + complexity)

Uses ONLY graph relationships — no fabrication.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from cortex.graph.domain.entities import GraphNode, GraphEdge, NodeType, RelationshipType
from cortex.graph.domain.references import GraphReference, Resolution
import structlog

logger = structlog.get_logger()

# Edge types that represent "depends on" direction (target depends on source)
_DEPENDENCY_EDGES = {
    RelationshipType.IMPORTS,
    RelationshipType.DEPENDS_ON,
    RelationshipType.CALLS,
    RelationshipType.INHERITS,
    RelationshipType.IMPLEMENTS,
}


@dataclass
class BlastRadiusNode:
    """A node affected by a change, with distance from origin."""
    id: str
    label: str
    node_type: str
    file_path: str
    distance: int  # hops from the changed node
    relationship: str  # how it's connected
    source_file: str = ""
    source_line: int | None = None


@dataclass
class PossibleDependent:
    """An ambiguous reference that may point at the changed target."""

    source_node_id: str
    source_label: str
    source_file: str
    source_line: int | None
    target_name: str
    candidates: list[str] = field(default_factory=list)


@dataclass
class BlastRadiusResult:
    """Complete blast radius analysis for a node."""
    # The target node being changed
    target_id: str
    target_label: str
    target_type: str
    target_file: str
    # Impact
    direct_dependents: list[BlastRadiusNode] = field(default_factory=list)
    transitive_dependents: list[BlastRadiusNode] = field(default_factory=list)
    affected_modules: list[str] = field(default_factory=list)
    affected_tests: list[BlastRadiusNode] = field(default_factory=list)
    possible_additional_dependents: list[PossibleDependent] = field(default_factory=list)
    # Risk assessment
    risk_level: str = "low"  # low, medium, high, critical
    risk_score: int = 0
    risk_factors: list[str] = field(default_factory=list)
    # Graph path evidence
    impact_paths: list[list[str]] = field(default_factory=list)
    max_depth: int = 4
    shown_dependents: int = 0
    total_dependents: int = 0
    total_direct_dependents: int = 0
    total_transitive_dependents: int = 0
    total_affected_tests: int = 0
    omitted_by_depth: int = 0
    omitted_by_cap: int = 0
    dependents_cap: int = 500


class BlastRadiusAnalyzer:
    """Computes the blast radius for a node using graph traversal.

    The analysis uses reverse dependency edges to find all nodes
    that would be affected by a change to the target node.
    """

    def analyze(
        self,
        target_node: GraphNode,
        all_nodes: list[GraphNode],
        all_edges: list[GraphEdge],
        max_depth: int = 4,
        references: list[GraphReference] | None = None,
        max_dependents: int = 500,
    ) -> BlastRadiusResult:
        """Compute the full blast radius for a target node."""
        result = BlastRadiusResult(
            target_id=target_node.id,
            target_label=target_node.label,
            target_type=target_node.node_type.value,
            target_file=str(target_node.properties.get("file", target_node.properties.get("path", ""))),
            max_depth=max(0, max_depth),
            dependents_cap=max(1, max_dependents),
        )

        # Build indices
        node_map = {n.id: n for n in all_nodes}

        # Build reverse dependency index: who depends on X?
        # If A IMPORTS B, then A depends on B. So if B changes, A is affected.
        reverse_deps: dict[str, list[tuple[str, str, str, int | None]]] = defaultdict(list)  # target_id → [(source_id, rel)]
        for edge in all_edges:
            if edge.relationship in _DEPENDENCY_EDGES:
                # source depends on target, so target's change affects source
                reverse_deps[edge.target_id].append((
                    edge.source_id,
                    edge.relationship.value,
                    str(edge.properties.get("source_file", "") or ""),
                    int(edge.properties["source_line"])
                    if isinstance(edge.properties.get("source_line"), int) else None,
                ))
        for dependents in reverse_deps.values():
            dependents.sort(key=lambda item: (item[0], item[1], item[2], item[3] or 0))

        # Also consider: if we're changing a file, all symbols IN that file are also changed
        # If changing a class, methods in that class are affected downstream
        contains_children: dict[str, list[str]] = defaultdict(list)
        contained_by: dict[str, str] = {}
        for edge in all_edges:
            if edge.relationship == RelationshipType.CONTAINS:
                contains_children[edge.source_id].append(edge.target_id)
                contained_by[edge.target_id] = edge.source_id

        # Expand the target to include its children (a file change affects all its functions/classes)
        seeds = {target_node.id}
        if target_node.node_type in (NodeType.FILE, NodeType.MODULE, NodeType.CLASS):
            for child_id in contains_children.get(target_node.id, []):
                seeds.add(child_id)
                # Also include grandchildren (class → methods)
                for grandchild_id in contains_children.get(child_id, []):
                    seeds.add(grandchild_id)

        # BFS all reachable dependents so depth and cap disclosures can report
        # totals instead of silently hiding nodes.
        visited: set[str] = set(seeds)
        current_layer = seeds.copy()
        depth = 0

        while current_layer:
            depth += 1
            next_layer: set[str] = set()

            for node_id in sorted(current_layer):
                for dependent_id, rel, evidence_file, evidence_line in reverse_deps.get(node_id, []):
                    if dependent_id in visited:
                        continue
                    visited.add(dependent_id)
                    next_layer.add(dependent_id)

                    dep_node = node_map.get(dependent_id)
                    if not dep_node:
                        continue

                    blast_node = BlastRadiusNode(
                        id=dependent_id,
                        label=dep_node.label,
                        node_type=dep_node.node_type.value,
                        file_path=str(dep_node.properties.get("file", dep_node.properties.get("path", ""))),
                        distance=depth,
                        relationship=rel,
                        source_file=evidence_file,
                        source_line=evidence_line,
                    )

                    # Categorize
                    if dep_node.node_type == NodeType.TEST:
                        result.affected_tests.append(blast_node)
                    elif depth == 1:
                        result.direct_dependents.append(blast_node)
                    else:
                        result.transitive_dependents.append(blast_node)

            current_layer = next_layer

        confirmed = result.direct_dependents + result.transitive_dependents + result.affected_tests
        confirmed.sort(key=lambda item: (item.distance, item.file_path, item.label, item.id))
        result.total_dependents = len(confirmed)
        result.total_direct_dependents = sum(
            1 for item in confirmed if item.distance == 1 and item.node_type != NodeType.TEST.value
        )
        result.total_transitive_dependents = sum(
            1 for item in confirmed if item.distance > 1 and item.node_type != NodeType.TEST.value
        )
        result.total_affected_tests = sum(1 for item in confirmed if item.node_type == NodeType.TEST.value)
        within_depth = [item for item in confirmed if item.distance <= result.max_depth]
        result.omitted_by_depth = result.total_dependents - len(within_depth)
        shown = within_depth[:result.dependents_cap]
        result.omitted_by_cap = len(within_depth) - len(shown)
        result.shown_dependents = len(shown)
        result.direct_dependents = [item for item in shown if item.distance == 1 and item.node_type != NodeType.TEST.value]
        result.transitive_dependents = [item for item in shown if item.distance > 1 and item.node_type != NodeType.TEST.value]
        result.affected_tests = [item for item in shown if item.node_type == NodeType.TEST.value]

        # Ambiguous references remain separate from confirmed dependents.
        target_nodes = [node_map[node_id] for node_id in seeds if node_id in node_map]
        target_paths = {
            str(item.properties.get("file", item.properties.get("path", ""))).replace("\\", "/")
            for item in target_nodes
        }
        target_labels = {item.label for item in target_nodes}
        for reference in references or []:
            if reference.resolution is not Resolution.AMBIGUOUS:
                continue
            whole_file_target = target_node.node_type in {NodeType.FILE, NodeType.MODULE}
            if not any(
                candidate.split("::", 1)[-1].split(".")[-1] in target_labels
                or (
                    whole_file_target
                    and candidate.split("::", 1)[0].replace("\\", "/") in target_paths
                )
                for candidate in reference.candidates
            ):
                continue
            source_node = node_map.get(reference.source_node_id)
            result.possible_additional_dependents.append(PossibleDependent(
                source_node_id=reference.source_node_id,
                source_label=source_node.label if source_node else reference.target_name,
                source_file=reference.source_file,
                source_line=reference.source_line,
                target_name=reference.target_name,
                candidates=list(reference.candidates),
            ))
        result.possible_additional_dependents.sort(
            key=lambda item: (item.source_file, item.source_line or 0, item.target_name, item.source_node_id)
        )

        # Find affected modules
        module_names: set[str] = set()
        module_ids = {node.id for node in all_nodes if node.node_type == NodeType.MODULE}
        for node in confirmed:
            if node.node_type == NodeType.TEST.value:
                continue
            parent = contained_by.get(node.id)
            visited_parents: set[str] = set()
            while parent and parent not in visited_parents:
                visited_parents.add(parent)
                if parent in module_ids:
                    module_names.add(node_map[parent].label)
                    break
                parent = contained_by.get(parent)
        result.affected_modules = sorted(module_names)

        # Compute risk assessment
        result.risk_score, result.risk_level, result.risk_factors = self._assess_risk(
            target_node, result, all_nodes
        )

        # Build impact paths (up to 3 representative paths)
        result.impact_paths = self._build_impact_paths(
            target_node, result.direct_dependents[:3], node_map, reverse_deps
        )

        return result

    def _assess_risk(
        self,
        target: GraphNode,
        result: BlastRadiusResult,
        all_nodes: list[GraphNode],
    ) -> tuple[int, str, list[str]]:
        """Compute risk score and level from blast radius metrics."""
        score = 0
        factors: list[str] = []

        # Direct dependents
        direct_count = result.total_direct_dependents
        if direct_count >= 10:
            score += 40
            factors.append(f"{direct_count} direct dependents (critical hub)")
        elif direct_count >= 5:
            score += 25
            factors.append(f"{direct_count} direct dependents (widely used)")
        elif direct_count >= 2:
            score += 10
            factors.append(f"{direct_count} direct dependents")

        # Transitive reach
        transitive_count = result.total_transitive_dependents
        if transitive_count >= 20:
            score += 30
            factors.append(f"{transitive_count} transitive dependents (deep impact)")
        elif transitive_count >= 10:
            score += 20
            factors.append(f"{transitive_count} transitive dependents")
        elif transitive_count >= 3:
            score += 10
            factors.append(f"{transitive_count} transitive dependents")

        # Affected tests. Their count is factual; absence of a represented test
        # dependency is not proof that source code lacks tests.
        test_count = result.total_affected_tests
        if test_count >= 5:
            score += 10
            factors.append(f"{test_count} tests would need verification")
        # Module spread
        module_count = len(result.affected_modules)
        if module_count >= 4:
            score += 15
            factors.append(f"Impacts {module_count} modules (cross-cutting change)")
        elif module_count >= 2:
            score += 5
            factors.append(f"Impacts {module_count} modules")

        # Target complexity
        complexity = int(target.properties.get("cyclomatic", 0) or 0)
        if complexity >= 15:
            score += 10
            factors.append(f"Target has high complexity ({complexity})")

        # Determine level
        if score >= 60:
            level = "critical"
        elif score >= 40:
            level = "high"
        elif score >= 20:
            level = "medium"
        else:
            level = "low"

        return min(score, 100), level, factors

    def _build_impact_paths(
        self,
        target: GraphNode,
        direct_deps: list[BlastRadiusNode],
        node_map: dict[str, GraphNode],
        reverse_deps: dict[str, list[tuple[str, str, str, int | None]]],
    ) -> list[list[str]]:
        """Build representative impact paths from target → affected nodes."""
        paths: list[list[str]] = []

        for dep in direct_deps[:3]:
            path = [target.label, f"—[{dep.relationship}]→", dep.label]
            # Try to extend one more hop
            for next_id, rel, _evidence_file, _evidence_line in reverse_deps.get(dep.id, [])[:1]:
                next_node = node_map.get(next_id)
                if next_node:
                    path.extend([f"—[{rel}]→", next_node.label])
            paths.append(path)

        return paths
