import pytest
from cortex.pipeline.infrastructure.ast_parser import ASTParser
from cortex.pipeline.infrastructure.vibe_detector import VibeDetector, VibePattern


def _report(sources):
    parser = ASTParser()
    files = [parser.parse(source, path) for path, source in sources]
    return VibeDetector().analyze(files, "fixture")


@pytest.mark.parametrize(
    ("pattern", "trigger", "control"),
    [
        (
            VibePattern.GOD_FUNCTION,
            "def long_fn():\n" + "    x = 1\n" * 32,
            "def short_fn():\n    return 1\n",
        ),
        (
            VibePattern.LONG_PARAMETER_LIST,
            "def many(a,b,c,d,e,f):\n    return a\n",
            "def few(a,b):\n    return a\n",
        ),
        (
            VibePattern.MISSING_DOCSTRINGS,
            "class Public:\n    pass\n",
            'class Public:\n    """documented"""\n',
        ),
        (
            VibePattern.INCONSISTENT_NAMING,
            "def camelCase():\n    pass\ndef snake_case():\n    pass\n",
            "def first_name():\n    pass\ndef second_name():\n    pass\n",
        ),
        (
            VibePattern.NO_ERROR_HANDLING,
            "".join(f"def fn{i}():\n    return {i}\n" for i in range(6)),
            "def a():\n    pass\ndef b():\n    pass\n",
        ),
        (
            VibePattern.DUPLICATE_LOGIC,
            "def shared():\n    return 1\n",
            "def unique():\n    return 2\n",
        ),
    ],
)
def test_vibe_rules_have_trigger_and_control(pattern, trigger, control):
    if pattern == VibePattern.DUPLICATE_LOGIC:
        trigger_report = _report([(f"src/f{i}.py", trigger) for i in range(3)])
        control_sources = [
            (f"src/f{i}.py", trigger if i == 0 else control)
            for i in range(3)
        ]
        control_report = _report(control_sources)
    else:
        trigger_report = _report([("src/sample.py", trigger)])
        control_report = _report([("src/sample.py", control)])
    assert trigger_report.by_pattern(pattern)
    assert not control_report.by_pattern(pattern)
    assert all(
        flag.file_path and flag.line >= 1 and flag.confidence == "possible"
        for flag in trigger_report.by_pattern(pattern)
    )
