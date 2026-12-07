"""Unit tests for the symbol table and deterministic resolver (Task 4, Req 3)."""

from cortex.graph.domain.entities import NodeType, RelationshipType
from cortex.pipeline.infrastructure.ast_parser import (
    ASTParser,
    Language,
    ParsedClass,
    ParsedFile,
    ParsedFunction,
    ParsedImport,
)
from cortex.pipeline.infrastructure.graph_builder import GraphBuilder
from cortex.pipeline.infrastructure.symbol_table import SymbolTable, path_aliases_from_file_contents

# ── Helpers ──────────────────────────────────────────────────────────────────


def _fn(name, file_path, line=1, calls=None, parent_class=None):
    return ParsedFunction(
        name=name,
        file_path=file_path,
        line_start=line,
        line_end=line,
        is_method=parent_class is not None,
        parent_class=parent_class,
        calls=calls or [],
    )


def _cls(name, file_path, line=1, methods=None):
    return ParsedClass(
        name=name,
        file_path=file_path,
        line_start=line,
        line_end=line + 10,
        methods=methods or [],
    )


def _file(path, functions=None, classes=None, imports=None):
    return ParsedFile(
        path=path,
        language=Language.PYTHON,
        functions=functions or [],
        classes=classes or [],
        imports=imports or [],
        line_count=20,
    )


# ── SymbolTable construction (Req 3.1) ─────────────────────────────────────────


def test_table_indexes_qualified_names_and_module_paths() -> None:
    files = [
        _file(
            "pkg/service.py",
            functions=[_fn("handle", "pkg/service.py")],
            classes=[
                _cls(
                    "Service",
                    "pkg/service.py",
                    methods=[_fn("run", "pkg/service.py", parent_class="Service")],
                )
            ],
        )
    ]
    table = SymbolTable.from_parsed_files(files)

    # Qualified method name resolves to the method's file.
    target = table.resolve("Service.run", from_file="other.py")
    assert target is not None
    assert target.file == "pkg/service.py"
    assert target.qualified_name == "Service.run"

    # Module path is indexed for import resolution.
    imp = table.resolve_import("pkg.service", from_file="other.py")
    assert imp is not None
    assert imp.file == "pkg/service.py"


# ── Call resolution scopes (Req 3.2) ───────────────────────────────────────────


def test_resolve_prefers_same_class_self_method() -> None:
    method = _fn("save", "a.py", parent_class="Repo")
    # A same-named free function elsewhere must NOT win over self.save.
    other = _fn("save", "b.py")
    files = [
        _file("a.py", classes=[_cls("Repo", "a.py", methods=[method])]),
        _file("b.py", functions=[other]),
    ]
    table = SymbolTable.from_parsed_files(files)

    target = table.resolve("self.save", from_file="a.py", parent_class="Repo")
    assert target is not None
    assert target.file == "a.py"
    assert target.qualified_name == "Repo.save"


def test_receiver_resolves_self_and_cls_to_own_class_method() -> None:
    files = [_file("a.py", classes=[
        _cls("Repo", "a.py", methods=[_fn("save", "a.py", parent_class="Repo")]),
        _cls("Other", "a.py", methods=[_fn("save", "a.py", parent_class="Other")]),
    ])]
    table = SymbolTable.from_parsed_files(files)
    outcome = table.resolve_detailed("save", "a.py", parent_class="Repo", receiver="self")
    assert outcome.target is not None and outcome.target.qualified_name == "Repo.save"
    assert outcome.reason == "receiver_same_class" and outcome.confidence == 1.0


def test_imported_module_alias_is_scoped_to_that_module():
    files = [
        _file("pkg/mod.py", functions=[_fn("save", "pkg/mod.py")]),
        _file("pkg/other.py", functions=[_fn("save", "pkg/other.py")]),
        _file("pkg/use.py", imports=[ParsedImport("pkg.mod", alias="alias")]),
    ]
    table = SymbolTable.from_parsed_files(files)
    outcome = table.resolve_detailed("save", "pkg/use.py", receiver="alias")
    assert outcome.target is not None and outcome.target.file == "pkg/mod.py"
    assert outcome.reason == "receiver_imported_module"


