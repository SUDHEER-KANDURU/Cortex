"""Evidence-backed answers to specific repository investigation questions."""

import re

from cortex.graph.domain.entities import GraphEdge, GraphNode, NodeType, RelationshipType
from cortex.reasoning.domain.answer import (
    AnswerSection, Claim, CortexAnswer, Epistemic, Evidence, validate_answer,
)
from cortex.reasoning.domain.entities import RepositoryUnderstanding


INVESTIGATIVE_INTENTS = {"entry_point", "data_flow", "complexity", "debugging"}


def investigate(
    intent: str,
    question: str,
    understanding: RepositoryUnderstanding,
    nodes: list[GraphNode],
    edges: list[GraphEdge],
) -> CortexAnswer:
    """Build claims from indexed nodes and actual relationships."""
    files = {
        str(node.properties.get("path", node.label)): (
            int(node.properties["lines"]) if node.properties.get("lines") else None
        )
        for node in nodes if node.node_type is NodeType.FILE
    }
    by_id = {node.id: node for node in nodes}
    paths = {node.id: str(node.properties.get("file", "")) for node in nodes}
    claims: list[Claim] = []

    def evidence(node_id: str) -> Evidence | None:
        path = paths.get(node_id, "")
        if path not in files:
            return None
        line = by_id[node_id].properties.get("line")
        return Evidence(path, line_start=line if isinstance(line, int) and line > 0 else None, node_id=node_id)

    def add(text: str, node_ids: list[str], epistemic: Epistemic = Epistemic.FACT) -> None:
        citations = [evidence(node_id) for node_id in node_ids]
        if all(citations):
            claims.append(Claim(text, epistemic, [citation for citation in citations if citation]))

    words = set(re.findall(r"[\w./-]+", question.casefold()))
    def mentioned(value: str) -> bool:
        return bool(value and value.casefold() in words)

    if intent == "entry_point":
        entries = understanding.entry_points
        matched = [entry for entry in entries if mentioned(entry.label) or mentioned(entry.route)]
        for entry in (matched or entries)[:6]:
            route = f" ({entry.method} {entry.route})" if entry.route else ""
            add(f"`{entry.label}` is an indexed entry point{route}.", [entry.node_id])
    elif intent == "data_flow":
        flows = understanding.data_flows
        matched = [flow for flow in flows if mentioned(flow.entry_point) or any(mentioned(step.symbol) for step in flow.steps)]
        for flow in (matched or flows)[:3]:
            ids = {step.node_id for step in flow.steps}
            for edge in edges:
                if edge.relationship is RelationshipType.CALLS and edge.source_id in ids and edge.target_id in ids:
                    source, target = by_id[edge.source_id], by_id[edge.target_id]
                    add(f"In {flow.name}, the static graph links `{source.label}` to `{target.label}` as a call.",
                        [source.id, target.id], Epistemic.INFERENCE)
                    if len(claims) >= 8:
                        break
    elif intent == "complexity":
        measured = [node for node in nodes if isinstance(node.properties.get("cyclomatic"), int)]
        matched = [node for node in measured if mentioned(node.label)]
        for node in sorted(matched or measured, key=lambda n: (-int(n.properties["cyclomatic"]), n.id))[:6]:
            add(f"`{node.label}` has a measured cyclomatic complexity of {node.properties['cyclomatic']}.", [node.id])
    else:
        matched_ids = {node.id for node in nodes if mentioned(node.label) or mentioned(paths[node.id])}
        for edge in edges:
            if edge.relationship is RelationshipType.CALLS and matched_ids.intersection((edge.source_id, edge.target_id)):
                if edge.source_id not in by_id or edge.target_id not in by_id:
                    continue
                source, target = by_id[edge.source_id], by_id[edge.target_id]
                add(f"Inspect the indexed call from `{source.label}` to `{target.label}`.", [source.id, target.id], Epistemic.INFERENCE)
                if len(claims) >= 6:
                    break

    title = {"entry_point": "Entry points", "data_flow": "Traced calls",
             "complexity": "Measured complexity", "debugging": "Debugging evidence"}[intent]
    summary = ("These observations come from the analyzed repository."
               if claims else "The analyzed graph has no matching evidence for this question.")
    answer = CortexAnswer(intent, title, summary, [AnswerSection(title, claims)] if claims else [],
                          0.65 if claims else 0.0,
                          "Static analysis cannot establish runtime execution order or the cause of an error.")
    errors = validate_answer(answer, source_files=files, node_files=paths)
    if errors:
        return CortexAnswer(intent, title, "No matching evidence could be verified.")
    return answer
