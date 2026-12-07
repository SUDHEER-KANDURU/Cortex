"""Render the interactive architecture projection as Markdown and Mermaid."""

from html import escape

from cortex.pipeline.infrastructure.graph_builder import GraphBuildResult
from cortex.pipeline.infrastructure.layered_diagram_generator import LayeredDiagramGenerator


class ArchitectureDiagramGenerator:
    def generate(self, graph: GraphBuildResult, repo_name: str) -> str:
        view = LayeredDiagramGenerator(graph).generate_system_view(repo_name)
        lines = [f"# Architecture - {repo_name}", ""]
        if not view.nodes:
            return "\n".join([*lines, "No code structure detected."])
        lines.extend([
            "Module layers are inferred from repository structure.",
            f"Shown: {len(view.nodes)} modules and {len(view.edges)} dependencies. "
            f"Outside this view: {view.omitted_nodes} modules and {view.omitted_edges} dependencies.",
            *(
                [f"Excluded on purpose (vendor/build directories): {view.excluded_files} files."]
                if view.excluded_files else []
            ),
            "",
            "```mermaid",
            "flowchart LR",
        ])
        aliases = {node.id: f"n{index}" for index, node in enumerate(view.nodes)}
        for node in view.nodes:
            label = escape(node.label).replace(chr(10), " ").replace(chr(13), " ")
            lines.append(f'    {aliases[node.id]}["{label}"]')
        for edge in view.edges:
            arrow = "<-->" if "↔" in edge.label else "-->"
            lines.append(f"    {aliases[edge.source]} {arrow}|{edge.weight}| {aliases[edge.target]}")
        lines.append("```")
        return "\n".join(lines)