def test_local_instance_receiver_resolves_class_method():
    files = [
        _file("a.py", classes=[_cls("Alpha", "a.py", methods=[
            _fn("save", "a.py", parent_class="Alpha")
        ])]),
        _file("b.py", classes=[_cls("Beta", "b.py", methods=[
            _fn("save", "b.py", parent_class="Beta")
        ])]),
        _file("caller.py"),
    ]
    outcome = SymbolTable.from_parsed_files(files).resolve_detailed(
        "save", "caller.py", receiver="item", local_instances={"item": "Alpha"}
    )
    assert outcome.target is not None and outcome.target.qualified_name == "Alpha.save"
    assert outcome.reason == "receiver_local_instance"


def test_unknown_and_chained_receivers_keep_duplicate_methods_ambiguous():
    files = [
        _file("a.py", classes=[_cls("Alpha", "a.py", methods=[
            _fn("save", "a.py", parent_class="Alpha")
        ])]),
        _file("b.py", classes=[_cls("Beta", "b.py", methods=[
            _fn("save", "b.py", parent_class="Beta")
        ])]),
        _file("caller.py"),
    ]
    table = SymbolTable.from_parsed_files(files)
    assert table.resolve_detailed("save", "caller.py", receiver="unknown").reason == "multiple_candidates"
    chained = table.resolve_detailed("save", "caller.py", receiver="factory()")
    assert chained.target is None and chained.reason == "multiple_candidates"
    assert len(chained.candidates) == 2


def test_ast_parser_keeps_receiver_and_call_line_per_occurrence():
    parsed = ASTParser().parse(
        "class Store:\n    def save(self): pass\n"
        "    def run(self):\n        first = Store()\n"
        "        first.save()\n        unknown.save()\n        make().save()\n",
        "store.py",
    )
    run = next(fn for fn in parsed.all_functions() if fn.name == "run")
    details = [(c.name, c.receiver) for c in run.call_references]
    assert ("save", "first") in details
    assert ("save", "unknown") in details
    assert ("save", "make()") in details
    assert run.local_instances["first"] == "Store"
    assert all(c.line > 0 for c in run.call_references)


def test_ast_parser_uses_parameter_annotations_for_receiver_resolution():
    parsed = ASTParser().parse(
        "class Store:\n    def save(self): pass\n"
        "def run(service: Store):\n    service.save()\n",
        "store.py",
    )
    run = next(fn for fn in parsed.functions if fn.name == "run")
    assert run.local_instances["service"] == "Store"
    outcome = SymbolTable.from_parsed_files([parsed]).resolve_detailed(
        "save", "store.py", receiver="service", local_instances=run.local_instances
    )
    assert outcome.target is not None
    assert outcome.target.qualified_name == "Store.save"
    assert outcome.reason == "receiver_local_instance"


def test_parser_tracks_instance_attribute_types_from_parameters_and_constructors():
    parsed = ASTParser().parse(
        "class Worker:\n"
        "    def __init__(self, repository: Store):\n"
        "        self.repository = repository\n"
        "        self.owned = Store()\n"
        "        self.annotated_instance: Store = Store()\n"
        "    def run(self):\n"
        "        self.repository.save()\n"
        "        self.owned.save()\n",
        "worker.py",
    )
    worker = parsed.classes[0]
    assert worker.attribute_types["repository"] == "Store"
    assert worker.attribute_types["owned"] == "Store"
    assert worker.attribute_types["annotated_instance"] == "Store"
    table = SymbolTable.from_parsed_files([
        _file("worker.py", classes=[worker]),
        _file("store.py", classes=[_cls("Store", "store.py", methods=[
            _fn("save", "store.py", parent_class="Store")
        ])]),
    ])
    for attr in ("repository", "owned", "annotated_instance"):
        result = table.resolve_detailed(
            "save", "worker.py", parent_class="Worker", receiver=f"self.{attr}"
        )
        assert result.target is not None
        assert result.target.qualified_name == "Store.save"


def test_class_level_annotation_tracks_attribute_type():
    parsed = ASTParser().parse(
        "class Worker:\n"
        "    repository: Store\n"
        "    def run(self):\n        self.repository.save()\n",
        "worker.py",
    )
    assert parsed.classes[0].attribute_types["repository"] == "Store"
    table = SymbolTable.from_parsed_files([
        _file("worker.py", classes=parsed.classes),
        _file("store.py", classes=[_cls("Store", "store.py", methods=[
            _fn("save", "store.py", parent_class="Store")
        ])]),
    ])
    result = table.resolve_detailed(
        "save", "worker.py", parent_class="Worker", receiver="self.repository"
    )
    assert result.target is not None
    assert result.target.qualified_name == "Store.save"


