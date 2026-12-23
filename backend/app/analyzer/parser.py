from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

import lizard
from tree_sitter import Language, Node, Parser
import tree_sitter_cpp
import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript

from app.analyzer.cloner import RepoSnapshot, SourceFileInfo

TEST_PATH_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec)(/|$)"
    r"|(^|/)test_[^/]+\.py$"
    r"|_test\.(py|cpp|cc|js|ts|tsx)$"
    r"|\.(test|spec)\.(js|jsx|ts|tsx)$"
    r"|Tests?\.java$",
    re.IGNORECASE,
)

# Pre-build tree-sitter Language objects once at import time
_LANGUAGES: dict[str, Language] = {
    "python": Language(tree_sitter_python.language()),
    "java": Language(tree_sitter_java.language()),
    "cpp": Language(tree_sitter_cpp.language()),
    "javascript": Language(tree_sitter_javascript.language()),
    "typescript": Language(tree_sitter_typescript.language_typescript()),
    "tsx": Language(tree_sitter_typescript.language_tsx()),
}

_PARSERS: dict[str, Parser] = {
    key: Parser(lang) for key, lang in _LANGUAGES.items()
}


@dataclass
class FunctionMetric:
    name: str
    start_line: int
    end_line: int
    nloc: int
    complexity: int
    parameter_count: int


@dataclass
class ImportEntry:
    raw: str
    kind: str  # "import" | "from" | "include" | "require" | "reexport"


@dataclass
class ParsedFile:
    rel_path: str
    language: str
    loc: int
    total_lines: int
    function_count: int
    avg_complexity: float
    max_complexity: int
    has_tests_flag: bool
    imports: list[ImportEntry] = field(default_factory=list)
    functions: list[FunctionMetric] = field(default_factory=list)


def _node_text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


def _select_parser_key(file_info: SourceFileInfo) -> str:
    if file_info.language == "typescript" and file_info.abs_path.suffix.lower() == ".tsx":
        return "tsx"
    return file_info.language


def _extract_python_imports(root: Node) -> list[ImportEntry]:
    imports: list[ImportEntry] = []
    stack: list[Node] = [root]

    while stack:
        node = stack.pop()

        if node.type == "import_statement":
            for child in node.named_children:
                if child.type == "dotted_name":
                    imports.append(ImportEntry(raw=_node_text(child), kind="import"))
                elif child.type == "aliased_import":
                    name_node = child.child_by_field_name("name")
                    if name_node is not None:
                        imports.append(ImportEntry(raw=_node_text(name_node), kind="import"))
            continue

        if node.type == "import_from_statement":
            mod_node = node.child_by_field_name("module_name")
            mod_text = _node_text(mod_node) if mod_node is not None else ""
            mod_start = mod_node.start_byte if mod_node is not None else -1

            if mod_text and mod_text.strip("."):
                imports.append(ImportEntry(raw=mod_text, kind="from"))
            elif mod_text:
                # Handles `from . import helper` -> records `.helper`
                for child in node.named_children:
                    if child.start_byte == mod_start:
                        continue
                    if child.type == "dotted_name":
                        imports.append(
                            ImportEntry(raw=f"{mod_text}{_node_text(child)}", kind="from")
                        )
                    elif child.type == "aliased_import":
                        inner = child.child_by_field_name("name")
                        if inner is not None:
                            imports.append(
                                ImportEntry(raw=f"{mod_text}{_node_text(inner)}", kind="from")
                            )
            continue

        stack.extend(reversed(node.children))

    return imports


def _extract_java_imports(root: Node) -> list[ImportEntry]:
    imports: list[ImportEntry] = []
    stack: list[Node] = [root]

    while stack:
        node = stack.pop()
        if node.type == "import_declaration":
            text = _node_text(node).strip()
            if text.startswith("import"):
                text = text[len("import"):].strip()
            if text.startswith("static "):
                text = text[len("static "):].strip()
            text = text.rstrip(";").strip()
            if text:
                imports.append(ImportEntry(raw=text, kind="import"))
            continue

        stack.extend(reversed(node.children))

    return imports


def _extract_cpp_imports(root: Node) -> list[ImportEntry]:
    imports: list[ImportEntry] = []
    stack: list[Node] = [root]

    while stack:
        node = stack.pop()
        if node.type == "preproc_include":
            path_node = node.child_by_field_name("path")
            if path_node is not None:
                text = _node_text(path_node).strip()
                if text:
                    imports.append(ImportEntry(raw=text, kind="include"))
            continue

        stack.extend(reversed(node.children))

    return imports


