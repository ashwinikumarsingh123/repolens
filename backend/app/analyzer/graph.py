from __future__ import annotations

from dataclasses import dataclass, field
import math
import posixpath

from app.analyzer.parser import ParsedFile

JS_TS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs")
CPP_EXT_CANDIDATES = (".c", ".cpp", ".cc", ".cxx")
PYTHON_ROOT_PREFIXES = ("", "src", "app", "lib")
JAVA_SOURCE_ROOTS = ("src/main/java/", "src/test/java/", "src/")


@dataclass
class DependencyEdge:
    source: str
    target: str
    import_type: str = "internal"
    kind: str = "import"
    is_circular: bool = False


@dataclass
class DependencyGraph:
    edges: list[DependencyEdge] = field(default_factory=list)
    external_imports: dict[str, list[str]] = field(default_factory=dict)
    cycles: list[list[str]] = field(default_factory=list)
    fan_in: dict[str, int] = field(default_factory=dict)
    fan_out: dict[str, int] = field(default_factory=dict)

    def to_react_flow(self, parsed_files: list[ParsedFile]) -> dict:
        """Convert graph into the {nodes, edges, cycles} shape expected by React Flow."""
        cycle_nodes = {path for group in self.cycles for path in group}
        cols = max(1, math.ceil(math.sqrt(max(1, len(parsed_files)))))

        nodes = []
        for idx, pf in enumerate(parsed_files):
            nodes.append(
                {
                    "id": pf.rel_path,
                    "type": "fileNode",
                    # Initial grid positions prevent overlapping before frontend Dagre/ELK layout runs
                    "position": {
                        "x": (idx % cols) * 280,
                        "y": (idx // cols) * 140,
                    },
                    "data": {
                        "label": posixpath.basename(pf.rel_path),
                        "path": pf.rel_path,
                        "language": pf.language,
                        "loc": pf.loc,
                        "functionCount": pf.function_count,
                        "avgComplexity": pf.avg_complexity,
                        "maxComplexity": pf.max_complexity,
                        "fanIn": self.fan_in.get(pf.rel_path, 0),
                        "fanOut": self.fan_out.get(pf.rel_path, 0),
                        "isTest": pf.has_tests_flag,
                        "inCycle": pf.rel_path in cycle_nodes,
                    },
                }
            )

        rf_edges = [
            {
                "id": f"{edge.source}->{edge.target}",
                "source": edge.source,
                "target": edge.target,
                "animated": edge.is_circular,
                "data": {
                    "isCircular": edge.is_circular,
                    "importKind": edge.kind,
                },
            }
            for edge in self.edges
        ]

        return {
            "nodes": nodes,
            "edges": rf_edges,
            "cycles": self.cycles,
        }


def _build_java_suffix_index(file_paths: set[str]) -> dict[str, list[str]]:
    """Map normalized Java package paths (e.g. com/app/Main.java) to repo paths."""
    index: dict[str, list[str]] = {}
    for path in file_paths:
        if not path.endswith(".java"):
            continue
        normalized = path
        for root in JAVA_SOURCE_ROOTS:
            pos = path.find(root)
            if pos != -1:
                normalized = path[pos + len(root) :]
                break
        index.setdefault(normalized, []).append(path)
    return index


def _match_python_base(
    base_rel: str,
    file_paths: set[str],
    allow_c_ext: bool = False,
) -> str | None:
    clean = base_rel.strip("/")
    if not clean:
        candidate = "__init__.py"
        return candidate if candidate in file_paths else None

    for candidate in (f"{clean}.py", f"{clean}/__init__.py"):
        if candidate in file_paths:
            return candidate

    if allow_c_ext:
        for ext in CPP_EXT_CANDIDATES:
            candidate = f"{clean}{ext}"
            if candidate in file_paths:
                return candidate
    return None


def _resolve_python_import(
    source_path: str,
    raw: str,
    file_paths: set[str],
) -> str | None:
    if raw.startswith("."):
        dots = len(raw) - len(raw.lstrip("."))
        mod = raw.lstrip(".")
        source_dir = posixpath.dirname(source_path)
        parts = [p for p in source_dir.split("/") if p]
        levels_up = dots - 1
        if levels_up > len(parts):
            return None
        base_parts = parts[: len(parts) - levels_up] if levels_up else parts
        if mod:
            base_parts.extend(mod.split("."))
        base_rel = "/".join(base_parts)
        return _match_python_base(base_rel, file_paths, allow_c_ext=True)

    mod_rel = raw.replace(".", "/")
    for prefix in PYTHON_ROOT_PREFIXES:
        candidate_base = f"{prefix}/{mod_rel}" if prefix else mod_rel
        match = _match_python_base(candidate_base, file_paths, allow_c_ext=False)
        if match is not None:
            return match
    return None


def _resolve_js_ts_import(
    source_path: str,
    raw: str,
    file_paths: set[str],
) -> str | None:
    clean = raw.split("?", 1)[0].split("#", 1)[0]
    if clean.startswith("./") or clean.startswith("../"):
        source_dir = posixpath.dirname(source_path)
        bases = [posixpath.normpath(posixpath.join(source_dir, clean)).lstrip("/")]
    elif clean.startswith("@/"):
        stripped = clean[2:].lstrip("/")
        bases = [stripped, f"src/{stripped}"]
    else:
        return None

    for base in bases:
        if base in file_paths:
            return base
        for ext in JS_TS_EXTENSIONS:
            if f"{base}{ext}" in file_paths:
                return f"{base}{ext}"
        for ext in JS_TS_EXTENSIONS:
            if f"{base}/index{ext}" in file_paths:
                return f"{base}/index{ext}"
    return None


def _resolve_java_import(
    raw: str,
    java_index: dict[str, list[str]],
) -> str | None:
    if not raw or raw.endswith(".*"):
        return None

    candidates = [raw]
    if "." in raw:
        # Handles `import static pkg.Class.METHOD` -> checks `pkg.Class`
        candidates.append(raw.rsplit(".", 1)[0])

    for cand in candidates:
        key = cand.replace(".", "/") + ".java"
        matches = java_index.get(key)
        if matches and len(matches) == 1:
            return matches[0]
    return None


def _resolve_cpp_include(
    source_path: str,
    raw: str,
    file_paths: set[str],
) -> str | None:
    if len(raw) < 3:
        return None

    is_quoted = raw.startswith('"') and raw.endswith('"')
    is_angle = raw.startswith("<") and raw.endswith(">")
    if not (is_quoted or is_angle):
        return None

    header = raw[1:-1].replace("\\", "/").strip()
    if not header:
        return None

    source_dir = posixpath.dirname(source_path)
    candidates = [
        posixpath.normpath(posixpath.join(source_dir, header)).lstrip("/"),
        header.lstrip("/"),
        f"include/{header.lstrip('/')}",
        f"src/{header.lstrip('/')}",
    ]

    for cand in candidates:
        if cand in file_paths:
            return cand
    return None


def _resolve_import(
    pf: ParsedFile,
    raw: str,
    file_paths: set[str],
    java_index: dict[str, list[str]],
) -> str | None:
    if pf.language == "python":
        return _resolve_python_import(pf.rel_path, raw, file_paths)
    if pf.language in {"javascript", "typescript"}:
        return _resolve_js_ts_import(pf.rel_path, raw, file_paths)
    if pf.language == "java":
        return _resolve_java_import(raw, java_index)
    if pf.language == "cpp":
        return _resolve_cpp_include(pf.rel_path, raw, file_paths)
    return None


def _find_cycle_groups(nodes: list[str], adjacency: dict[str, list[str]]) -> list[list[str]]:
    """Find all strongly connected components with 2+ files using Tarjan's SCC algorithm."""
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    cycle_groups: list[list[str]] = []

    def strongconnect(node: str) -> None:
        nonlocal index
        indices[node] = index
        lowlink[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)

        for neighbor in adjacency.get(node, ()):
            if neighbor not in indices:
                strongconnect(neighbor)
                lowlink[node] = min(lowlink[node], lowlink[neighbor])
            elif neighbor in on_stack:
                lowlink[node] = min(lowlink[node], indices[neighbor])

        if lowlink[node] == indices[node]:
            component: list[str] = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                component.append(member)
                if member == node:
                    break
            if len(component) > 1:
                cycle_groups.append(sorted(component))

    for node in sorted(nodes):
        if node not in indices:
            strongconnect(node)

    cycle_groups.sort()
    return cycle_groups


def build_dependency_graph(parsed_files: list[ParsedFile]) -> DependencyGraph:
    """Resolve imports into internal/external edges and detect circular dependencies."""
    file_paths = {pf.rel_path for pf in parsed_files}
    java_index = _build_java_suffix_index(file_paths)

    seen_edges: set[tuple[str, str]] = set()
    edges: list[DependencyEdge] = []
    adjacency: dict[str, list[str]] = {path: [] for path in file_paths}
    external_map: dict[str, list[str]] = {}
    fan_in: dict[str, int] = {path: 0 for path in file_paths}
    fan_out: dict[str, int] = {path: 0 for path in file_paths}

    for pf in parsed_files:
        externals: set[str] = set()
        for imp in pf.imports:
            target = _resolve_import(pf, imp.raw, file_paths, java_index)
            if target is None:
                externals.add(imp.raw)
                continue
            if target == pf.rel_path:
                continue
            pair = (pf.rel_path, target)
            if pair in seen_edges:
                continue
            seen_edges.add(pair)
            edges.append(
                DependencyEdge(
                    source=pf.rel_path,
                    target=target,
                    import_type="internal",
                    kind=imp.kind,
                )
            )
            adjacency[pf.rel_path].append(target)
            fan_out[pf.rel_path] += 1
            fan_in[target] += 1

        if externals:
            external_map[pf.rel_path] = sorted(externals)

    cycles = _find_cycle_groups(list(file_paths), adjacency)

    # Map each node in a cycle group to its group ID so one-way bridge edges aren't flagged
    node_to_scc: dict[str, int] = {}
    for group_id, group in enumerate(cycles):
        for path in group:
            node_to_scc[path] = group_id

    for edge in edges:
        src_scc = node_to_scc.get(edge.source)
        tgt_scc = node_to_scc.get(edge.target)
        if src_scc is not None and src_scc == tgt_scc:
            edge.is_circular = True

    edges.sort(key=lambda e: (e.source, e.target))

    return DependencyGraph(
        edges=edges,
        external_imports=external_map,
        cycles=cycles,
        fan_in=fan_in,
        fan_out=fan_out,
    )


if __name__ == "__main__":
    import sys

    from app.analyzer.cloner import cloned_repo
    from app.analyzer.parser import parse_snapshot

    if len(sys.argv) < 2:
        print("Usage: python -m app.analyzer.graph <github-repo-url>")
        raise SystemExit(1)

    with cloned_repo(sys.argv[1]) as snap:
        parsed = parse_snapshot(snap)
        graph = build_dependency_graph(parsed)

    print(f"Nodes (files): {len(parsed)}")
    print(f"Internal edges: {len(graph.edges)}")
    print(f"Circular dependency groups: {len(graph.cycles)}")

    for group in graph.cycles:
        print(f"  [CYCLE] {' <-> '.join(group)}")

    print("\nInternal Edges:")
    for e in graph.edges[:15]:
        flag = " [CIRCULAR]" if e.is_circular else ""
        print(f"  - {e.source} -> {e.target} ({e.kind}){flag}")

    most_imported = sorted(
        graph.fan_in.items(), key=lambda item: item[1], reverse=True
    )
    print("\nMost Imported Files (fan-in):")
    for path, count in most_imported[:5]:
        if count > 0:
            print(f"  - {path}: imported by {count} file(s)")