"""Inline repositories used to exercise actual parser and graph resolution."""

from cortex.pipeline.infrastructure.ast_parser import Language

MULTILANGUAGE_REPOSITORIES = {
    Language.JAVASCRIPT: {
        "src/helper.js": (
            "export function work() { return 1; }\n"
            "class Alpha { save() {} }\n"
            "class Beta { save() {} }\n"
        ),
        "src/main.js": (
            "import { work } from './helper.js';\n"
            "import ext from 'external-pkg';\n"
            "function start() { work(); save(); }\n"
        ),
    },
    Language.TYPESCRIPT: {
        "src/helper.ts": (
            "export function work(): number { return 1; }\n"
            "class Alpha { save(): void {} }\n"
            "class Beta { save(): void {} }\n"
        ),
        "src/main.ts": (
            "import { work } from './helper';\n"
            "import ext from 'external-pkg';\n"
            "function start(): void { work(); save(); }\n"
        ),
    },
    Language.JAVA: {
        "src/p/util/Helper.java": (
            "package p.util; public class Helper { public void work() {} }\n"
            "class Alpha { void save() {} } class Beta { void save() {} }"
        ),
        "src/p/main/Main.java": (
            "package p.main; import p.util.Helper; import external.lib.Foo;\n"
            "class Main { void start() { new Helper().work(); save(); } }"
        ),
    },
    Language.GO: {
        "src/util/util.go": (
            "package util\nfunc Work() int { return 1 }\n"
            "type Alpha struct{}\nfunc (a Alpha) Save() {}\n"
            "type Beta struct{}\nfunc (b Beta) Save() {}\n"
        ),
        "src/main/main.go": (
            'package main\nimport "fixture/src/util"\nimport "fmt"\n'
            "func start() { util.Work(); Save(); fmt.Println(1) }\n"
        ),
    },
    Language.CSHARP: {
        "src/Util/Helper.cs": (
            "namespace Fixture.Util { public class Helper { public void Work() {} }\n"
            "class Alpha { void Save() {} } class Beta { void Save() {} } }"
        ),
        "src/Main.cs": (
            "using Fixture.Util; using External.Lib;\n"
            "class Main { void Start() { new Helper().Work(); Save(); } }"
        ),
    },
}
