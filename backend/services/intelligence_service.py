from collections import deque
from datetime import datetime, timezone
import json
import os
from typing import Any

import networkx as nx
from pydantic import BaseModel

from utils.models import (
    BlastRadiusReport,
    BottleneckItem,
    CycleInfo,
    CyclesReport,
    EdgeRef,
    GraphIntelligenceReport,
    HealthBreakdownItem,
    HealthScoreReport,
    ImpactedNode,
    NodeMetrics,
    OrphanCandidate,
    PipelineTelemetry,
    VulnerabilityChain,
    VulnerabilityPropagationReport,
)

EXPECTED_ENTRY_ROLES = {"Entry Points", "Configuration", "Documentation"}

FRAMEWORK_ENTRY_BASENAMES = {
    "main.py",
    "app.py",
    "manage.py",
    "wsgi.py",
    "asgi.py",
    "conftest.py",
    "setup.py",
    "__init__.py",
    "page.tsx",
    "page.ts",
    "page.jsx",
    "page.js",
    "layout.tsx",
    "layout.ts",
    "layout.jsx",
    "layout.js",
    "loading.tsx",
    "error.tsx",
    "not-found.tsx",
    "template.tsx",
    "route.ts",
    "route.js",
    "middleware.ts",
    "middleware.js",
    "proxy.ts",
    "proxy.js",
    "next.config.ts",
    "next.config.mjs",
    "next.config.js",
    "postcss.config.mjs",
    "eslint.config.mjs",
    "vite.config.ts",
    "index.html",
    "main.go",
    "main.c",
    "main.cpp",
    "main.cc",
    "main.java",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "cmakelists.txt",
    "makefile",
    "dockerfile",
}

SEVERITY_RANK = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
}

SEVERITY_DISPLAY = {
    "critical": "Critical",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
}

SEVERITY_PENALTY = {
    "critical": 12,
    "high": 8,
    "medium": 4,
    "low": 1,
}


def _to_dict(item: Any) -> dict[str, Any]:
    if isinstance(item, BaseModel):
        return item.model_dump()
    if isinstance(item, dict):
        return item
    return {}


def _get_role(files_data: dict | None, file_path: str) -> str:
    if not isinstance(files_data, dict):
        return "Other"
    meta = files_data.get(file_path)
    if isinstance(meta, dict):
        return str(meta.get("role") or "Other")
    return "Other"


def _normalize_severity(severity: Any) -> tuple[int, str]:
    key = str(severity or "low").strip().lower()
    rank = SEVERITY_RANK.get(key, 1)
    display = SEVERITY_DISPLAY.get(key, "Low")
    return rank, display


def _reverse_bfs(G: nx.DiGraph, target: str) -> tuple[dict[str, int], dict[str, str]]:
    """Run deterministic reverse BFS from target along G.predecessors."""
    distances: dict[str, int] = {target: 0}
    next_hop: dict[str, str] = {}
    queue: deque[str] = deque([target])

    while queue:
        curr = queue.popleft()
        curr_dist = distances[curr]
        for pred in sorted(G.predecessors(curr)):
            if pred not in distances:
                distances[pred] = curr_dist + 1
                next_hop[pred] = curr
                queue.append(pred)

    return distances, next_hop


def _reconstruct_path(start: str, target: str, next_hop: dict[str, str]) -> list[str]:
    """Reconstruct path [start, ..., target] along directed import edges."""
    path = [start]
    curr = start
    while curr != target:
        curr = next_hop[curr]
        path.append(curr)
    return path


def _is_expected_non_imported_file(file_path: str, role: str) -> bool:
    """Return True if a file with fan_in == 0 is expected not to be statically imported."""
    if role in EXPECTED_ENTRY_ROLES:
        return True

    norm_path = file_path.replace("\\", "/").lower()
    padded_path = f"/{norm_path}"
    basename = os.path.basename(norm_path)

    if (
        ".test." in norm_path
        or ".spec." in norm_path
        or "__tests__" in norm_path
        or "/test/" in padded_path
        or "/tests/" in padded_path
        or basename.startswith("test_")
        or basename.endswith("_test.py")
        or basename.endswith("_test.go")
        or basename.endswith("test.java")
        or basename.endswith("tests.java")
        or basename.endswith("_test.cpp")
        or basename.endswith("_test.c")
    ):
        return True

    if basename.endswith("application.java"):
        return True

    return basename in FRAMEWORK_ENTRY_BASENAMES