def _extract_js_ts_imports(root: Node) -> list[ImportEntry]:
    imports: list[ImportEntry] = []
    stack: list[Node] = [root]

    while stack:
        node = stack.pop()

        if node.type in {"import_statement", "export_statement"}:
            source_node = node.child_by_field_name("source")
            if source_node is not None:
                raw = _node_text(source_node).strip().strip("\"'`")
                if raw:
                    kind = "import" if node.type == "import_statement" else "reexport"
                    imports.append(ImportEntry(raw=raw, kind=kind))
            if node.type == "import_statement":
                continue

        if node.type == "call_expression":
            fn_node = node.child_by_field_name("function")
            args_node = node.child_by_field_name("arguments")
            if fn_node is not None and args_node is not None and _node_text(fn_node) == "require":
                named_args = args_node.named_children
                if named_args and named_args[0].type == "string":
                    raw = _node_text(named_args[0]).strip().strip("\"'`")
                    if raw:
                        imports.append(ImportEntry(raw=raw, kind="require"))

        stack.extend(reversed(node.children))

    return imports


def extract_imports(file_info: SourceFileInfo, source_bytes: bytes) -> list[ImportEntry]:
    parser_key = _select_parser_key(file_info)
    parser = _PARSERS.get(parser_key)
    if parser is None:
        return []

    tree = parser.parse(source_bytes)
    root = tree.root_node

    if file_info.language == "python":
        return _extract_python_imports(root)
    if file_info.language == "java":
        return _extract_java_imports(root)
    if file_info.language == "cpp":
        return _extract_cpp_imports(root)
    if file_info.language in {"javascript", "typescript"}:
        return _extract_js_ts_imports(root)
    return []


def _analyze_complexity(rel_path: str, source_text: str) -> tuple[int, list[FunctionMetric]]:
    try:
        file_info = lizard.analyze_file.analyze_source_code(rel_path, source_text)
    except Exception:
        fallback_loc = sum(1 for line in source_text.splitlines() if line.strip())
        return fallback_loc, []

    functions: list[FunctionMetric] = []
    for fn in file_info.function_list:
        params = getattr(fn, "parameters", None)
        param_count = len(params) if params is not None else getattr(fn, "parameter_count", 0)
        functions.append(
            FunctionMetric(
                name=fn.name,
                start_line=int(fn.start_line),
                end_line=int(fn.end_line),
                nloc=int(fn.nloc),
                complexity=int(fn.cyclomatic_complexity),
                parameter_count=int(param_count),
            )
        )
    return int(file_info.nloc), functions


def parse_file(file_info: SourceFileInfo) -> ParsedFile:
    source_bytes = Path(file_info.abs_path).read_bytes()
    source_text = source_bytes.decode("utf-8", errors="replace")
    total_lines = len(source_text.splitlines())

    imports = extract_imports(file_info, source_bytes)
    nloc, functions = _analyze_complexity(file_info.rel_path, source_text)

    if functions:
        avg_cc = round(sum(f.complexity for f in functions) / len(functions), 2)
        max_cc = max(f.complexity for f in functions)
    else:
        avg_cc = 0.0
        max_cc = 0

    return ParsedFile(
        rel_path=file_info.rel_path,
        language=file_info.language,
        loc=nloc,
        total_lines=total_lines,
        function_count=len(functions),
        avg_complexity=avg_cc,
        max_complexity=max_cc,
        has_tests_flag=bool(TEST_PATH_RE.search(file_info.rel_path)),
        imports=imports,
        functions=functions,
    )


def parse_snapshot(snapshot: RepoSnapshot) -> list[ParsedFile]:
    """Parse every source file in a RepoSnapshot without executing any code."""
    return [parse_file(file_info) for file_info in snapshot.source_files]


if __name__ == "__main__":
    import sys

    from app.analyzer.cloner import cloned_repo

    if len(sys.argv) < 2:
        print("Usage: python -m app.analyzer.parser <github-repo-url>")
        raise SystemExit(1)

    with cloned_repo(sys.argv[1]) as snap:
        parsed_files = parse_snapshot(snap)

    total_nloc = sum(f.loc for f in parsed_files)
    test_files = sum(1 for f in parsed_files if f.has_tests_flag)
    all_functions = [
        (f.rel_path, fn) for f in parsed_files for fn in f.functions
    ]
    all_functions.sort(key=lambda item: item[1].complexity, reverse=True)

    print(f"Parsed Files: {len(parsed_files)} (tests: {test_files})")
    print(f"Total NLOC: {total_nloc} | Total Functions: {len(all_functions)}")
    print("\nTop 5 Most Complex Functions:")
    for path, fn in all_functions[:5]:
        print(
            f"  - CC={fn.complexity} | {path}:{fn.start_line}-{fn.end_line} "
            f"| {fn.name}() ({fn.nloc} nloc, {fn.parameter_count} params)"
        )

    print("\nSample Extracted Imports:")
    shown = 0
    for f in parsed_files:
        if not f.imports:
            continue
        sample = ", ".join(imp.raw for imp in f.imports[:5])
        print(f"  - {f.rel_path}: {sample}")
        shown += 1
        if shown >= 6:
            break