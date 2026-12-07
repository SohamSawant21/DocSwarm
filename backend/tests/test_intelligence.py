import json
import os
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import networkx as nx

from services import ai_service
from services.intelligence_service import (
    analyze_graph_intelligence,
    build_digraph_from_payload,
    build_pipeline_telemetry,
    compute_blast_radius,
    compute_node_metrics_and_bottlenecks,
    compute_vulnerability_propagation,
    detect_cycles,
    detect_orphan_candidates,
)


def _files_meta(role_map: dict[str, str]) -> dict[str, dict]:
    return {
        path: {"label": os.path.basename(path), "role": role, "imports": []}
        for path, role in role_map.items()
    }


class TestIntelligenceService(unittest.TestCase):
    def test_blast_radius_directionality_and_hop_distances(self):
        G = nx.DiGraph([
            ("app.py", "routes.py"),
            ("routes.py", "service.py"),
            ("service.py", "db.py"),
        ])
        files_data = _files_meta({
            "app.py": "Entry Points",
            "routes.py": "Routing & Controllers",
            "service.py": "Services & Utilities",
            "db.py": "Data Models & Persistence",
        })

        db_impact = compute_blast_radius(G, files_data, "db.py")
        self.assertEqual(db_impact["target_file"], "db.py")
        self.assertEqual(db_impact["target_role"], "Data Models & Persistence")
        self.assertEqual(db_impact["total_repo_files"], 4)
        self.assertEqual(db_impact["direct_dependents_count"], 1)
        self.assertEqual(db_impact["transitive_dependents_count"], 2)
        self.assertEqual(db_impact["total_impacted_count"], 3)
        self.assertEqual(db_impact["impact_percentage"], 75.0)
        self.assertEqual(db_impact["impacted_entry_points"], ["app.py"])
        self.assertEqual(db_impact["impacted_routes"], ["routes.py"])
        self.assertEqual(db_impact["direct_dependencies"], [])

        self.assertEqual(
            db_impact["direct_dependents"],
            [
                {
                    "file_path": "service.py",
                    "role": "Services & Utilities",
                    "hop_distance": 1,
                    "path_to_target": ["service.py", "db.py"],
                }
            ],
        )
        self.assertEqual(
            db_impact["transitive_dependents"],
            [
                {
                    "file_path": "routes.py",
                    "role": "Routing & Controllers",
                    "hop_distance": 2,
                    "path_to_target": ["routes.py", "service.py", "db.py"],
                },
                {
                    "file_path": "app.py",
                    "role": "Entry Points",
                    "hop_distance": 3,
                    "path_to_target": ["app.py", "routes.py", "service.py", "db.py"],
                },
            ],
        )

        app_impact = compute_blast_radius(G, files_data, "app.py")
        self.assertEqual(app_impact["total_impacted_count"], 0)
        self.assertEqual(app_impact["impact_percentage"], 0.0)
        self.assertEqual(app_impact["direct_dependents"], [])
        self.assertEqual(app_impact["transitive_dependents"], [])
        self.assertEqual(app_impact["direct_dependencies"], ["routes.py"])

        with self.assertRaises(KeyError):
            compute_blast_radius(G, files_data, "missing.py")

    def test_blast_radius_diamond_dependency_graph(self):
        G = nx.DiGraph([
            ("A.py", "B.py"),
            ("A.py", "C.py"),
            ("B.py", "D.py"),
            ("C.py", "D.py"),
        ])
        files_data = _files_meta({
            "A.py": "Entry Points",
            "B.py": "Services & Utilities",
            "C.py": "Services & Utilities",
            "D.py": "Data Models & Persistence",
        })

        impact = compute_blast_radius(G, files_data, "D.py")
        self.assertEqual(impact["direct_dependents_count"], 2)
        self.assertEqual(impact["transitive_dependents_count"], 1)
        self.assertEqual(impact["total_impacted_count"], 3)
        self.assertEqual([n["file_path"] for n in impact["direct_dependents"]], ["B.py", "C.py"])
        self.assertEqual(
            impact["transitive_dependents"],
            [
                {
                    "file_path": "A.py",
                    "role": "Entry Points",
                    "hop_distance": 2,
                    "path_to_target": ["A.py", "B.py", "D.py"],
                }
            ],
        )
        self.assertEqual(
            impact["impacted_edges"],
            [
                {"source": "A.py", "target": "B.py"},
                {"source": "A.py", "target": "C.py"},
                {"source": "B.py", "target": "D.py"},
                {"source": "C.py", "target": "D.py"},
            ],
        )

    def test_detect_cycles_and_dense_graph_cap(self):
        G = nx.DiGraph([
            ("b.py", "a.py"),
            ("a.py", "b.py"),
            ("z.py", "x.py"),
            ("x.py", "y.py"),
            ("y.py", "z.py"),
            ("self.py", "self.py"),
            ("clean.py", "a.py"),
        ])

        report_1 = detect_cycles(G)
        report_2 = detect_cycles(G)
        self.assertEqual(report_1, report_2)
        self.assertEqual(report_1["scc_count"], 3)
        self.assertEqual(report_1["total_cyclic_nodes"], 6)
        self.assertFalse(report_1["cycles_truncated"])
        self.assertEqual(len(report_1["cycles"]), 3)

        cycle_nodes = [c["nodes"] for c in report_1["cycles"]]
        self.assertIn(["x.py", "y.py", "z.py"], cycle_nodes)
        self.assertIn(["a.py", "b.py"], cycle_nodes)
        self.assertIn(["self.py"], cycle_nodes)

        # Every cycle starts at its lexicographically smallest node and closes back to it.
        for cycle in report_1["cycles"]:
            self.assertEqual(cycle["nodes"][0], min(cycle["nodes"]))
            self.assertEqual(cycle["length"], len(cycle["nodes"]))
            self.assertEqual(cycle["edges"][0]["source"], cycle["nodes"][0])
            self.assertEqual(cycle["edges"][-1]["target"], cycle["nodes"][0])

        # Dense 8-node complete digraph should terminate cleanly under cap.
        dense_G = nx.complete_graph(8, create_using=nx.DiGraph)
        dense_report = detect_cycles(dense_G, max_cycles_total=50, max_cycles_per_scc=10, max_cycle_length=12)
        self.assertEqual(dense_report["scc_count"], 1)
        self.assertEqual(dense_report["total_cyclic_nodes"], 8)
        self.assertTrue(dense_report["cycles_truncated"])
        self.assertLessEqual(len(dense_report["cycles"]), 50)
        self.assertEqual(len(dense_report["cycles"]), 10)

    def test_coupling_instability_and_bottlenecks(self):
        G = nx.DiGraph([
            ("c1.py", "hub.py"),
            ("c2.py", "hub.py"),
            ("c3.py", "hub.py"),
            ("c4.py", "hub.py"),
            ("bal1.py", "balanced.py"),
            ("bal2.py", "balanced.py"),
            ("balanced.py", "leaf1.py"),
            ("balanced.py", "leaf2.py"),
        ])
        G.add_node("isolated.py")

        files_data = _files_meta({
            "c1.py": "Entry Points",
            "c2.py": "Routing & Controllers",
            "c3.py": "Services & Utilities",
            "c4.py": "Services & Utilities",
            "hub.py": "Data Models & Persistence",
            "bal1.py": "Entry Points",
            "bal2.py": "Entry Points",
            "balanced.py": "Services & Utilities",
            "leaf1.py": "Data Models & Persistence",
            "leaf2.py": "Data Models & Persistence",
            "isolated.py": "Other",
        })

        metrics, bottlenecks = compute_node_metrics_and_bottlenecks(G, files_data)

        # Pure dependency: fan_in=4, fan_out=0 -> instability 0.0
        self.assertEqual(metrics["hub.py"]["fan_in"], 4)
        self.assertEqual(metrics["hub.py"]["fan_out"], 0)
        self.assertEqual(metrics["hub.py"]["instability"], 0.0)

        # Pure consumer: fan_in=0, fan_out=1 -> instability 1.0
        self.assertEqual(metrics["c1.py"]["fan_in"], 0)
        self.assertEqual(metrics["c1.py"]["fan_out"], 1)
        self.assertEqual(metrics["c1.py"]["instability"], 1.0)

        # Balanced: fan_in=2, fan_out=2 -> instability 0.5
        self.assertEqual(metrics["balanced.py"]["fan_in"], 2)
        self.assertEqual(metrics["balanced.py"]["fan_out"], 2)
        self.assertEqual(metrics["balanced.py"]["instability"], 0.5)

        # Isolated: fan_in=0, fan_out=0 -> instability 0.0
        self.assertEqual(metrics["isolated.py"]["fan_in"], 0)
        self.assertEqual(metrics["isolated.py"]["fan_out"], 0)
        self.assertEqual(metrics["isolated.py"]["instability"], 0.0)

        self.assertGreaterEqual(len(bottlenecks), 2)
        self.assertEqual(bottlenecks[0]["file_path"], "hub.py")
        self.assertIn("fan_in=4", bottlenecks[0]["reason"])
        self.assertIn("instability=", bottlenecks[0]["reason"])
        self.assertIn("betweenness_centrality=", bottlenecks[0]["reason"])

    def test_orphan_candidate_filtering(self):
        G = nx.DiGraph([
            ("main.py", "services/used_service.py"),
        ])
        candidates = {
            "main.py": "Entry Points",
            "custom_worker.py": "Entry Points",
            "services/used_service.py": "Services & Utilities",
            "services/unused_helper.py": "Services & Utilities",
            "config/settings.json": "Configuration",
            "README.md": "Documentation",
            "src/auth.test.ts": "Services & Utilities",
            "tests/test_x.py": "Services & Utilities",
            "src/__tests__/widget.spec.tsx": "UI Components",
            "worker_test.py": "Services & Utilities",
            "app/dashboard/page.tsx": "UI Components",
            "app/layout.tsx": "UI Components",
        }
        for node in candidates:
            G.add_node(node)
        files_data = _files_meta(candidates)

        orphans = detect_orphan_candidates(G, files_data)
        self.assertEqual(
            [o["file_path"] for o in orphans],
            ["services/unused_helper.py"],
        )
        self.assertIn("No static importers", orphans[0]["reason"])

    def test_vulnerability_propagation(self):
        G = nx.DiGraph([
            ("app.py", "routes.py"),
            ("routes.py", "service.py"),
            ("service.py", "db.py"),
            ("unrelated.py", "helper.py"),
        ])
        files_data = _files_meta({
            "app.py": "Entry Points",
            "routes.py": "Routing & Controllers",
            "service.py": "Services & Utilities",
            "db.py": "Data Models & Persistence",
            "unrelated.py": "Entry Points",
            "helper.py": "Services & Utilities",
        })
        audit_list = [
            {
                "file_path": "db.py",
                "is_safe": False,
                "findings": [
                    {
                        "issue_type": "SQL Injection",
                        "severity": "Critical",
                        "location": "line 12",
                        "description": "Unsanitized query",
                        "evidence": "cursor.execute(f'SELECT {x}')",
                        "remediation": "Use parameterized queries",
                    }
                ],
            }
        ]

        prop_from_list = compute_vulnerability_propagation(G, files_data, audit_list)
        prop_from_dict = compute_vulnerability_propagation(G, files_data, {"db.py": audit_list[0]})
        self.assertEqual(prop_from_list, prop_from_dict)

        self.assertEqual(prop_from_list["direct_vulnerable_files"], 1)
        self.assertEqual(prop_from_list["transitively_exposed_files"], 3)
        self.assertEqual(prop_from_list["exposed_entry_points"], 2)

        chain = prop_from_list["chains"][0]
        self.assertEqual(chain["vulnerable_file"], "db.py")
        self.assertEqual(chain["highest_severity"], "Critical")
        self.assertEqual(chain["exposed_files"], ["app.py", "routes.py", "service.py"])
        self.assertEqual(chain["exposed_entry_points"], ["app.py", "routes.py"])
        self.assertEqual(
            chain["sample_chains"],
            [
                ["app.py", "routes.py", "service.py", "db.py"],
                ["routes.py", "service.py", "db.py"],
                ["service.py", "db.py"],
            ],
        )

        intel = analyze_graph_intelligence(G, files_data, audit_list)
        self.assertTrue(intel["node_metrics"]["db.py"]["is_vulnerable"])
        self.assertEqual(intel["node_metrics"]["db.py"]["risk_level"], "critical")
        self.assertTrue(intel["node_metrics"]["routes.py"]["exposed_to_vulnerability"])
        self.assertTrue(intel["node_metrics"]["app.py"]["exposed_to_vulnerability"])
        self.assertEqual(intel["node_metrics"]["app.py"]["risk_level"], "high")
        self.assertEqual(intel["node_metrics"]["routes.py"]["risk_level"], "high")
        self.assertEqual(intel["node_metrics"]["service.py"]["risk_level"], "medium")
        self.assertFalse(intel["node_metrics"]["unrelated.py"]["exposed_to_vulnerability"])

    def test_health_score_bounds_and_determinism(self):
        clean_G = nx.DiGraph([
            ("app.py", "routes.py"),
            ("routes.py", "service.py"),
            ("service.py", "db.py"),
        ])
        clean_files = _files_meta({
            "app.py": "Entry Points",
            "routes.py": "Routing & Controllers",
            "service.py": "Services & Utilities",
            "db.py": "Data Models & Persistence",
        })
        clean_intel = analyze_graph_intelligence(clean_G, clean_files, [])
        self.assertGreaterEqual(clean_intel["health"]["score"], 90)
        self.assertEqual(clean_intel["health"]["grade"], "A")

        risky_G = nx.DiGraph([
            ("app.py", "routes.py"),
            ("routes.py", "db.py"),
            ("db.py", "routes.py"),
        ])
        risky_files = _files_meta({
            "app.py": "Entry Points",
            "routes.py": "Routing & Controllers",
            "db.py": "Data Models & Persistence",
        })
        risky_audits = [
            {
                "file_path": "db.py",
                "is_safe": False,
                "findings": [
                    {
                        "issue_type": "RCE",
                        "severity": "Critical",
                        "location": "line 5",
                        "description": "eval on user input",
                        "evidence": "eval(payload)",
                        "remediation": "Remove eval",
                    }
                ],
            }
        ]

        run_1 = analyze_graph_intelligence(risky_G, risky_files, risky_audits)
        run_2 = analyze_graph_intelligence(risky_G, risky_files, risky_audits)

        self.assertLess(run_1["health"]["score"], clean_intel["health"]["score"])
        self.assertGreaterEqual(run_1["health"]["score"], 0)
        self.assertLessEqual(run_1["health"]["score"], 100)

        penalties = {item["category"]: item["penalty"] for item in run_1["health"]["breakdown"]}
        self.assertGreater(penalties["Circular Dependencies"], 0)
        self.assertGreater(penalties["Security Exposure"], 0)

        run_1_no_ts = {k: v for k, v in run_1.items() if k != "computed_at"}
        run_2_no_ts = {k: v for k, v in run_2.items() if k != "computed_at"}
        self.assertEqual(run_1_no_ts, run_2_no_ts)

    def test_empty_and_single_node_graphs(self):
        empty_report = analyze_graph_intelligence(nx.DiGraph(), {})
        self.assertEqual(empty_report["total_nodes"], 0)
        self.assertEqual(empty_report["total_edges"], 0)
        self.assertEqual(empty_report["health"]["score"], 100)
        self.assertEqual(empty_report["health"]["grade"], "A")
        self.assertEqual(empty_report["node_metrics"], {})

        single_G = nx.DiGraph()
        single_G.add_node("main.py")
        single_report = analyze_graph_intelligence(
            single_G,
            _files_meta({"main.py": "Entry Points"}),
        )
        self.assertEqual(single_report["total_nodes"], 1)
        self.assertEqual(single_report["health"]["score"], 100)
        self.assertEqual(single_report["node_metrics"]["main.py"]["instability"], 0.0)
        self.assertEqual(single_report["node_metrics"]["main.py"]["betweenness_centrality"], 0.0)

    def test_build_digraph_from_payload_and_telemetry_builder(self):
        payload = {
            "nodes": [
                {"id": "app.py", "data": {"label": "app.py"}},
                {"id": "db.py", "data": {"label": "db.py"}},
            ],
            "edges": [
                {"id": "e0", "source": "app.py", "target": "db.py"},
            ],
        }
        files_data = _files_meta({
            "app.py": "Entry Points",
            "db.py": "Data Models & Persistence",
            "isolated.py": "Services & Utilities",
        })

        G = build_digraph_from_payload(payload, files_data)
        self.assertEqual(set(G.nodes()), {"app.py", "db.py", "isolated.py"})
        self.assertEqual(list(G.edges()), [("app.py", "db.py")])

        empty_G = build_digraph_from_payload(None, None)
        self.assertEqual(empty_G.number_of_nodes(), 0)

        telemetry = build_pipeline_telemetry(
            total_files_parsed=10,
            total_edges_resolved=12,
            static_triage_flagged=4,
            static_triage_skipped=6,
            audit_cache_hits=2,
            audit_llm_files_analyzed=2,
            audit_llm_batches=1,
            duration_ms=420,
            stage_durations_ms={"parse": 120, "audit": 300},
        )
        self.assertEqual(telemetry["audit_llm_calls_avoided"], 8)
        self.assertEqual(telemetry["stage_durations_ms"], {"parse": 120, "audit": 300})