def _normalize_audit_results(audit_results: list[dict] | dict | None) -> dict[str, list[dict[str, Any]]]:
    """Normalize dict- or list-shaped audit_results into {file_path: [finding_dicts]} for unsafe files."""
    if not audit_results:
        return {}

    entries: list[dict[str, Any]] = []
    if isinstance(audit_results, dict):
        for key, raw_val in audit_results.items():
            val = dict(_to_dict(raw_val))
            if "file_path" not in val or not val["file_path"]:
                val["file_path"] = key
            entries.append(val)
    elif isinstance(audit_results, list):
        for raw_val in audit_results:
            val = _to_dict(raw_val)
            if val:
                entries.append(val)

    vulnerable_map: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        file_path = entry.get("file_path")
        is_safe = entry.get("is_safe", True)
        raw_findings = entry.get("findings") or []
        if not file_path or is_safe or not raw_findings:
            continue

        normalized_findings = []
        for finding in raw_findings:
            f_dict = dict(_to_dict(finding))
            if f_dict:
                normalized_findings.append(f_dict)
        if normalized_findings:
            vulnerable_map.setdefault(file_path, []).extend(normalized_findings)

    return dict(sorted(vulnerable_map.items(), key=lambda kv: kv[0]))


def build_digraph_from_payload(
    graph_payload: dict | None,
    files_data: dict | None = None,
) -> nx.DiGraph:
    """Reconstruct a deterministic directed NetworkX graph from stored React Flow payload and files_data."""
    G = nx.DiGraph()

    if isinstance(files_data, dict):
        for file_path in sorted(files_data.keys()):
            meta = files_data.get(file_path)
            label = meta.get("label", file_path) if isinstance(meta, dict) else file_path
            G.add_node(file_path, label=label, type="customNode")

    if isinstance(graph_payload, dict):
        for node in graph_payload.get("nodes") or []:
            if isinstance(node, dict):
                node_id = node.get("id")
                if not isinstance(node_id, str) or not node_id:
                    continue
                data = node.get("data") if isinstance(node.get("data"), dict) else {}
                label = data.get("label") or node_id
                if node_id not in G:
                    G.add_node(node_id, label=label, type=node.get("type", "customNode"))
            elif isinstance(node, str) and node and node not in G:
                G.add_node(node, label=node, type="customNode")

        for edge in graph_payload.get("edges") or []:
            if not isinstance(edge, dict):
                continue
            source = edge.get("source")
            target = edge.get("target")
            if isinstance(source, str) and isinstance(target, str) and source and target:
                G.add_edge(source, target)

    return G


def compute_blast_radius(G: nx.DiGraph, files_data: dict, target_file: str) -> dict:
    """Compute upstream impact (reverse BFS along G.predecessors) when target_file changes."""
    if target_file not in G:
        raise KeyError(f"File not found in graph: {target_file}")

    distances, next_hop = _reverse_bfs(G, target_file)
    impacted_set = {node for node in distances if node != target_file}

    direct_dependents: list[ImpactedNode] = []
    transitive_dependents: list[ImpactedNode] = []

    for node in sorted(impacted_set, key=lambda n: (distances[n], n)):
        hop = distances[node]
        item = ImpactedNode(
            file_path=node,
            role=_get_role(files_data, node),
            hop_distance=hop,
            path_to_target=_reconstruct_path(node, target_file, next_hop),
        )
        if hop == 1:
            direct_dependents.append(item)
        else:
            transitive_dependents.append(item)

    direct_dependencies = sorted(n for n in G.successors(target_file) if n != target_file)
    impacted_entry_points = sorted(
        n for n in impacted_set if _get_role(files_data, n) == "Entry Points"
    )
    impacted_routes = sorted(
        n for n in impacted_set if _get_role(files_data, n) == "Routing & Controllers"
    )

    relevant_targets = impacted_set | {target_file}
    impacted_edges = [
        EdgeRef(source=u, target=v)
        for u, v in sorted(G.edges())
        if u in impacted_set and v in relevant_targets
    ]

    total_repo_files = G.number_of_nodes()
    total_impacted_count = len(impacted_set)
    impact_percentage = (
        round((total_impacted_count / total_repo_files) * 100, 2)
        if total_repo_files > 0
        else 0.0
    )

    report = BlastRadiusReport(
        target_file=target_file,
        target_role=_get_role(files_data, target_file),
        total_repo_files=total_repo_files,
        direct_dependents_count=len(direct_dependents),
        transitive_dependents_count=len(transitive_dependents),
        total_impacted_count=total_impacted_count,
        impact_percentage=impact_percentage,
        impacted_entry_points=impacted_entry_points,
        impacted_routes=impacted_routes,
        direct_dependents=direct_dependents,
        transitive_dependents=transitive_dependents,
        direct_dependencies=direct_dependencies,
        impacted_edges=impacted_edges,
    )
    return report.model_dump()


