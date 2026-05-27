import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from faultloc import Graph, PassiveFailureLocator, ReservoirThreshold, active_probe
from faultloc.experiments import run_mars_experiment, run_themis_experiment
from faultloc.io import load_edge_list
from faultloc.mars import classify_fault_signature, frequency_rank, mine_frequent_patterns, sbfl_rank
from faultloc.simulation import Failure, mesh_topology
from faultloc.themis import select_monitors, topology_features


def sample_graph():
    return Graph.from_edges([("A", "B"), ("B", "C"), ("C", "D"), ("B", "D")])


class CoreAlgorithmTests(unittest.TestCase):
    def test_reservoir_detects_large_delay_jump(self):
        detector = ReservoirThreshold(sigma_factor=2.0, seed=3)
        decisions = [detector.update(v) for v in [10, 11, 10, 9, 12, 10, 11, 10, 50]]
        self.assertTrue(decisions[-1].is_outlier)

    def test_mars_sbfl_ranks_shared_abnormal_link(self):
        graph = sample_graph()
        abnormal = [graph.shortest_path("A", "C"), graph.shortest_path("A", "D")]
        normal = [graph.shortest_path("C", "D"), graph.shortest_path("D", "C")]
        patterns = mine_frequent_patterns(abnormal, min_support=2)
        ranked = sbfl_rank(abnormal, normal, patterns)
        self.assertIn(ranked[0].pattern, {("A",), ("B",), ("A", "B")})

    def test_mars_frequency_rank_ablation(self):
        graph = sample_graph()
        abnormal = [graph.shortest_path("A", "C"), graph.shortest_path("A", "D")]
        patterns = mine_frequent_patterns(abnormal, min_support=1)
        ranked = frequency_rank(abnormal, patterns)
        self.assertGreaterEqual(ranked[0].score, ranked[-1].score)

    def test_mars_signature_classifies_queue_and_drop(self):
        self.assertEqual(classify_fault_signature({"queue_depth_max": 1500.0, "rtt_delta_ms": 50.0}), "queue/congestion")
        self.assertEqual(classify_fault_signature({"drop_ratio": 0.2, "delivery_ratio": 0.8}), "drop")

    def test_themis_passive_then_active_localizes_link(self):
        graph = sample_graph()
        monitors = select_monitors(graph, 2)
        locator = PassiveFailureLocator()
        locator.fit(graph, monitors)
        failed = ("B", "C")
        features = topology_features(graph, monitors, failed_link=failed)
        pfls = locator.predict(features, top_k=2)
        self.assertEqual(active_probe([p.link for p in pfls], failed), ("B", "C"))

    def test_end_to_end_experiments_return_metrics(self):
        graph = mesh_topology()
        failures = [
            Failure(link=graph.links[0], start_epoch=4, end_epoch=7, kind="delay"),
            Failure(link=graph.links[1], start_epoch=4, end_epoch=7, kind="queue"),
        ]
        mars_metrics, mars_rows = run_mars_experiment(graph, failures, epochs=10, flows_per_failure=24)
        themis_metrics, themis_rows = run_themis_experiment(graph, failures, monitor_count=3, pfls_size=3)
        self.assertEqual(len(mars_rows), 2)
        self.assertEqual(len(themis_rows), 2)
        self.assertGreaterEqual(mars_metrics.top5, 0.0)
        self.assertGreaterEqual(themis_metrics.top3, 0.0)

    def test_load_edge_list(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "topology.edges"
            path.write_text("A B\nB,C\n# comment\n")
            graph = load_edge_list(path)
            self.assertEqual(graph.links, (("A", "B"), ("B", "C")))


if __name__ == "__main__":
    unittest.main()