class TestAuditPipelineTelemetry(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.extract_dir = tempfile.mkdtemp()
        for name, content in {
            "clean1.py": "x = 1\n",
            "clean2.py": "y = 2\n",
            "cached_vuln.py": "eval('1')\n",
            "uncached1.py": "eval('2')\n",
            "uncached2.py": "exec('3')\n",
        }.items():
            with open(os.path.join(self.extract_dir, name), "w", encoding="utf-8") as f:
                f.write(content)

        self.files_data = {
            "clean1.py": {"file_hash": "h1", "audit_flags": {"is_suspicious": False}},
            "clean2.py": {"file_hash": "h2", "audit_flags": {"is_suspicious": False}},
            "cached_vuln.py": {"file_hash": "h3", "audit_flags": {"is_suspicious": True}},
            "uncached1.py": {"file_hash": "h4", "audit_flags": {"is_suspicious": True}},
            "uncached2.py": {"file_hash": "h5", "audit_flags": {"is_suspicious": True}},
        }

    def tearDown(self):
        shutil.rmtree(self.extract_dir, ignore_errors=True)

    async def test_run_audit_pipeline_telemetry_capture_and_backward_compat(self):
        def fake_get_cache(file_hash: str):
            if file_hash == "h3":
                return {
                    "file_path": "old_name.py",
                    "is_safe": False,
                    "findings": [
                        {
                            "issue_type": "Dangerous Eval",
                            "severity": "High",
                            "location": "line 1",
                            "description": "eval call",
                            "evidence": "eval('1')",
                            "remediation": "Avoid eval",
                        }
                    ],
                }
            return None

        llm_payload = json.dumps({
            "results": [
                {
                    "file_path": "uncached1.py",
                    "is_safe": False,
                    "findings": [
                        {
                            "issue_type": "Dangerous Eval",
                            "severity": "High",
                            "location": "line 1",
                            "description": "eval call",
                            "evidence": "eval('2')",
                            "remediation": "Avoid eval",
                        }
                    ],
                },
                {
                    "file_path": "uncached2.py",
                    "is_safe": True,
                    "findings": [],
                },
            ]
        })
        mock_llm = AsyncMock(return_value=SimpleNamespace(text=llm_payload))
        mock_set_cache = unittest.mock.MagicMock()

        stats: dict = {}
        with patch("utils.cache.get_cached_audit", side_effect=fake_get_cache), \
             patch("utils.cache.set_cached_audit", new=mock_set_cache), \
             patch.object(ai_service, "client", object()), \
             patch.object(ai_service, "call_gemini_audit_async", new=mock_llm):
            results_with_telemetry = await ai_service.run_audit_pipeline(
                self.extract_dir,
                self.files_data,
                telemetry_out=stats,
            )
            results_without_telemetry = await ai_service.run_audit_pipeline(
                self.extract_dir,
                self.files_data,
            )

        self.assertEqual(results_with_telemetry, results_without_telemetry)
        self.assertIn("cached_vuln.py", results_with_telemetry)
        self.assertIn("uncached1.py", results_with_telemetry)
        self.assertIn("uncached2.py", results_with_telemetry)
        self.assertEqual(results_with_telemetry["cached_vuln.py"]["file_path"], "cached_vuln.py")

        self.assertEqual(stats, {
            "static_triage_flagged": 3,
            "static_triage_skipped": 2,
            "audit_cache_hits": 1,
            "audit_llm_files_analyzed": 2,
            "audit_llm_batches": 1,
            "audit_llm_calls_avoided": 3,
        })

        # Without LLM client, llm counters remain 0 while triage/cache counters still populate.
        no_client_stats: dict = {}
        with patch("utils.cache.get_cached_audit", side_effect=fake_get_cache), \
             patch.object(ai_service, "client", None):
            res_no_client = await ai_service.run_audit_pipeline(
                self.extract_dir,
                self.files_data,
                telemetry_out=no_client_stats,
            )

        self.assertEqual(list(res_no_client.keys()), ["cached_vuln.py"])
        self.assertEqual(no_client_stats, {
            "static_triage_flagged": 3,
            "static_triage_skipped": 2,
            "audit_cache_hits": 1,
            "audit_llm_files_analyzed": 0,
            "audit_llm_batches": 0,
            "audit_llm_calls_avoided": 3,
        })


if __name__ == "__main__":
    unittest.main()