def detect_cycles(
    G: nx.DiGraph,
    max_cycles_total: int = 50,
    max_cycles_per_scc: int = 10,
    max_cycle_length: int = 12,
) -> dict:
    """Detect non-trivial SCCs and bounded elementary cycles deterministically."""
    non_trivial_sccs = [
        scc
        for scc in nx.strongly_connected_components(G)
        if len(scc) > 1 or (len(scc) == 1 and G.has_edge(next(iter(scc)), next(iter(scc))))
    ]
    non_trivial_sccs.sort(key=lambda scc: (-len(scc), min(str(n) for n in scc)))

    node_to_scc: dict[str, int] = {}
    for scc_idx, scc in enumerate(non_trivial_sccs):
        for node in scc:
            node_to_scc[node] = scc_idx

    cycle_edges = [
        EdgeRef(source=str(u), target=str(v))
        for u, v in sorted(set(G.edges()), key=lambda e: (str(e[0]), str(e[1])))
        if u in node_to_scc and node_to_scc.get(u) == node_to_scc.get(v)
    ]

    cycles: list[CycleInfo] = []
    cycles_truncated = False

    for scc_idx, scc in enumerate(non_trivial_sccs):
        if len(cycles) >= max_cycles_total:
            cycles_truncated = True
            break

        # Build sorted subgraph so nx.simple_cycles yields in deterministic order.
        sub = nx.DiGraph()
        sorted_nodes = sorted(scc, key=str)
        sub.add_nodes_from(sorted_nodes)
        sub.add_edges_from(
            sorted(
                ((u, v) for u, v in G.edges(sorted_nodes) if v in scc),
                key=lambda e: (str(e[0]), str(e[1])),
            )
        )

        gen = nx.simple_cycles(sub, length_bound=max_cycle_length)
        scc_cycles_count = 0

        for raw_cycle in gen:
            if scc_cycles_count >= max_cycles_per_scc or len(cycles) >= max_cycles_total:
                cycles_truncated = True
                break

            str_cycle = [str(n) for n in raw_cycle]
            min_idx = min(range(len(str_cycle)), key=lambda i: str_cycle[i])
            rotated = str_cycle[min_idx:] + str_cycle[:min_idx]
            edges = [
                EdgeRef(source=rotated[i], target=rotated[(i + 1) % len(rotated)])
                for i in range(len(rotated))
            ]
            cycles.append(
                CycleInfo(
                    id=f"cycle-{len(cycles) + 1}",
                    nodes=rotated,
                    edges=edges,
                    length=len(rotated),
                )
            )
            scc_cycles_count += 1
        else:
            if len(scc) > max_cycle_length and scc_cycles_count == 0:
                cycles_truncated = True

        if scc_cycles_count >= max_cycles_per_scc and next(gen, None) is not None:
            cycles_truncated = True

        if len(cycles) >= max_cycles_total and scc_idx < len(non_trivial_sccs) - 1:
            cycles_truncated = True
            break

    report = CyclesReport(
        scc_count=len(non_trivial_sccs),
        total_cyclic_nodes=sum(len(scc) for scc in non_trivial_sccs),
        cycles_truncated=cycles_truncated,
        cycles=cycles,
        cycle_edges=cycle_edges,
    )
    return report.model_dump()


def detect_orphan_candidates(G: nx.DiGraph, files_data: dict) -> list[dict]:
    """Identify code files with zero static importers, excluding expected entry/test/config files."""
    orphans: list[OrphanCandidate] = []
    for node in sorted(G.nodes()):
        if G.in_degree(node) != 0:
            continue
        role = _get_role(files_data, node)
        if _is_expected_non_imported_file(node, role):
            continue
        fan_out = G.out_degree(node)
        orphans.append(
            OrphanCandidate(
                file_path=node,
                role=role,
                fan_out=fan_out,
                reason="No static importers detected within the parsed dependency graph.",
            )
        )
    return [item.model_dump() for item in orphans]