def test_builtin_container_receivers_are_external_and_not_internal_edges():
    source = (
        "class Service:\n"
        "    def get(self): pass\n"
        "class UsesContainers:\n"
        "    annotated: dict\n"
        "    def __init__(self):\n"
        "        self.mapping = {}\n"
        "        self.items = list()\n"
        "        self.values = set()\n"
        "        self.lookup = defaultdict(list)\n"
        "        self.sequence = []\n"
        "    def run(self):\n"
        "        local = dict()\n"
        "        local.get('x')\n"
        "        self.mapping.get('x')\n"
        "        self.items.clear()\n"
        "        self.values.add(1)\n"
        "        self.lookup.get('x')\n"
        "        self.sequence.clear()\n"
        "        self.annotated.get('x')\n"
    )
    parsed = ASTParser().parse(source, "containers.py")
    result = GraphBuilder("job-containers", "fixture").build([parsed])
    call_edges = [edge for edge in result.edges if edge.relationship is RelationshipType.CALLS]
    assert not call_edges
    external = [
        ref for ref in result.references
        if ref.reason == "builtin_container_method"
    ]
    assert len(external) == 7
    assert all(ref.resolution.value == "RESOLVED_EXTERNAL" for ref in external)
    assert all(ref.reason == "builtin_container_method" for ref in external)


def test_typed_external_receiver_does_not_bind_to_unrelated_internal_method():
    parsed = ASTParser().parse(
        "class InternalService:\n"
        "    def execute(self): pass\n"
        "def run(connection: ExternalConnection):\n"
        "    connection.execute()\n",
        "typed_external.py",
    )
    result = GraphBuilder("job-typed-external", "fixture").build([parsed])
    assert not [edge for edge in result.edges if edge.relationship is RelationshipType.CALLS]
    reference = next(ref for ref in result.references if ref.target_name == "execute")
    assert reference.resolution.value == "RESOLVED_EXTERNAL"
    assert reference.reason == "receiver_typed_external"


def test_local_builtin_container_literals_and_constructors_are_typed():
    parsed = ASTParser().parse(
        "def run():\n"
        "    mapping = dict()\n"
        "    items = list()\n"
        "    values = {1, 2}\n"
        "    pair = ()\n"
        "    literal_mapping = {}\n"
        "    literal_list = []\n"
        "    literal_set = {1}\n"
        "    text = 'value'\n"
        "    mapping.get('x')\n",
        "local.py",
    )
    run = parsed.functions[0]
    assert run.local_instances == {
        "mapping": "@dict", "items": "@list", "values": "@set", "pair": "@tuple",
        "literal_mapping": "@dict", "literal_list": "@list", "literal_set": "@set",
        "text": "@str",
    }


def test_typed_receiver_resolves_method_on_resolved_base_class():
    files = [
        _file("model.py", classes=[
            ParsedClass("Base", "model.py", 1, 3,
                        methods=[_fn("save", "model.py", parent_class="Base")]),
            ParsedClass("Child", "model.py", 5, 8, base_classes=["Base"]),
            ParsedClass("Caller", "model.py", 10, 13,
                        methods=[_fn("run", "model.py", parent_class="Caller")]),
        ])
    ]
    table = SymbolTable.from_parsed_files(files)
    outcome = table.resolve_detailed(
        "save", "model.py", parent_class="Caller", receiver="item",
        local_instances={"item": "Child"},
    )
    assert outcome.target is not None
    assert outcome.target.qualified_name == "Base.save"


def test_imported_same_name_class_resolves_only_to_imported_definition():
    first = _file("one/models.py", classes=[_cls("LearningStep", "one/models.py")])
    second = _file("two/models.py", classes=[_cls("LearningStep", "two/models.py")])
    imported = _file(
        "consumer.py",
        imports=[ParsedImport("one.models", names=["LearningStep"])],
    )
    table = SymbolTable.from_parsed_files([first, second, imported])
    resolved = table.resolve_detailed("LearningStep", "consumer.py")
    assert resolved.target is not None
    assert resolved.target.file == "one/models.py"


