"""Diagram honesty: determinism, edge evidence, layer reasons, truncation."""

import json

from cortex.pipeline.infrastructure.architecture_diagram_generator import (
    ArchitectureDiagramGenerator,
)
from cortex.pipeline.infrastructure.ast_parser import ASTParser
from cortex.pipeline.infrastructure.graph_builder import GraphBuilder
from cortex.pipeline.infrastructure.layered_diagram_generator import (
    MAX_SYSTEM_NODES,
    LayeredDiagramGenerator,
    _classify_layer_with_reason,
)


def _graph(files: dict[str, str]):
    parser = ASTParser()
    parsed = [parser.parse(src, path) for path, src in files.items()]
    return GraphBuilder("job-diagram-0001", "https://github.com/x/proj").build(parsed)


def _layered_repo():
    return {
        "app/api/routes.py": "from app.services.users import make\n\ndef route():\n    return make()\n",
        "app/services/users.py": "from app.domain.models import User\n\ndef make():\n    return User()\n",
        "app/domain/models.py": "class User:\n    pass\n",
        "app/db/repo.py": "from app.domain.models import User\n\ndef load():\n    return User()\n",
    }


def test_system_view_is_byte_identical_across_runs():
    outputs = {
        json.dumps(LayeredDiagramGenerator(_graph(_layered_repo())).generate_system_view("proj").to_dict(), sort_keys=False)
        for _ in range(3)
    }
    assert len(outputs) == 1


def test_architecture_markdown_is_deterministic():
    a = ArchitectureDiagramGenerator().generate(_graph(_layered_repo()), "proj")
    b = ArchitectureDiagramGenerator().generate(_graph(_layered_repo()), "proj")
    assert a == b


def test_aggregated_edges_carry_file_and_line_evidence():
    view = LayeredDiagramGenerator(_graph(_layered_repo())).generate_system_view("proj").to_dict()
    edge = next(e for e in view["edges"] if e["evidence"])
    ev = edge["evidence"][0]
    assert ev["file"].startswith("app/") and ev["line"] == 1
    assert ev["relationship"] == "IMPORTS" and ev["target"].startswith("app/")
    assert len(edge["evidence"]) <= 3


def test_layers_state_which_keywords_decided_them():
    view = LayeredDiagramGenerator(_graph(_layered_repo())).generate_system_view("proj")
    by_label = {n.label: n for n in view.nodes}
    assert by_label["services"].layer == "Application"
    assert "services" in by_label["services"].layer_reason
    layer, reason = _classify_layer_with_reason(["weird/zzz/qqq.py"])
    assert layer == "Other" and "no layer keyword" in reason


def test_small_repo_is_not_truncated_and_says_so():
    d = LayeredDiagramGenerator(_graph(_layered_repo())).generate_system_view("proj").to_dict()
    assert d["truncated"] is False
    assert d["shownNodes"] == d["totalNodes"] == len(d["nodes"])
    assert d["shownEdges"] == d["totalEdges"]


def test_large_repo_groups_stay_near_target_and_truncation_is_disclosed():
    files = {}
    for g in range(40):  # 40 packages x 8 files = 320 files
        for f in range(8):
            nxt = (g + 1) % 40
            files[f"pkg{g:02d}/m{f}.py"] = f"from pkg{nxt:02d}.m{f} import x\n\ndef x():\n    return {f}\n"
    d = LayeredDiagramGenerator(_graph(files)).generate_system_view("big").to_dict()
    assert d["shownNodes"] <= MAX_SYSTEM_NODES
    assert d["truncated"] is True
    assert d["totalNodes"] == 40 and d["omittedNodes"] == 40 - d["shownNodes"]
    assert d["shownEdges"] + d["omittedEdges"] == d["totalEdges"]
    md = ArchitectureDiagramGenerator().generate(_graph(files), "big")
    assert f"Outside this view: {d['omittedNodes']} modules" in md


def test_vendor_directories_are_reported_as_excluded():
    files = _layered_repo()
    files["node_modules/dep/index.py"] = "def d():\n    return 1\n"
    view = LayeredDiagramGenerator(_graph(files)).generate_system_view("proj")
    assert view.excluded_files == 1
    assert "node_modules" not in {n.label for n in view.nodes}
    assert "Excluded on purpose" in ArchitectureDiagramGenerator().generate(_graph(files), "proj")


def test_module_view_discloses_external_dependency_cap():
    files = {f"mod{i}/a.py": "def f():\n    return 1\n" for i in range(12)}
    files["hub/a.py"] = "".join(f"from mod{i}.a import f as f{i}\n" for i in range(12)) + "\ndef g():\n    return 1\n"
    gen = LayeredDiagramGenerator(_graph(files))
    d = gen.generate_module_detail("hub", "proj").to_dict()
    ext = [n for n in d["nodes"] if n["type"] == "external"]
    assert len(ext) == 8
    assert d["truncated"] is True and d["omittedNodes"] == 4