def compute_vulnerability_propagation(
    G: nx.DiGraph,
    files_data: dict,
    audit_results: list[dict] | dict | None,
) -> dict:
    """Trace upstream blast paths from directly vulnerable files to entry points and routes."""
    vulnerable_map = _normalize_audit_results(audit_results)

    chains: list[VulnerabilityChain] = []
    all_exposed_files: set[str] = set()
    all_exposed_entry_points: set[str] = set()

    vuln_items: list[tuple[int, str, str, list[dict[str, Any]]]] = []
    for file_path, findings in vulnerable_map.items():
        best_rank = 1
        best_display = "Low"
        for finding in findings:
            rank, display = _normalize_severity(finding.get("severity"))
            if rank > best_rank:
                best_rank = rank
                best_display = display
        vuln_items.append((best_rank, file_path, best_display, findings))

    vuln_items.sort(key=lambda item: (-item[0], item[1]))

    for _rank, vuln_file, highest_severity, findings in vuln_items:
        exposed_files: list[str] = []
        exposed_entry_points: list[str] = []
        sample_chains: list[list[str]] = []

        if vuln_file in G:
            distances, next_hop = _reverse_bfs(G, vuln_file)
            upstream_nodes = [n for n in distances if n != vuln_file]
            exposed_files = sorted(upstream_nodes)
            exposed_entry_points = sorted(
                n
                for n in exposed_files
                if _get_role(files_data, n) in {"Entry Points", "Routing & Controllers"}
            )

            def _chain_priority(node: str) -> tuple[int, int, str]:
                role = _get_role(files_data, node)
                if role == "Entry Points":
                    tier = 0
                elif role == "Routing & Controllers":
                    tier = 1
                else:
                    tier = 2
                return (tier, distances[node], node)

            prioritized = sorted(upstream_nodes, key=_chain_priority)[:5]
            sample_chains = [
                _reconstruct_path(node, vuln_file, next_hop) for node in prioritized
            ]

        all_exposed_files.update(exposed_files)
        all_exposed_entry_points.update(exposed_entry_points)

        chains.append(
            VulnerabilityChain(
                vulnerable_file=vuln_file,
                highest_severity=highest_severity,
                finding_count=len(findings),
                exposed_files=exposed_files,
                exposed_entry_points=exposed_entry_points,
                sample_chains=sample_chains,
            )
        )

    report = VulnerabilityPropagationReport(
        direct_vulnerable_files=len(chains),
        transitively_exposed_files=len(all_exposed_files),
        exposed_entry_points=len(all_exposed_entry_points),
        chains=chains,
    )
    return report.model_dump()