def test_unimported_same_name_class_stays_ambiguous():
    files = [
        _file("one/models.py", classes=[_cls("LearningStep", "one/models.py")]),
        _file("two/models.py", classes=[_cls("LearningStep", "two/models.py")]),
        _file("consumer.py"),
    ]
    result = SymbolTable.from_parsed_files(files).resolve_detailed(
        "LearningStep", "consumer.py"
    )
    assert result.target is None
    assert result.reason == "multiple_candidates"


def test_module_alias_resolves_same_name_class_constructor():
    files = [
        _file("one/models.py", classes=[_cls("LearningStep", "one/models.py")]),
        _file("two/models.py", classes=[_cls("LearningStep", "two/models.py")]),
        _file("consumer.py", imports=[ParsedImport("one.models", alias="models")]),
    ]
    outcome = SymbolTable.from_parsed_files(files).resolve_detailed(
        "LearningStep", "consumer.py", receiver="models"
    )
    assert outcome.target is not None
    assert outcome.target.file == "one/models.py"


def test_module_level_instance_constructor_types_direct_receiver():
    parsed = ASTParser().parse(
        "class Store:\n    def read(self): pass\n"
        "_repo = Store()\n"
        "def load():\n    _repo.read()\n",
        "module_repo.py",
    )
    assert parsed.module_instances["_repo"] == "Store"
    outcome = SymbolTable.from_parsed_files([parsed]).resolve_detailed(
        "read", "module_repo.py", receiver="_repo"
    )
    assert outcome.target is not None
    assert outcome.target.qualified_name == "Store.read"


def _interface_receiver_files(implementers: int):
    contract = _file("contract.py", classes=[ParsedClass(
        "IRepo", "contract.py", 1, 3, methods=[
            _fn("read", "contract.py", parent_class="IRepo")
        ], is_interface=True,
    )])
    files = [contract]
    for index in range(implementers):
        name = f"Repo{index}"
        path = f"repo{index}.py"
        files.append(_file(path, classes=[ParsedClass(
            name, path, 1, 3, base_classes=["IRepo"], methods=[
                _fn("read", path, parent_class=name)
            ],
        )]))
    caller = ASTParser().parse(
        "class Service:\n"
        "    def __init__(self, repo: IRepo):\n"
        "        self._repo = repo\n"
        "    def load(self):\n        self._repo.read()\n",
        "service.py",
    )
    caller.imports.append(ParsedImport("contract", names=["IRepo"]))
    files.append(caller)
    return files


def test_annotated_interface_receiver_resolves_sole_implementer():
    table = SymbolTable.from_parsed_files(_interface_receiver_files(1))
    outcome = table.resolve_detailed(
        "read", "service.py", parent_class="Service", receiver="self._repo"
    )
    assert outcome.target is not None
    assert outcome.target.file == "repo0.py"
    assert outcome.reason == "receiver_single_interface_implementation"


def test_annotated_interface_receiver_with_multiple_implementers_stays_ambiguous():
    table = SymbolTable.from_parsed_files(_interface_receiver_files(2))
    outcome = table.resolve_detailed(
        "read", "service.py", parent_class="Service", receiver="self._repo"
    )
    assert outcome.target is None
    assert outcome.reason == "receiver_interface_implementations_ambiguous"
    assert len(outcome.candidates) == 2


def test_annotated_interface_receiver_resolves_interface_when_no_implementer_exists():
    table = SymbolTable.from_parsed_files(_interface_receiver_files(0))
    outcome = table.resolve_detailed(
        "read", "service.py", parent_class="Service", receiver="self._repo"
    )
    assert outcome.target is not None
    assert outcome.target.file == "contract.py"


def test_graph_builder_qualifies_instance_receiver_and_warns_about_gaps():
    parsed = ASTParser().parse(
        "class Store:\n    def save(self): pass\n"
        "    def run(self):\n        item = Store()\n        item.save()\n"
        "        mystery.missing()\n",
        "store.py",
    )
    result = GraphBuilder("job-receiver", "https://github.com/x/fixture").build(
        [parsed], skipped_files=2
    )
    call_edges = [e for e in result.edges if e.relationship is RelationshipType.CALLS]
    assert any(
        e.properties.get("resolution_reason") == "receiver_local_instance"
        for e in call_edges
    )
    unresolved = next(r for r in result.references if r.target_name == "missing")
    assert unresolved.reason == "no_internal_definition_with_coverage_gaps"
    assert result.reference_metrics().coverage_gaps == 2


