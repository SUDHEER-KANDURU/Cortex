from cortex.pipeline.infrastructure.api_features_generator import APIFeaturesGenerator
from cortex.pipeline.infrastructure.ast_parser import ASTParser
from cortex.pipeline.infrastructure.code_quality_generator import CodeQualityGenerator
from cortex.pipeline.infrastructure.engineering_report_generator import EngineeringReportGenerator
from cortex.pipeline.infrastructure.graph_builder import GraphBuilder, GraphBuildResult
from cortex.pipeline.infrastructure.interview_generator import InterviewQuestionsGenerator
from cortex.pipeline.infrastructure.module_breakdown_generator import ModuleBreakdownGenerator

GENERATORS = (
    InterviewQuestionsGenerator(),
    ModuleBreakdownGenerator(),
    APIFeaturesGenerator(),
    EngineeringReportGenerator(),
    CodeQualityGenerator(),
)


def _graph():
    parser = ASTParser()
    parsed = [
        parser.parse(
            "from service import Store\n"
            "@router.get('/items')\n"
            "def list_items(q: str):\n"
            "    if q:\n"
            "        return Store().read()\n"
            "    return []\n",
            "src/api.py",
        ),
        parser.parse(
            "class Store:\n    def read(self):\n        return 1\n",
            "src/service.py",
        ),
    ]
    return GraphBuilder("fixture", "fixture").build(parsed)


def test_each_report_generator_is_deterministic_and_graph_backed():
    graph = _graph()
    for generator in GENERATORS:
        first = generator.generate(graph, "fixture")
        assert first == generator.generate(graph, "fixture")
        assert "api.py" in first or "service.py" in first or "fixture" in first


def test_each_report_generator_handles_empty_and_tiny_graphs_honestly():
    for generator in GENERATORS:
        one_file = ASTParser().parse("def f():\n    return 1\n", "one.py")
        tiny_graph = GraphBuilder("fixture", "fixture").build([one_file])
        for graph in (GraphBuildResult(), tiny_graph):
            assert "Not enough structure detected" in generator.generate(graph, "tiny")