def compute_node_metrics_and_bottlenecks(
    G: nx.DiGraph,
    files_data: dict,
    cycles_report: dict | None = None,
    orphans: list[dict] | None = None,
    vulnerability_report: dict | None = None,
    audit_results: list[dict] | dict | None = None,
    top_n: int = 10,
) -> tuple[dict[str, dict], list[dict]]:
    """Compute per-node structural/risk metrics and rank top structural bottlenecks."""
    if cycles_report is None:
        cycles_report = detect_cycles(G)
    if orphans is None:
        orphans = detect_orphan_candidates(G, files_data)
    if vulnerability_report is None:
        vulnerability_report = compute_vulnerability_propagation(G, files_data, audit_results)

    node_count = G.number_of_nodes()
    if node_count <= 2:
        raw_centrality = {n: 0.0 for n in G.nodes()}
    else:
        raw_centrality = nx.betweenness_centrality(
            G,
            k=min(node_count, 200),
            normalized=True,
            seed=42,
        )

    cyclic_nodes: set[str] = set()
    for edge in cycles_report.get("cycle_edges") or []:
        cyclic_nodes.add(edge["source"])
        cyclic_nodes.add(edge["target"])

    orphan_set = {item["file_path"] for item in orphans}

    vuln_severity_by_file: dict[str, str] = {}
    exposed_set: set[str] = set()
    for chain in vulnerability_report.get("chains") or []:
        vuln_severity_by_file[chain["vulnerable_file"]] = chain["highest_severity"]
        exposed_set.update(chain.get("exposed_files") or [])

    base_metrics: dict[str, dict[str, Any]] = {}
    candidate_nodes: list[str] = []

    for node in sorted(G.nodes()):
        fan_in = G.in_degree(node)
        fan_out = G.out_degree(node)
        total_deg = fan_in + fan_out
        instability = round(fan_out / total_deg, 4) if total_deg > 0 else 0.0
        bc = round(float(raw_centrality.get(node, 0.0)), 6)
        role = _get_role(files_data, node)

        base_metrics[node] = {
            "role": role,
            "fan_in": fan_in,
            "fan_out": fan_out,
            "instability": instability,
            "betweenness_centrality": bc,
            "raw_bc": float(raw_centrality.get(node, 0.0)),
        }

        if fan_in >= 2 or (bc > 0.0 and fan_in >= 1):
            candidate_nodes.append(node)

    max_fan_in = max((base_metrics[n]["fan_in"] for n in candidate_nodes), default=1) or 1
    max_bc = max((base_metrics[n]["raw_bc"] for n in candidate_nodes), default=0.0)

    bottleneck_items: list[BottleneckItem] = []
    for node in candidate_nodes:
        info = base_metrics[node]
        fan_in_norm = info["fan_in"] / max_fan_in
        bc_norm = (info["raw_bc"] / max_bc) if max_bc > 0.0 else 0.0
        stability = 1.0 - info["instability"]
        score = round(0.60 * fan_in_norm + 0.25 * bc_norm + 0.15 * stability, 4)
        bottleneck_items.append(
            BottleneckItem(
                file_path=node,
                role=info["role"],
                fan_in=info["fan_in"],
                fan_out=info["fan_out"],
                instability=info["instability"],
                betweenness_centrality=info["betweenness_centrality"],
                bottleneck_score=score,
                reason=(
                    f"High structural coupling: {info['fan_in']} direct dependents "
                    f"(fan_in={info['fan_in']}), instability={info['instability']:.4f}, "
                    f"betweenness_centrality={info['betweenness_centrality']:.6f}."
                ),
            )
        )

    bottleneck_items.sort(
        key=lambda b: (-b.bottleneck_score, -b.fan_in, -b.betweenness_centrality, b.file_path)
    )
    top_bottlenecks = bottleneck_items[:top_n]

    high_fan_in_threshold = max(4, int(node_count * 0.25))
    top_high_bottlenecks = {
        b.file_path for b in top_bottlenecks if b.fan_in >= high_fan_in_threshold
    }
    moderate_bottlenecks = {b.file_path for b in top_bottlenecks} - top_high_bottlenecks

    node_metrics: dict[str, dict] = {}
    for node, info in base_metrics.items():
        in_cycle = node in cyclic_nodes
        is_orphan = node in orphan_set
        is_vulnerable = node in vuln_severity_by_file
        exposed = node in exposed_set
        role = info["role"]

        vuln_sev = vuln_severity_by_file.get(node, "")
        if is_vulnerable and (vuln_sev in {"Critical", "High"} or in_cycle):
            risk_level = "critical"
        elif (
            is_vulnerable
            or (exposed and role in {"Entry Points", "Routing & Controllers"})
            or node in top_high_bottlenecks
        ):
            risk_level = "high"
        elif in_cycle or exposed or node in moderate_bottlenecks:
            risk_level = "medium"
        else:
            risk_level = "low"

        metrics_model = NodeMetrics(
            file_path=node,
            role=role,
            fan_in=info["fan_in"],
            fan_out=info["fan_out"],
            instability=info["instability"],
            betweenness_centrality=info["betweenness_centrality"],
            in_cycle=in_cycle,
            is_orphan_candidate=is_orphan,
            is_vulnerable=is_vulnerable,
            exposed_to_vulnerability=exposed,
            risk_level=risk_level,
        )
        node_metrics[node] = metrics_model.model_dump()

    return node_metrics, [b.model_dump() for b in top_bottlenecks]