def test_resolve_same_file_definition_wins() -> None:
    files = [
        _file("a.py", functions=[_fn("helper", "a.py"), _fn("caller", "a.py")]),
        _file("b.py", functions=[_fn("helper", "b.py")]),
    ]
    table = SymbolTable.from_parsed_files(files)

    target = table.resolve("helper", from_file="a.py")
    assert target is not None
    assert target.file == "a.py"


def test_ambiguous_bare_name_is_not_resolved() -> None:
    # Two unrelated definitions of `process` — resolving a bare `process` from a
    # third file must return None rather than guessing (Req 3.2).
    files = [
        _file("a.py", functions=[_fn("process", "a.py")]),
        _file("b.py", functions=[_fn("process", "b.py")]),
        _file("c.py", functions=[_fn("caller", "c.py")]),
    ]
    table = SymbolTable.from_parsed_files(files)

    assert table.resolve("process", from_file="c.py") is None


def test_repo_unique_definition_resolves() -> None:
    files = [
        _file("a.py", functions=[_fn("only_one", "a.py")]),
        _file("c.py", functions=[_fn("caller", "c.py")]),
    ]
    table = SymbolTable.from_parsed_files(files)

    target = table.resolve("only_one", from_file="c.py")
    assert target is not None
    assert target.file == "a.py"


# ── Import resolution: relative, alias, re-export (Req 3.3) ─────────────────────


def test_relative_import_resolves_within_package() -> None:
    files = [
        _file("pkg/service.py", functions=[_fn("run", "pkg/service.py")]),
        _file(
            "pkg/handler.py",
            imports=[ParsedImport(module=".service", names=["run"], is_relative=True)],
        ),
    ]
    table = SymbolTable.from_parsed_files(files)

    target = table.resolve_import(
        ".service", from_file="pkg/handler.py", imported_names=["run"], is_relative=True
    )
    assert target is not None
    assert target.file == "pkg/service.py"


def test_tsconfig_paths_alias_resolves_at_import():
    aliases = path_aliases_from_file_contents({
        "tsconfig.json": '{"compilerOptions":{"baseUrl":".","paths":{"@/*":["src/*"]}}}'
    })
    assert aliases == {"@": "src"}
    files = [
        _file("src/services/user.ts", functions=[_fn("loadUser", "src/services/user.ts")]),
        _file("src/pages/home.ts", imports=[ParsedImport("@/services/user", names=["loadUser"])]),
    ]
    table = SymbolTable.from_parsed_files(files, path_aliases=aliases)
    target = table.resolve_import("@/services/user", "src/pages/home.ts", ["loadUser"])
    assert target is not None
    assert target.file == "src/services/user.ts"


def test_parent_relative_import_resolves() -> None:
    files = [
        _file("pkg/util.py", functions=[_fn("helper", "pkg/util.py")]),
        _file("pkg/sub/handler.py"),
    ]
    table = SymbolTable.from_parsed_files(files)

    target = table.resolve_import(
        "..util", from_file="pkg/sub/handler.py", imported_names=["helper"], is_relative=True
    )
    assert target is not None
    assert target.file == "pkg/util.py"


def test_path_alias_resolution() -> None:
    files = [_file("src/auth/service.ts", functions=[_fn("login", "src/auth/service.ts")])]
    table = SymbolTable.from_parsed_files(files, path_aliases={"@": "src"})

    target = table.resolve_import("@/auth/service", from_file="src/app/page.ts")
    assert target is not None
    assert target.file == "src/auth/service.ts"


def test_package_reexport_resolution() -> None:
    # pkg/__init__.py re-exports `Service`; importing the package resolves it.
    files = [
        _file(
            "pkg/__init__.py",
            classes=[_cls("Service", "pkg/__init__.py")],
        ),
        _file("app.py", imports=[ParsedImport(module="pkg", names=["Service"])]),
    ]
    table = SymbolTable.from_parsed_files(files)

    target = table.resolve_import("pkg", from_file="app.py", imported_names=["Service"])
    assert target is not None
    assert target.file == "pkg/__init__.py"


def test_unresolvable_import_returns_none() -> None:
    files = [_file("a.py", functions=[_fn("x", "a.py")])]
    table = SymbolTable.from_parsed_files(files)

    assert table.resolve_import("nonexistent.module", from_file="a.py") is None


# ── GraphBuilder wiring: counters, no fabricated edges (Req 3.2, 3.4) ───────────