def compute_health_score(
    total_nodes: int,
    cycles_report: dict,
    node_metrics: dict[str, dict],
    orphans: list[dict],
    vulnerability_report: dict,
    files_data: dict | None = None,
    audit_results: list[dict] | dict | None = None,
) -> dict:
    """Compute a deterministic 0-100 architecture health score across 4 penalty categories."""
    # 1. Circular Dependencies (max_penalty=30)
    scc_count = int(cycles_report.get("scc_count", 0))
    total_cyclic_nodes = int(cycles_report.get("total_cyclic_nodes", 0))
    if scc_count == 0:
        cycle_penalty = 0
        cycle_reason = "No circular dependencies detected."
    else:
        cycle_penalty = min(30, scc_count * 8 + total_cyclic_nodes * 2)
        cycle_reason = (
            f"{scc_count} strongly connected component(s) involving "
            f"{total_cyclic_nodes} cyclic file(s)."
        )

    # 2. Coupling & Bottlenecks (max_penalty=25)
    fan_in_threshold = max(5, int(total_nodes * 0.25))
    high_fan_in_nodes = [
        path for path, m in node_metrics.items() if m["fan_in"] >= fan_in_threshold
    ]
    high_centrality_nodes = [
        path
        for path, m in node_metrics.items()
        if m["fan_in"] >= 2 and m["betweenness_centrality"] >= 0.15
    ]
    coupling_penalty = min(25, len(high_fan_in_nodes) * 5 + len(high_centrality_nodes) * 4)
    if coupling_penalty == 0:
        coupling_reason = "No severe structural bottlenecks or excessive fan-in hubs detected."
    else:
        coupling_reason = (
            f"{len(high_fan_in_nodes)} file(s) with fan_in >= {fan_in_threshold} and "
            f"{len(high_centrality_nodes)} multi-importer file(s) with centrality >= 0.15."
        )

    # 3. Orphan Candidates (max_penalty=15)
    orphan_count = len(orphans)
    eligible_code_files = sum(
        1
        for path, m in node_metrics.items()
        if not _is_expected_non_imported_file(
            path,
            m.get("role") or _get_role(files_data, path),
        )
    )
    if orphan_count == 0:
        orphan_penalty = 0
        orphan_reason = "No orphan code candidates detected."
    else:
        ratio = orphan_count / max(1, eligible_code_files)
        orphan_penalty = min(15, max(1, round(ratio * 15)))
        orphan_reason = (
            f"{orphan_count} orphan candidate(s) across "
            f"{max(1, eligible_code_files)} eligible code file(s)."
        )

    # 4. Security Exposure (max_penalty=30)
    finding_penalty = 0
    severity_counts = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
    normalized_vulns = _normalize_audit_results(audit_results)
    if normalized_vulns:
        for findings in normalized_vulns.values():
            for finding in findings:
                _rank, display = _normalize_severity(finding.get("severity"))
                severity_counts[display] += 1
                finding_penalty += SEVERITY_PENALTY[display.lower()]
    else:
        for chain in vulnerability_report.get("chains") or []:
            _rank, display = _normalize_severity(chain.get("highest_severity"))
            count = int(chain.get("finding_count", 1))
            severity_counts[display] += count
            finding_penalty += SEVERITY_PENALTY[display.lower()] * count

    exposed_ep_count = int(vulnerability_report.get("exposed_entry_points", 0))
    exposure_penalty = exposed_ep_count * 4
    security_penalty = min(30, finding_penalty + exposure_penalty)

    if security_penalty == 0:
        security_reason = "No active security findings or exposed entry points."
    else:
        sev_parts = [
            f"{count} {sev}" for sev, count in severity_counts.items() if count > 0
        ]
        sev_summary = ", ".join(sev_parts) if sev_parts else "findings present"
        direct_vulns = int(vulnerability_report.get("direct_vulnerable_files", 0))
        security_reason = (
            f"{direct_vulns} vulnerable file(s) ({sev_summary}) and "
            f"{exposed_ep_count} exposed entry point(s)/route(s)."
        )

    breakdown = [
        HealthBreakdownItem(
            category="Circular Dependencies",
            max_penalty=30,
            penalty=cycle_penalty,
            score=30 - cycle_penalty,
            max_score=30,
            reason=cycle_reason,
        ),
        HealthBreakdownItem(
            category="Coupling & Bottlenecks",
            max_penalty=25,
            penalty=coupling_penalty,
            score=25 - coupling_penalty,
            max_score=25,
            reason=coupling_reason,
        ),
        HealthBreakdownItem(
            category="Orphan Candidates",
            max_penalty=15,
            penalty=orphan_penalty,
            score=15 - orphan_penalty,
            max_score=15,
            reason=orphan_reason,
        ),
        HealthBreakdownItem(
            category="Security Exposure",
            max_penalty=30,
            penalty=security_penalty,
            score=30 - security_penalty,
            max_score=30,
            reason=security_reason,
        ),
    ]

    total_penalty = sum(item.penalty for item in breakdown)
    total_score = max(0, min(100, 100 - total_penalty))
    if total_score >= 90:
        grade = "A"
    elif total_score >= 80:
        grade = "B"
    elif total_score >= 70:
        grade = "C"
    elif total_score >= 60:
        grade = "D"
    else:
        grade = "F"

    report = HealthScoreReport(score=total_score, grade=grade, breakdown=breakdown)
    return report.model_dump()


def analyze_graph_intelligence(
    G: nx.DiGraph,
    files_data: dict,
    audit_results: list[dict] | dict | None = None,
) -> dict:
    """Orchestrate full deterministic graph intelligence analysis and validate output schema."""
    total_nodes = G.number_of_nodes()
    total_edges = G.number_of_edges()

    cycles = detect_cycles(G)
    orphans = detect_orphan_candidates(G, files_data)
    vulnerability_propagation = compute_vulnerability_propagation(
        G, files_data, audit_results
    )
    node_metrics, bottlenecks = compute_node_metrics_and_bottlenecks(
        G,
        files_data,
        cycles_report=cycles,
        orphans=orphans,
        vulnerability_report=vulnerability_propagation,
        audit_results=audit_results,
    )
    health = compute_health_score(
        total_nodes=total_nodes,
        cycles_report=cycles,
        node_metrics=node_metrics,
        orphans=orphans,
        vulnerability_report=vulnerability_propagation,
        files_data=files_data,
        audit_results=audit_results,
    )

    report = GraphIntelligenceReport(
        total_nodes=total_nodes,
        total_edges=total_edges,
        health=HealthScoreReport(**health),
        cycles=CyclesReport(**cycles),
        bottlenecks=[BottleneckItem(**b) for b in bottlenecks],
        orphans=[OrphanCandidate(**o) for o in orphans],
        vulnerability_propagation=VulnerabilityPropagationReport(**vulnerability_propagation),
        node_metrics={k: NodeMetrics(**v) for k, v in node_metrics.items()},
        computed_at=datetime.now(timezone.utc).isoformat(),
    )
    return report.model_dump()


def build_pipeline_telemetry(
    total_files_parsed: int = 0,
    total_edges_resolved: int = 0,
    static_triage_flagged: int = 0,
    static_triage_skipped: int = 0,
    audit_cache_hits: int = 0,
    audit_llm_files_analyzed: int = 0,
    audit_llm_batches: int = 0,
    duration_ms: int = 0,
    stage_durations_ms: dict[str, int] | None = None,
    language_breakdown: dict[str, int] | None = None,
) -> dict:
    """Construct and validate a PipelineTelemetry payload."""
    sorted_languages = dict(
        sorted(
            ((str(k), int(v)) for k, v in (language_breakdown or {}).items()),
            key=lambda kv: (-kv[1], kv[0]),
        )
    )
    telemetry = PipelineTelemetry(
        total_files_parsed=total_files_parsed,
        total_edges_resolved=total_edges_resolved,
        static_triage_flagged=static_triage_flagged,
        static_triage_skipped=static_triage_skipped,
        audit_cache_hits=audit_cache_hits,
        audit_llm_files_analyzed=audit_llm_files_analyzed,
        audit_llm_batches=audit_llm_batches,
        audit_llm_calls_avoided=static_triage_skipped + audit_cache_hits,
        duration_ms=duration_ms,
        stage_durations_ms=dict(stage_durations_ms or {}),
        language_breakdown=sorted_languages,
    )
    return telemetry.model_dump()


def get_or_backfill_project_intelligence(project: Any, db: Any) -> tuple[dict, dict | None]:
    """Return cached intelligence & telemetry or lazily backfill intelligence for pre-G2 projects."""
    telemetry = json.loads(project.telemetry_json) if project.telemetry_json else None

    if project.intelligence_json:
        return json.loads(project.intelligence_json), telemetry

    graph_payload = json.loads(project.graph_json or '{"nodes": [], "edges": []}')
    files_data = json.loads(project.files_json or "{}")
    audit_results = json.loads(project.audit_results_json or "{}")

    G = build_digraph_from_payload(graph_payload, files_data)
    intelligence = analyze_graph_intelligence(G, files_data, audit_results)

    project.intelligence_json = json.dumps(intelligence)
    db.commit()

    return intelligence, telemetry