def _calls_edges(result):
    return [e for e in result.edges if e.relationship == RelationshipType.CALLS]


def test_graph_builder_resolves_calls_and_counts_unresolved() -> None:
    # caller() calls resolvable `target` and unresolvable `mystery`.
    caller = _fn("caller", "pkg/a.py", calls=["target", "mystery"])
    target = _fn("target", "pkg/a.py", line=5)
    files = [_file("pkg/a.py", functions=[caller, target])]

    builder = GraphBuilder(job_id="job-1", repo_url="https://example.com/r")
    result = builder.build(files)

    calls = _calls_edges(result)
    assert len(calls) == 1

    caller_node = next(
        n for n in result.nodes
        if n.node_type == NodeType.FUNCTION and n.label == "caller"
    )
    assert caller_node.properties["resolved_calls"] == 1
    assert caller_node.properties["unresolved_calls"] == 1


def test_graph_builder_does_not_fabricate_edge_for_ambiguous_call() -> None:
    # Two `process` definitions; a bare `process` call must NOT create an edge.
    files = [
        _file("a.py", functions=[_fn("process", "a.py")]),
        _file("b.py", functions=[_fn("process", "b.py")]),
        _file("c.py", functions=[_fn("caller", "c.py", calls=["process"])]),
    ]
    builder = GraphBuilder(job_id="job-2", repo_url="https://example.com/r")
    result = builder.build(files)

    assert _calls_edges(result) == []
    caller_node = next(n for n in result.nodes if n.label == "caller")
    assert caller_node.properties["unresolved_calls"] == 1


def test_graph_builder_import_edges_use_resolver() -> None:
    files = [
        _file("pkg/service.py", functions=[_fn("run", "pkg/service.py")]),
        _file(
            "pkg/handler.py",
            imports=[ParsedImport(module="pkg.service", names=["run"])],
        ),
    ]
    builder = GraphBuilder(job_id="job-3", repo_url="https://example.com/r")
    result = builder.build(files)

    import_edges = [e for e in result.edges if e.relationship == RelationshipType.IMPORTS]
    assert len(import_edges) == 1

    handler_node = next(
        n for n in result.nodes
        if n.node_type == NodeType.FILE and n.properties.get("path") == "pkg/handler.py"
    )
    assert handler_node.properties["resolved_imports"] == 1
    assert handler_node.properties["unresolved_imports"] == 0


# ── Determinism (Req 3.5) ───────────────────────────────────────────────────────


def _sorted_edge_signatures(result):
    """Stable, id-independent signature of every edge for comparison."""
    id_to_key = {}
    for n in result.nodes:
        # Node ids embed the job prefix; key by type+label+file for stability.
        id_to_key[n.id] = (
            n.node_type.value,
            n.label,
            str(n.properties.get("path", "") or n.properties.get("file", "")),
        )
    return sorted(
        (
            id_to_key.get(e.source_id, ("?",)),
            id_to_key.get(e.target_id, ("?",)),
            e.relationship.value,
        )
        for e in result.edges
    )


def test_resolution_is_deterministic_across_runs() -> None:
    # A repository with calls, imports, and one ambiguous name.
    def make_files():
        return [
            _file(
                "pkg/service.py",
                functions=[
                    _fn("run", "pkg/service.py", calls=["persist", "helper"]),
                    _fn("persist", "pkg/service.py", line=5),
                ],
                classes=[
                    _cls(
                        "Service",
                        "pkg/service.py",
                        methods=[
                            _fn(
                                "act",
                                "pkg/service.py",
                                parent_class="Service",
                                calls=["self.run"],
                            )
                        ],
                    )
                ],
            ),
            _file("pkg/util.py", functions=[_fn("helper", "pkg/util.py")]),
            _file(
                "pkg/handler.py",
                functions=[_fn("dispatch", "pkg/handler.py", calls=["run"])],
                imports=[ParsedImport(module="pkg.service", names=["run"])],
            ),
        ]

    sig_runs = []
    for i in range(3):
        builder = GraphBuilder(job_id=f"job-{i}", repo_url="https://example.com/r")
        # Feed files in different orders to prove order-independence.
        files = make_files()
        if i == 1:
            files = list(reversed(files))
        result = builder.build(files)
        sig_runs.append(_sorted_edge_signatures(result))

    assert sig_runs[0] == sig_runs[1] == sig_runs[2]