def format_intelligence_summary_for_prompt(
    intelligence: dict | None,
    telemetry: dict | None = None,
    max_chars: int = 2500,
) -> str:
    """Format a compact, deterministic Markdown summary of graph intelligence for LLM prompt grounding."""
    if not intelligence:
        return ""

    lines: list[str] = ["### COMPUTED ARCHITECTURE INTELLIGENCE (DETERMINISTIC GRAPH ANALYSIS)"]

    health = intelligence.get("health") or {}
    score = health.get("score", 0)
    grade = health.get("grade", "N/A")
    breakdown = health.get("breakdown") or []
    penalties = [
        f"{item.get('category')}: -{item.get('penalty')} ({item.get('reason')})"
        for item in breakdown
        if int(item.get("penalty") or 0) > 0
    ]
    penalty_summary = "; ".join(penalties) if penalties else "No structural penalties detected"
    lines.append(f"- **Health Score:** {score}/100 (Grade {grade}) — {penalty_summary}")

    cycles = intelligence.get("cycles") or {}
    scc_count = int(cycles.get("scc_count") or 0)
    cyclic_nodes = int(cycles.get("total_cyclic_nodes") or 0)
    cycle_list = cycles.get("cycles") or []
    if scc_count == 0:
        lines.append("- **Circular Dependencies:** 0 SCCs involving 0 files.")
    else:
        cycle_chains = [
            " -> ".join([*(c.get("nodes") or []), (c.get("nodes") or [""])[0]])
            for c in cycle_list[:5]
            if c.get("nodes")
        ]
        lines.append(
            f"- **Circular Dependencies:** {scc_count} SCC(s) involving {cyclic_nodes} file(s)."
            + (f" Sample cycles: {'; '.join(cycle_chains)}" if cycle_chains else "")
        )

    bottlenecks = intelligence.get("bottlenecks") or []
    if bottlenecks:
        bn_items = [
            (
                f"`{b.get('file_path')}` ({b.get('role')}, fan_in={b.get('fan_in')}, "
                f"fan_out={b.get('fan_out')}, instability={b.get('instability')}, "
                f"centrality={b.get('betweenness_centrality')})"
            )
            for b in bottlenecks[:5]
        ]
        lines.append(f"- **Top Bottlenecks / God Files:** {'; '.join(bn_items)}")
    else:
        lines.append("- **Top Bottlenecks / God Files:** None identified.")

    orphans = intelligence.get("orphans") or []
    if orphans:
        sample_orphans = ", ".join(f"`{o.get('file_path')}`" for o in orphans[:8])
        lines.append(
            f"- **Orphan / Dead-Code Candidates (static import candidates only):** "
            f"{len(orphans)} candidate(s) — {sample_orphans}"
        )
    else:
        lines.append("- **Orphan / Dead-Code Candidates (static import candidates only):** 0 candidates.")

    vuln_prop = intelligence.get("vulnerability_propagation") or {}
    direct_vuln = int(vuln_prop.get("direct_vulnerable_files") or 0)
    exposed_files = int(vuln_prop.get("transitively_exposed_files") or 0)
    exposed_ep = int(vuln_prop.get("exposed_entry_points") or 0)
    chains = vuln_prop.get("chains") or []
    if direct_vuln == 0:
        lines.append("- **Security Exposure Propagation:** 0 vulnerable files, 0 transitively exposed files, 0 exposed entry points/routes.")
    else:
        sample_paths: list[str] = []
        for chain in chains:
            for p in chain.get("sample_chains") or []:
                sample_paths.append(" -> ".join(p))
                if len(sample_paths) >= 5:
                    break
            if len(sample_paths) >= 5:
                break
        if not sample_paths:
            sample_paths = [
                f"{c.get('vulnerable_file')} ({c.get('highest_severity')})"
                for c in chains[:5]
            ]
        lines.append(
            f"- **Security Exposure Propagation:** {direct_vuln} direct vulnerable file(s), "
            f"{exposed_files} transitively exposed file(s), {exposed_ep} exposed entry point(s)/route(s). "
            f"Shortest exposure chains: {'; '.join(sample_paths)}"
        )

    if telemetry:
        lines.append(
            "- **Pipeline Telemetry:** "
            f"{telemetry.get('total_files_parsed', 0)} files parsed, "
            f"{telemetry.get('total_edges_resolved', 0)} edges resolved, "
            f"{telemetry.get('static_triage_skipped', 0)} triage skipped, "
            f"{telemetry.get('audit_cache_hits', 0)} cache hits, "
            f"{telemetry.get('audit_llm_calls_avoided', 0)} LLM calls avoided"
        )

    summary = "\n".join(lines)
    if len(summary) > max_chars:
        suffix = "\n...[TRUNCATED]"
        summary = summary[: max(0, max_chars - len(suffix))].rstrip() + suffix
    return summary
