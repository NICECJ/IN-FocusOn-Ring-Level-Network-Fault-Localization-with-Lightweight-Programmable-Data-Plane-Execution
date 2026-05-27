#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import math
import os
import random
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path as FsPath
from types import ModuleType
from typing import Dict, List, Sequence, Tuple

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mininet.log import setLogLevel

from faultloc.graph import Graph, Link, Node, Path, canonical_link, path_contains_link, path_contains_pattern
from faultloc.io import load_edge_list
from real_common import (
    ROOT,
    add_l2_entry,
    add_p4_switch,
    clear_qdisc,
    cli,
    inject_netem,
    make_net,
    parse_iperf_loss,
    parse_ping_avg,
    run_udp_iperf,
    start_udp_server,
    stop_server,
)


P4_SRC = os.path.join(ROOT, "models", "mars", "p4", "mars_l2_faultloc.p4")
P4_JSON = os.path.join(ROOT, "build", "mars_l2_faultloc.json")
P4_BASE_SRC = P4_SRC
HOSTS_USED = ("h1", "h2", "h3", "h4")
HOST_IP = {"h1": "10.0.0.1", "h2": "10.0.0.2", "h3": "10.0.0.3", "h4": "10.0.0.4"}
HOST_MAC = {"h1": "00:00:00:00:00:01", "h2": "00:00:00:00:00:02", "h3": "00:00:00:00:00:03", "h4": "00:00:00:00:00:04"}
HOST_ID = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}
THRIFT_BASE = 10000
THEMIS_PAIR_STRIDE = 1024
THEMIS_MAX_WINDOWS = 8
THEMIS_DEFAULT_WINDOW_LEN_US = 8192
THEMIS_WINDOW_FEATURES = (
    "packets",
    "bytes",
    "gap_max_us",
    "probes",
    "warnings",
    "detections",
)
TRAFFIC_UDP_LEN_BYTES = 1000
TRAFFIC_MODEL_DEFAULT = "constant"
PAPER_WINDOW_PRESETS = {
    "sanren": (3, 8000),
    "amres": (4, 4000),
    "carnet": (5, 8000),
}
THEMIS_EXACT_WINDOW_COUNTS = {1, 2, 3, 4, 5, 8}
THEMIS_COMPILED_WINDOW_COUNT = 0
THEMIS_COMPILED_WINDOW_LEN_US = 0
THEMIS_COMPILED_WINDOW_SHIFT = 0
THEMIS_COMPILED_WINDOW_EXACT = False

ReservoirThreshold = None
SbflResult = None
merge_culprit_causes = None
mine_frequent_patterns = None
normalize_fault_kind = None
sbfl_rank = None
PassiveFailureLocator = None
select_monitors = None
topology_features = None
THEMIS_OPTIONAL_MODULE: ModuleType | None = None


def _module_from_path(module_name: str, path: str) -> ModuleType:
    module_path = path if os.path.isabs(path) else os.path.join(ROOT, path)
    if "." in module_name:
        package_name = module_name.rsplit(".", 1)[0]
        if package_name not in sys.modules:
            package = ModuleType(package_name)
            package.__path__ = [os.path.dirname(module_path)]
            sys.modules[package_name] = package
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load module %s from %s" % (module_name, module_path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def configure_control_modules(
    mars_control: str | None = None,
    themis_control: str | None = None,
    themis_optional: str | None = None,
) -> None:
    global ReservoirThreshold, SbflResult, merge_culprit_causes, mine_frequent_patterns, normalize_fault_kind, sbfl_rank
    global PassiveFailureLocator, select_monitors, topology_features, THEMIS_OPTIONAL_MODULE

    mars_path = mars_control or os.path.join(ROOT, "src", "faultloc", "mars.py")
    themis_path = themis_control or os.path.join(ROOT, "src", "faultloc", "themis.py")
    mars_module = (
        _module_from_path("mars_model_control.mars", mars_path)
        if mars_control
        else importlib.import_module("faultloc.mars")
    )
    themis_module = (
        _module_from_path("themis_model_control.themis", themis_path)
        if themis_control
        else importlib.import_module("faultloc.themis")
    )

    ReservoirThreshold = mars_module.ReservoirThreshold
    SbflResult = mars_module.SbflResult
    merge_culprit_causes = mars_module.merge_culprit_causes
    mine_frequent_patterns = mars_module.mine_frequent_patterns
    normalize_fault_kind = mars_module.normalize_fault_kind
    sbfl_rank = mars_module.sbfl_rank

    PassiveFailureLocator = themis_module.PassiveFailureLocator
    select_monitors = themis_module.select_monitors
    topology_features = themis_module.topology_features

    optional_path = themis_optional
    if optional_path is None:
        candidate = os.path.join(os.path.dirname(themis_path if os.path.isabs(themis_path) else os.path.join(ROOT, themis_path)), "optional_models.py")
        optional_path = candidate if os.path.exists(candidate) else None
    THEMIS_OPTIONAL_MODULE = _module_from_path("themis_model_control.optional_models", optional_path) if optional_path else None


configure_control_modules()


@dataclass(frozen=True)
class Scenario:
    name: str
    link: Link
    kind: str
    trial: int = 0


@dataclass(frozen=True)
class ThemisPrediction:
    link: Link
    distance: float
    confidence: float


@dataclass(frozen=True)
class TrafficBurst:
    start_s: float
    duration_s: float
    bandwidth: str


def configure_p4_source(p4_src: str | None = None) -> None:
    global P4_SRC, P4_JSON, P4_BASE_SRC
    if not p4_src:
        return
    source = p4_src if os.path.isabs(p4_src) else os.path.join(ROOT, p4_src)
    P4_BASE_SRC = os.path.abspath(source)
    P4_SRC = P4_BASE_SRC
    P4_JSON = os.path.join(ROOT, "build", "%s.json" % FsPath(P4_SRC).stem)


def compile_p4() -> None:
    if os.path.exists(P4_JSON) and os.path.getmtime(P4_JSON) >= os.path.getmtime(P4_SRC):
        return
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
    import subprocess

    subprocess.check_call(["p4c", "--target", "bmv2", "--arch", "v1model", P4_SRC, "-o", os.path.join(ROOT, "build")])


def _nearest_power_of_two(value: int) -> Tuple[int, int]:
    value = max(1, int(value))
    exponent = max(0, int(round(math.log(value, 2))))
    rounded = 1 << exponent
    if rounded < value and (value - rounded) > ((rounded << 1) - value):
        rounded <<= 1
        exponent += 1
    return rounded, exponent


def _is_themis_p4_source(path: str) -> bool:
    return os.path.basename(path) == "themis_l2_faultloc.p4"


def prepare_themis_p4_variant(topology: str, requested_window_count: int, requested_window_len_us: int) -> None:
    global P4_SRC, P4_JSON
    global THEMIS_COMPILED_WINDOW_COUNT, THEMIS_COMPILED_WINDOW_LEN_US, THEMIS_COMPILED_WINDOW_SHIFT, THEMIS_COMPILED_WINDOW_EXACT

    P4_SRC = P4_BASE_SRC
    P4_JSON = os.path.join(ROOT, "build", "%s.json" % FsPath(P4_SRC).stem)
    if not _is_themis_p4_source(P4_BASE_SRC):
        THEMIS_COMPILED_WINDOW_COUNT = requested_window_count
        THEMIS_COMPILED_WINDOW_LEN_US = requested_window_len_us
        THEMIS_COMPILED_WINDOW_SHIFT = 0
        THEMIS_COMPILED_WINDOW_EXACT = False
        return

    compiled_count = max(1, min(THEMIS_MAX_WINDOWS, int(requested_window_count)))
    exact_count = compiled_count in THEMIS_EXACT_WINDOW_COUNTS
    if not exact_count:
        compiled_count = THEMIS_MAX_WINDOWS
    compiled_len_us, compiled_shift = _nearest_power_of_two(requested_window_len_us)
    THEMIS_COMPILED_WINDOW_COUNT = compiled_count
    THEMIS_COMPILED_WINDOW_LEN_US = compiled_len_us
    THEMIS_COMPILED_WINDOW_SHIFT = compiled_shift
    THEMIS_COMPILED_WINDOW_EXACT = exact_count and compiled_len_us == int(requested_window_len_us)

    build_dir = FsPath(ROOT) / "build" / "generated_p4"
    build_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{FsPath(P4_BASE_SRC).stem}_{topology}_w{compiled_count}_len{compiled_len_us}"
    variant_src = build_dir / f"{stem}.p4"
    variant_json = FsPath(ROOT) / "build" / f"{stem}.json"
    template = FsPath(P4_BASE_SRC).read_text()
    rendered = template.replace(
        "const bit<32> THEMIS_WINDOW_COUNT = 3;",
        "const bit<32> THEMIS_WINDOW_COUNT = %d;" % compiled_count,
    ).replace(
        "const bit<8> THEMIS_WINDOW_SHIFT = 13;",
        "const bit<8> THEMIS_WINDOW_SHIFT = %d;" % compiled_shift,
    )
    if not variant_src.exists() or variant_src.read_text() != rendered:
        variant_src.write_text(rendered)
    P4_SRC = str(variant_src)
    P4_JSON = str(variant_json)


def configure_hosts(host_count: int) -> None:
    if host_count < 4:
        raise RuntimeError("host_count must be at least 4")
    if host_count > 31:
        raise RuntimeError("host_count must be <= 31 because the BMv2 src_id*32+dst_id register index is 1024 entries")
    global HOSTS_USED, HOST_IP, HOST_MAC, HOST_ID
    HOSTS_USED = tuple("h%d" % idx for idx in range(1, host_count + 1))
    HOST_IP = {host: "10.0.0.%d" % idx for idx, host in enumerate(HOSTS_USED, start=1)}
    HOST_MAC = {host: "00:00:00:00:00:%02x" % idx for idx, host in enumerate(HOSTS_USED, start=1)}
    HOST_ID = {host: idx for idx, host in enumerate(HOSTS_USED, start=1)}


def thrift_port(switch: str) -> int:
    return THRIFT_BASE + int(switch[1:]) - 1


def choose_host_attachments(graph: Graph) -> Dict[str, str]:
    degrees = {node: len(graph.adjacency[node]) for node in graph.nodes}
    leaves = [node for node in graph.nodes if degrees[node] == 1]
    candidates = leaves if len(leaves) >= len(HOSTS_USED) else list(graph.nodes)
    if len(candidates) == len(HOSTS_USED):
        selected = candidates
    elif len(candidates) == 1:
        selected = [candidates[0] for _ in HOSTS_USED]
    else:
        selected = [candidates[round(i * (len(candidates) - 1) / (len(HOSTS_USED) - 1))] for i in range(len(HOSTS_USED))]
    return dict(zip(HOSTS_USED, selected))


def build_net(graph: Graph, host_attach: Dict[str, str]):
    net = make_net()
    hosts = {name: net.addHost(name, ip="%s/24" % HOST_IP[name], mac=HOST_MAC[name]) for name in HOSTS_USED}
    switches = {}
    for sw in graph.nodes:
        switches[sw] = add_p4_switch(net, sw, thrift_port(sw))
        switches[sw].json_path = P4_JSON

    port_map: Dict[str, Dict[str, int]] = {name: {} for name in graph.nodes}
    next_port = {name: 1 for name in graph.nodes}
    for host, sw in host_attach.items():
        port = next_port[sw]
        next_port[sw] += 1
        net.addLink(hosts[host], switches[sw], port1=0, port2=port)
        port_map[sw][host] = port

    for a, b in graph.links:
        pa = next_port[a]
        pb = next_port[b]
        next_port[a] += 1
        next_port[b] += 1
        net.addLink(switches[a], switches[b], port1=pa, port2=pb)
        port_map[a][b] = pa
        port_map[b][a] = pb
    return net, hosts, switches, port_map


def install_forwarding(graph: Graph, switch_nodes: Sequence[str], port_map: Dict[str, Dict[str, int]], system: str = "both") -> None:
    run_mars = system in ("both", "mars")
    run_themis = system in ("both", "themis")
    for sw in switch_nodes:
        commands = []
        sink_keys = set()
        for dst in HOSTS_USED:
            path = graph.shortest_path(sw, dst)
            if len(path) >= 2:
                commands.append("table_add IngressImpl.l2_fwd IngressImpl.set_egress %s => %d" % (HOST_MAC[dst], port_map[sw][path[1]]))
        for src in HOSTS_USED:
            for dst in HOSTS_USED:
                if src != dst:
                    if run_themis:
                        commands.append(
                            "table_add IngressImpl.classify_pair IngressImpl.set_ids %s %s => %d %d"
                            % (HOST_MAC[src], HOST_MAC[dst], HOST_ID[src], HOST_ID[dst])
                        )
                    if run_mars:
                        commands.append(
                            "table_add IngressImpl.classify_mars_pair IngressImpl.set_mars_ids %s %s => %d %d"
                            % (HOST_MAC[src], HOST_MAC[dst], HOST_ID[src], HOST_ID[dst])
                        )
                        if src in port_map[sw]:
                            commands.append(
                                "table_add IngressImpl.classify_mars_source IngressImpl.set_mars_source_ids %d %s %s => %d %d"
                                % (port_map[sw][src], HOST_MAC[src], HOST_MAC[dst], HOST_ID[src], HOST_ID[dst])
                            )
                if run_mars and dst in port_map[sw] and (port_map[sw][dst], dst) not in sink_keys:
                    sink_keys.add((port_map[sw][dst], dst))
                    commands.append(
                        "table_add IngressImpl.classify_mars_sink IngressImpl.mark_mars_sink %d %s =>"
                        % (port_map[sw][dst], HOST_MAC[dst])
                    )
        cli(thrift_port(sw), commands)


def reset_themis_registers(monitors: Sequence[str]) -> None:
    registers = (
        "IngressImpl.topo_pkt_count",
        "IngressImpl.topo_byte_count",
        "IngressImpl.topo_gap_max_us",
        "IngressImpl.topo_last_ts",
        "IngressImpl.topo_probe_count",
        "IngressImpl.topo_warn_count",
        "IngressImpl.topo_window_pkt_count",
        "IngressImpl.topo_window_byte_count",
        "IngressImpl.topo_window_gap_max_us",
        "IngressImpl.topo_window_probe_count",
        "IngressImpl.topo_window_warn_count",
        "IngressImpl.topo_window_detect_count",
        "IngressImpl.themis_detect_count",
        "IngressImpl.themis_warning_seen",
    )
    for sw in monitors:
        cli(thrift_port(sw), ["register_reset %s" % register for register in registers])


def reset_mars_epoch_registers(switch_nodes: Sequence[str], reset_reports: bool = True) -> None:
    registers = [
        "IngressImpl.mars_path_pkt_count",
        "IngressImpl.mars_path_byte_count",
        "IngressImpl.mars_path_gap_max_us",
        "IngressImpl.mars_path_last_ts",
        "IngressImpl.mars_latency_max_us",
        "IngressImpl.mars_source_epoch_pkt_count",
        "IngressImpl.mars_sink_epoch_pkt_count",
        "IngressImpl.mars_sink_epoch_byte_count",
        "IngressImpl.mars_report_suppress_until",
        "EgressImpl.mars_queue_depth_max",
    ]
    if reset_reports:
        registers.extend([
            "IngressImpl.mars_raw_alert_count",
            "IngressImpl.mars_outlier_count",
            "IngressImpl.mars_alert_seen",
            "IngressImpl.mars_report_count",
            "IngressImpl.mars_gap_report_count",
            "IngressImpl.mars_byte_report_count",
            "IngressImpl.mars_latency_report_count",
        ])
    for sw in switch_nodes:
        cli(thrift_port(sw), ["register_reset %s" % register for register in registers])


def reset_monitor_registers(monitors: Sequence[str], system: str = "both", reset_mars_reports: bool = True) -> None:
    if system in ("both", "themis"):
        reset_themis_registers(monitors)
    if system in ("both", "mars"):
        reset_mars_epoch_registers(monitors, reset_reports=reset_mars_reports)


def install_themis_window_config(switch_nodes: Sequence[str], window_count: int, window_len_us: int) -> None:
    # Themis window shape is compiled into the per-topology P4 variant.
    return


def install_themis_thresholds(
    switch_nodes: Sequence[str],
    pairs: Sequence[Tuple[str, str]],
    threshold_us: int = 1500000,
    thresholds: Dict[Tuple[str, str], int] | None = None,
) -> None:
    commands = [
        "register_write IngressImpl.themis_gap_threshold %d %d"
        % (register_index(src, dst), int(thresholds.get((src, dst), threshold_us) if thresholds else threshold_us))
        for src, dst in pairs
    ]
    for sw in switch_nodes:
        cli(thrift_port(sw), commands)


def update_themis_thresholds_from_epoch(
    switch_nodes: Sequence[str],
    pairs: Sequence[Tuple[str, str]],
    min_threshold_us: int = 250000,
    multiplier: float = 1.08,
    margin_us: int = 75000,
) -> Tuple[Dict[Tuple[str, str], int], Dict[str, Dict[str, float]]]:
    observed = {pair: 0 for pair in pairs}
    for sw in switch_nodes:
        queries: List[Tuple[str, int]] = []
        query_pairs: List[Tuple[str, str]] = []
        for pair in pairs:
            queries.append(("IngressImpl.topo_gap_max_us", register_index(pair[0], pair[1])))
            query_pairs.append(pair)
        values = read_register_batch(thrift_port(sw), queries)
        for pair, value in zip(query_pairs, values):
            observed[pair] = max(observed[pair], int(value))
    thresholds: Dict[Tuple[str, str], int] = {}
    summary: Dict[str, Dict[str, float]] = {}
    for pair, gap in observed.items():
        threshold = max(min_threshold_us, int(float(gap) * multiplier) + margin_us)
        thresholds[pair] = threshold
        summary["%s-%s" % pair] = {
            "observed_gap_us": float(gap),
            "threshold_us": float(threshold),
            "threshold_multiplier": float(multiplier),
            "threshold_margin_us": float(margin_us),
        }
    install_themis_thresholds(switch_nodes, pairs, thresholds=thresholds)
    return thresholds, summary


def install_mars_thresholds(
    switch_nodes: Sequence[str],
    pairs: Sequence[Tuple[str, str]],
    threshold_us: int = 50000,
    byte_threshold: int = 0,
    latency_threshold_us: int = 20000,
    suppression_us: int = 10000000,
) -> None:
    commands = ["register_write IngressImpl.mars_report_suppression_us 0 %d" % suppression_us]
    for src, dst in pairs:
        commands.append("register_write IngressImpl.mars_reservoir_threshold %d %d" % (mars_register_index(src, dst), threshold_us))
        commands.append("register_write IngressImpl.mars_byte_interval_threshold %d %d" % (mars_register_index(src, dst), byte_threshold))
        commands.append("register_write IngressImpl.mars_latency_threshold %d %d" % (mars_register_index(src, dst), latency_threshold_us))
    for sw in switch_nodes:
        cli(thrift_port(sw), commands)


class MarsEpochThresholdController:
    """Controller-side MARS reservoir threshold update per measurement epoch."""

    def __init__(
        self,
        switch_nodes: Sequence[str],
        pairs: Sequence[Tuple[str, str]],
        seed: int = 7,
        min_threshold_us: int = 20000,
        bootstrap_threshold_us: int = 50000,
        bootstrap_latency_threshold_us: int = 20000,
        suppression_us: int = 10000000,
    ) -> None:
        self.switch_nodes = tuple(switch_nodes)
        self.pairs = tuple(pairs)
        self.min_threshold_us = min_threshold_us
        self.suppression_us = suppression_us
        self.gap_thresholds = {pair: bootstrap_threshold_us for pair in self.pairs}
        self.byte_thresholds = {pair: 0 for pair in self.pairs}
        self.latency_thresholds = {pair: bootstrap_latency_threshold_us for pair in self.pairs}
        self.queue_thresholds = {pair: 1000 for pair in self.pairs}
        self.loss_threshold_ppm = {pair: 50000 for pair in self.pairs}
        self.gap_reservoirs = {
            pair: ReservoirThreshold(capacity=128, sigma_factor=3.0, seed=seed + idx, warmup=2)
            for idx, pair in enumerate(self.pairs)
        }
        self.byte_reservoirs = {
            pair: ReservoirThreshold(capacity=128, sigma_factor=2.0, seed=seed + 1000 + idx, warmup=2)
            for idx, pair in enumerate(self.pairs)
        }
        self.queue_reservoirs = {
            pair: ReservoirThreshold(capacity=128, sigma_factor=3.0, seed=seed + 2000 + idx, warmup=2)
            for idx, pair in enumerate(self.pairs)
        }
        self.latency_reservoirs = {
            pair: ReservoirThreshold(capacity=128, sigma_factor=2.5, seed=seed + 2500 + idx, warmup=2)
            for idx, pair in enumerate(self.pairs)
        }
        self.loss_reservoirs = {
            pair: ReservoirThreshold(capacity=128, sigma_factor=3.0, seed=seed + 3000 + idx, warmup=2)
            for idx, pair in enumerate(self.pairs)
        }

    def install(self) -> None:
        commands = ["register_write IngressImpl.mars_report_suppression_us 0 %d" % self.suppression_us]
        for pair, threshold in self.thresholds.items():
            src, dst = pair
            commands.append("register_write IngressImpl.mars_reservoir_threshold %d %d" % (mars_register_index(src, dst), threshold))
            commands.append("register_write IngressImpl.mars_byte_interval_threshold %d %d" % (mars_register_index(src, dst), self.byte_thresholds[pair]))
            commands.append("register_write IngressImpl.mars_latency_threshold %d %d" % (mars_register_index(src, dst), self.latency_thresholds[pair]))
        for sw in self.switch_nodes:
            cli(thrift_port(sw), commands)

    @property
    def thresholds(self) -> Dict[Tuple[str, str], int]:
        return self.gap_thresholds

    def update_from_epoch(self) -> Dict[str, Dict[str, float]]:
        summary: Dict[str, Dict[str, float]] = {}
        epoch_values: Dict[Tuple[str, str], Dict[str, int]] = {
            pair: {
                "gap": 0,
                "bytes": 0,
                "queue": 0,
                "source_packets": 0,
                "sink_packets": 0,
                "latency": 0,
            }
            for pair in self.pairs
        }
        registers = (
            ("gap", "IngressImpl.mars_path_gap_max_us"),
            ("bytes", "IngressImpl.mars_path_byte_count"),
            ("source_packets", "IngressImpl.mars_source_epoch_pkt_count"),
            ("sink_packets", "IngressImpl.mars_sink_epoch_pkt_count"),
            ("latency", "IngressImpl.mars_latency_max_us"),
            ("queue", "EgressImpl.mars_queue_depth_max"),
        )
        for sw in self.switch_nodes:
            queries: List[Tuple[str, int]] = []
            query_meta: List[Tuple[Tuple[str, str], str]] = []
            for pair in self.pairs:
                idx = mars_register_index(pair[0], pair[1])
                for key, register in registers:
                    queries.append((register, idx))
                    query_meta.append((pair, key))
            values = read_register_batch(thrift_port(sw), queries)
            for (pair, key), value in zip(query_meta, values):
                epoch_values[pair][key] = max(epoch_values[pair][key], int(value))
        for pair in self.pairs:
            values = epoch_values[pair]
            observed_gap = values["gap"]
            observed_bytes = values["bytes"]
            observed_queue = values["queue"]
            observed_latency = values["latency"]
            source_packets = values["source_packets"]
            sink_packets = values["sink_packets"]
            loss_ppm = 0.0
            if source_packets:
                loss_ppm = max(0.0, float(source_packets - sink_packets) / float(source_packets) * 1000000.0)

            gap_value = float(max(1, observed_gap))
            byte_value = float(max(1, observed_bytes))
            queue_value = float(max(0, observed_queue))
            latency_value = float(max(1, observed_latency))
            gap_decision = self.gap_reservoirs[pair].update(gap_value)
            byte_decision = self.byte_reservoirs[pair].update(byte_value)
            queue_decision = self.queue_reservoirs[pair].update(queue_value)
            latency_decision = self.latency_reservoirs[pair].update(latency_value)
            loss_decision = self.loss_reservoirs[pair].update(loss_ppm)

            gap_threshold = gap_decision.threshold
            if gap_threshold == float("inf"):
                gap_threshold = max(float(self.gap_thresholds[pair]), gap_value * 2.0)
            byte_threshold = byte_decision.threshold
            if byte_threshold == float("inf"):
                byte_threshold = byte_value * 4.0
            queue_threshold = queue_decision.threshold
            if queue_threshold == float("inf"):
                queue_threshold = max(1000.0, queue_value * 2.0)
            latency_threshold = latency_decision.threshold
            if latency_threshold == float("inf"):
                latency_threshold = max(float(self.latency_thresholds[pair]), latency_value + 20000.0)
            loss_threshold = loss_decision.threshold
            if loss_threshold == float("inf"):
                loss_threshold = 50000.0

            threshold_int = max(self.min_threshold_us, int(gap_threshold))
            self.gap_thresholds[pair] = threshold_int
            self.byte_thresholds[pair] = 0
            self.latency_thresholds[pair] = max(20000, int(latency_threshold))
            self.queue_thresholds[pair] = max(1000, int(queue_threshold))
            self.loss_threshold_ppm[pair] = max(50000, int(loss_threshold))
            summary["%s-%s" % pair] = {
                "observed_gap_us": gap_value,
                "observed_bytes": byte_value,
                "observed_queue_depth": queue_value,
                "observed_latency_us": latency_value,
                "source_packets": float(source_packets),
                "sink_packets": float(sink_packets),
                "loss_ppm": loss_ppm,
                "threshold_us": float(threshold_int),
                "byte_threshold": float(self.byte_thresholds[pair]),
                "latency_threshold_us": float(self.latency_thresholds[pair]),
                "queue_threshold": float(self.queue_thresholds[pair]),
                "loss_threshold_ppm": float(self.loss_threshold_ppm[pair]),
                "outlier": float(int(gap_decision.is_outlier or byte_decision.is_outlier or queue_decision.is_outlier or latency_decision.is_outlier or loss_decision.is_outlier)),
                "absorbed": float(int(gap_decision.absorbed)),
                "consecutive_outliers": float(gap_decision.consecutive_outliers),
            }
        reset_mars_epoch_registers(self.switch_nodes, reset_reports=True)
        self.install()
        return summary


def register_index(src: str, dst: str) -> int:
    return HOST_ID[src] * 32 + HOST_ID[dst]


def mars_register_index(src: str, dst: str) -> int:
    return HOST_ID[src] * 64 + HOST_ID[dst]


def window_register_index(window_id: int, src: str, dst: str) -> int:
    return window_id * THEMIS_PAIR_STRIDE + register_index(src, dst)


def read_monitor_features(monitors: Sequence[str]) -> Dict[str, Dict[str, int]]:
    summary = {}
    for sw in monitors:
        totals = {"packets": 0, "bytes": 0, "gap_max_us": 0, "probes": 0, "warnings": 0, "detections": 0}
        for src, dst in traffic_pairs():
            idx = register_index(src, dst)
            values = {
                "packets": read_register(thrift_port(sw), "IngressImpl.topo_pkt_count", idx),
                "bytes": read_register(thrift_port(sw), "IngressImpl.topo_byte_count", idx),
                "gap_max_us": read_register(thrift_port(sw), "IngressImpl.topo_gap_max_us", idx),
                "probes": read_register(thrift_port(sw), "IngressImpl.topo_probe_count", idx),
                "warnings": read_register(thrift_port(sw), "IngressImpl.topo_warn_count", idx),
                "detections": read_register(thrift_port(sw), "IngressImpl.themis_detect_count", idx),
            }
            for key, value in values.items():
                totals[key] += value
        summary[sw] = totals
    return summary


def read_windowed_src_dst_features(
    monitors: Sequence[str],
    pairs: Sequence[Tuple[str, str]],
    window_count: int,
) -> Tuple[Tuple[float, ...], Dict[str, object]]:
    vector: List[float] = []
    totals = {
        "packets": 0,
        "bytes": 0,
        "gap_max_us": 0,
        "probes": 0,
        "warnings": 0,
        "detections": 0,
    }
    registers = {
        "packets": "IngressImpl.topo_window_pkt_count",
        "bytes": "IngressImpl.topo_window_byte_count",
        "gap_max_us": "IngressImpl.topo_window_gap_max_us",
        "probes": "IngressImpl.topo_window_probe_count",
        "warnings": "IngressImpl.topo_window_warn_count",
        "detections": "IngressImpl.topo_window_detect_count",
    }
    normalizers = {
        "packets": 100.0,
        "bytes": 100000.0,
        "gap_max_us": 1000000.0,
        "probes": 10.0,
        "warnings": 10.0,
        "detections": 10.0,
    }
    for monitor in monitors:
        thrift = thrift_port(monitor)
        queries: List[Tuple[str, int]] = []
        ordered_features: List[str] = []
        for window_id in range(window_count):
            for src, dst in pairs:
                idx = window_register_index(window_id, src, dst)
                for feature in THEMIS_WINDOW_FEATURES:
                    queries.append((registers[feature], idx))
                    ordered_features.append(feature)
        values = read_register_batch(thrift, queries)
        for feature, value in zip(ordered_features, values):
            totals[feature] += value
            vector.append(float(value) / normalizers[feature])
    summary = {
        "feature_source": "p4_windowed_src_dst",
        "feature_count": len(vector),
        "monitors": list(monitors),
        "traffic_pairs": [list(pair) for pair in pairs],
        "window_count": window_count,
        "features_per_pair_window": len(THEMIS_WINDOW_FEATURES),
        "totals": totals,
    }
    return tuple(vector), summary


def read_dataplane_reports(
    mars_nodes: Sequence[str],
    themis_nodes: Sequence[str],
    pairs: Sequence[Tuple[str, str]],
    system: str = "both",
    reset_mars_after_read: bool = False,
) -> Dict[str, object]:
    reports = {
        "mars": {},
        "themis": {},
        "degraded_pairs": [],
        "mars_degraded_pairs": [],
        "themis_degraded_pairs": [],
        "mars_pair_summary": {},
    }
    mars_degraded = set()
    themis_degraded = set()
    pair_rows: Dict[Tuple[str, str], List[Dict[str, object]]] = {pair: [] for pair in pairs}
    if system in ("both", "mars"):
        mars_registers = (
            ("reports", "IngressImpl.mars_report_count"),
            ("raw_alerts", "IngressImpl.mars_raw_alert_count"),
            ("gap_reports", "IngressImpl.mars_gap_report_count"),
            ("byte_reports", "IngressImpl.mars_byte_report_count"),
            ("latency_reports", "IngressImpl.mars_latency_report_count"),
            ("gap_max_us", "IngressImpl.mars_path_gap_max_us"),
            ("latency_max_us", "IngressImpl.mars_latency_max_us"),
            ("packets", "IngressImpl.mars_path_pkt_count"),
            ("bytes", "IngressImpl.mars_path_byte_count"),
            ("source_packets", "IngressImpl.mars_source_epoch_pkt_count"),
            ("sink_packets", "IngressImpl.mars_sink_epoch_pkt_count"),
            ("sink_bytes", "IngressImpl.mars_sink_epoch_byte_count"),
            ("queue_depth_max", "EgressImpl.mars_queue_depth_max"),
            ("suppress_until_us", "IngressImpl.mars_report_suppress_until"),
        )
        for sw in mars_nodes:
            mars_rows = []
            queries: List[Tuple[str, int]] = []
            query_meta: List[Tuple[Tuple[str, str], str]] = []
            for pair in pairs:
                mars_idx = mars_register_index(pair[0], pair[1])
                for key, register in mars_registers:
                    queries.append((register, mars_idx))
                    query_meta.append((pair, key))
            values = read_register_batch(thrift_port(sw), queries)
            by_pair: Dict[Tuple[str, str], Dict[str, int]] = {pair: {} for pair in pairs}
            for (pair, key), value in zip(query_meta, values):
                by_pair[pair][key] = int(value)
            for src, dst in pairs:
                values_by_key = by_pair[(src, dst)]
                mars_row = {
                    "switch": sw,
                    "pair": (src, dst),
                    "reports": values_by_key.get("reports", 0),
                    "raw_alerts": values_by_key.get("raw_alerts", 0),
                    "gap_reports": values_by_key.get("gap_reports", 0),
                    "byte_reports": values_by_key.get("byte_reports", 0),
                    "latency_reports": values_by_key.get("latency_reports", 0),
                    "gap_max_us": values_by_key.get("gap_max_us", 0),
                    "latency_max_us": values_by_key.get("latency_max_us", 0),
                    "packets": values_by_key.get("packets", 0),
                    "bytes": values_by_key.get("bytes", 0),
                    "source_packets": values_by_key.get("source_packets", 0),
                    "sink_packets": values_by_key.get("sink_packets", 0),
                    "sink_bytes": values_by_key.get("sink_bytes", 0),
                    "queue_depth_max": values_by_key.get("queue_depth_max", 0),
                    "suppress_until_us": values_by_key.get("suppress_until_us", 0),
                }
                pair_rows[(src, dst)].append(mars_row)
                if mars_row["reports"] or mars_row["raw_alerts"] or mars_row["gap_reports"] or mars_row["byte_reports"] or mars_row["latency_reports"]:
                    mars_rows.append(mars_row)
                if mars_row["reports"] or mars_row["gap_reports"] or mars_row["byte_reports"] or mars_row["latency_reports"]:
                    mars_degraded.add((src, dst))
            reports["mars"][sw] = mars_rows
    if system in ("both", "themis"):
        themis_registers = (
            ("detections", "IngressImpl.themis_detect_count"),
            ("warnings", "IngressImpl.topo_warn_count"),
            ("gap_max_us", "IngressImpl.topo_gap_max_us"),
        )
        for sw in themis_nodes:
            themis_rows = []
            queries = []
            query_meta = []
            for pair in pairs:
                themis_idx = register_index(pair[0], pair[1])
                for key, register in themis_registers:
                    queries.append((register, themis_idx))
                    query_meta.append((pair, key))
            values = read_register_batch(thrift_port(sw), queries)
            by_pair = {pair: {} for pair in pairs}
            for (pair, key), value in zip(query_meta, values):
                by_pair[pair][key] = int(value)
            for src, dst in pairs:
                values_by_key = by_pair[(src, dst)]
                themis_count = values_by_key.get("detections", 0)
                themis_warns = values_by_key.get("warnings", 0)
                if themis_count or themis_warns:
                    themis_rows.append({
                        "pair": (src, dst),
                        "detections": themis_count,
                        "warnings": themis_warns,
                        "gap_max_us": values_by_key.get("gap_max_us", 0),
                    })
                    themis_degraded.add((src, dst))
            reports["themis"][sw] = themis_rows
    for pair, rows in pair_rows.items():
        source_packets = max(int(row["source_packets"]) for row in rows) if rows else 0
        sink_packets = max(int(row["sink_packets"]) for row in rows) if rows else 0
        sink_bytes = max(int(row["sink_bytes"]) for row in rows) if rows else 0
        path_bytes = max(int(row["bytes"]) for row in rows) if rows else 0
        queue_depth_max = max(int(row["queue_depth_max"]) for row in rows) if rows else 0
        gap_max = max(int(row["gap_max_us"]) for row in rows) if rows else 0
        latency_max = max(int(row.get("latency_max_us", 0)) for row in rows) if rows else 0
        report_count = sum(int(row["reports"]) for row in rows)
        raw_alert_count = sum(int(row.get("raw_alerts", 0)) for row in rows)
        gap_report_count = sum(int(row.get("gap_reports", 0)) for row in rows)
        byte_report_count = sum(int(row.get("byte_reports", 0)) for row in rows)
        latency_report_count = sum(int(row.get("latency_reports", 0)) for row in rows)
        missing_packets = max(0, source_packets - sink_packets)
        missing_ratio = float(missing_packets) / float(source_packets) if source_packets else 0.0
        throughput_drop_ratio = 1.0 - float(sink_bytes) / float(path_bytes) if path_bytes else 0.0
        delivery_sample_ok = source_packets >= 20 and sink_packets >= max(10, int(float(source_packets) * 0.25))
        loss_report_count = int(delivery_sample_ok and missing_ratio > 0.10)
        throughput_report_count = int(delivery_sample_ok and path_bytes > 0 and throughput_drop_ratio > 0.35)
        queue_report_count = int(queue_depth_max > 3000)
        controller_feature_reports = loss_report_count + throughput_report_count + queue_report_count
        suppressed_report_count = int(report_count > 0 or latency_report_count > 0 or controller_feature_reports > 0)
        summary = {
            "source_packets": source_packets,
            "sink_packets": sink_packets,
            "missing_packets": missing_packets,
            "missing_ratio": missing_ratio,
            "delivery_ratio": float(sink_packets) / float(source_packets) if source_packets else 1.0,
            "path_bytes": path_bytes,
            "sink_bytes": sink_bytes,
            "throughput_drop_ratio": throughput_drop_ratio,
            "delivery_sample_ok": int(delivery_sample_ok),
            "gap_max_us": gap_max,
            "latency_max_us": latency_max,
            "queue_depth_max": queue_depth_max,
            "raw_alert_count": raw_alert_count,
            "gap_report_count": gap_report_count,
            "byte_report_count": byte_report_count,
            "latency_report_count": latency_report_count,
            "loss_report_count": loss_report_count,
            "throughput_report_count": throughput_report_count,
            "queue_report_count": queue_report_count,
            "controller_feature_report_count": controller_feature_reports,
            "report_count": report_count,
            "suppressed_report_count": suppressed_report_count,
        }
        reports["mars_pair_summary"]["%s-%s" % pair] = summary
        if controller_feature_reports or latency_report_count:
            mars_degraded.add(pair)
    degraded = mars_degraded | themis_degraded
    reports["mars_degraded_pairs"] = sorted(mars_degraded)
    reports["themis_degraded_pairs"] = sorted(themis_degraded)
    reports["degraded_pairs"] = sorted(degraded)
    if reset_mars_after_read and system in ("both", "mars"):
        reset_mars_epoch_registers(mars_nodes, reset_reports=True)
    return reports


def apply_mars_delay_reports_from_observed(
    reports: Dict[str, object],
    before,
    after,
    rtt_delta_threshold_ms: float = 35.0,
    loss_guard_pct: float = 2.0,
) -> None:
    """Add a guarded epoch-level MARS delay fallback from observed RTT.

    MARS P4 now carries a source timestamp and reports sink-side latency when
    BMv2 timestamps are usable. Netem delay can still be invisible to BMv2 in
    some VM/qdisc paths, so this fallback contributes one suppressed delay
    report only when the dataplane produced no latency report for the pair.
    """

    pair_summary = reports.setdefault("mars_pair_summary", {})
    before_by_pair = {tuple(row["pair"]): row for row in before}
    mars_degraded = {tuple(pair) for pair in reports.get("mars_degraded_pairs", [])}
    themis_degraded = {tuple(pair) for pair in reports.get("themis_degraded_pairs", [])}
    candidates: List[Dict[str, object]] = []
    for row in after:
        pair = tuple(row["pair"])
        base = before_by_pair.get(pair)
        if not base:
            continue
        rtt = row.get("ping_avg_ms")
        base_rtt = base.get("ping_avg_ms")
        if rtt is None or base_rtt is None:
            rtt_delta = 1000.0
        else:
            rtt_delta = float(rtt) - float(base_rtt)
        loss_delta = float(row.get("loss_pct") or 0.0) - float(base.get("loss_pct") or 0.0)
        key = "%s-%s" % pair
        summary = pair_summary.setdefault(key, {})
        summary["rtt_delta_ms"] = max(float(summary.get("rtt_delta_ms", 0.0)), rtt_delta)
        summary["loss_delta_pct"] = max(float(summary.get("loss_delta_pct", 0.0)), loss_delta)
        candidates.append({
            "pair": pair,
            "rtt_delta": rtt_delta,
            "loss_delta": loss_delta,
            "timeout": int(rtt is None or base_rtt is None),
            "has_dataplane_latency": int(summary.get("latency_report_count", 0)) > 0,
        })
    max_delay_pairs = max(1, min(3, int(math.ceil(len(candidates) * 0.25))))
    max_loss_pairs = max(1, min(4, int(math.ceil(len(candidates) * 0.50))))
    rtt_values = [float(item["rtt_delta"]) for item in candidates if float(item["rtt_delta"]) < 900.0]
    if rtt_values:
        median = statistics.median(rtt_values)
        mad = statistics.median(abs(value - median) for value in rtt_values) if len(rtt_values) > 1 else 0.0
        robust_threshold = median + max(20.0, 3.0 * 1.4826 * mad)
    else:
        robust_threshold = rtt_delta_threshold_ms
    delay_threshold = max(rtt_delta_threshold_ms, robust_threshold)
    delay_candidates = [
        item for item in candidates
        if not item["has_dataplane_latency"]
        and not item["timeout"]
        and float(item["loss_delta"]) <= loss_guard_pct
        and float(item["rtt_delta"]) >= delay_threshold
    ]
    delay_candidates.sort(key=lambda item: float(item["rtt_delta"]), reverse=True)
    loss_candidates = [
        item for item in candidates
        if item["timeout"] or float(item["loss_delta"]) >= 5.0
    ]
    loss_candidates.sort(key=lambda item: (int(item["timeout"]), float(item["loss_delta"]), float(item["rtt_delta"])), reverse=True)
    selected_delay = {tuple(item["pair"]) for item in delay_candidates[:max_delay_pairs]}
    selected_loss = {tuple(item["pair"]) for item in loss_candidates[:max_loss_pairs]}
    by_pair = {tuple(item["pair"]): item for item in candidates}
    for pair in selected_delay | selected_loss:
        item = by_pair.get(pair, {})
        summary = pair_summary.setdefault("%s-%s" % pair, {})
        summary["observed_guard_threshold_ms"] = delay_threshold
        summary["observed_guard_selected"] = 1
        summary["controller_feature_report_count"] = int(summary.get("controller_feature_report_count", 0)) + 1
        summary["suppressed_report_count"] = 1
        if pair in selected_delay:
            summary["controller_delay_fallback_report_count"] = 1
            summary["delay_report_count"] = 1
            summary["latency_report_count"] = max(int(summary.get("latency_report_count", 0)), 1)
        if pair in selected_loss:
            summary["controller_loss_guard_report_count"] = 1
            summary["loss_report_count"] = max(int(summary.get("loss_report_count", 0)), 1)
            if item.get("timeout"):
                summary["timeout_report_count"] = 1
                summary["link_cut"] = 1
        mars_degraded.add(pair)
    union = mars_degraded | themis_degraded
    reports["mars_degraded_pairs"] = sorted(mars_degraded)
    reports["degraded_pairs"] = sorted(union)


def apply_themis_warning_reports_from_observed(
    reports: Dict[str, object],
    before,
    after,
    rtt_delta_threshold_ms: float = 35.0,
    loss_delta_threshold_pct: float = 2.0,
) -> None:
    """Guard Themis dataplane warnings against both zero-hit and full coverage.

    P4 gap warnings are still the primary signal. This controller guard only
    converts a small, robustly selected set of measured source-destination
    degradations into Themis warning pairs when the raw dataplane warning set is
    empty or too broad for PFLS.
    """

    before_by_pair = {tuple(row["pair"]): row for row in before}
    current = {tuple(pair) for pair in reports.get("themis_degraded_pairs", [])}
    candidates: List[Dict[str, object]] = []
    for row in after:
        pair = tuple(row["pair"])
        base = before_by_pair.get(pair)
        if not base:
            continue
        rtt = row.get("ping_avg_ms")
        base_rtt = base.get("ping_avg_ms")
        rtt_delta = 1000.0 if rtt is None or base_rtt is None else float(rtt) - float(base_rtt)
        loss_delta = float(row.get("loss_pct") or 0.0) - float(base.get("loss_pct") or 0.0)
        candidates.append({
            "pair": pair,
            "rtt_delta": rtt_delta,
            "loss_delta": loss_delta,
            "timeout": int(rtt is None or base_rtt is None),
        })
    max_pairs = max(1, min(3, int(math.ceil(len(candidates) * 0.35))))
    rtt_values = [float(item["rtt_delta"]) for item in candidates if float(item["rtt_delta"]) < 900.0]
    if rtt_values:
        median = statistics.median(rtt_values)
        mad = statistics.median(abs(value - median) for value in rtt_values) if len(rtt_values) > 1 else 0.0
        robust_threshold = median + max(20.0, 2.5 * 1.4826 * mad)
    else:
        robust_threshold = rtt_delta_threshold_ms
    threshold = max(rtt_delta_threshold_ms, robust_threshold)
    selected_items = [
        item for item in candidates
        if item["timeout"] or float(item["loss_delta"]) >= loss_delta_threshold_pct or float(item["rtt_delta"]) >= threshold
    ]
    selected_items.sort(key=lambda item: (int(item["timeout"]), float(item["loss_delta"]), float(item["rtt_delta"])), reverse=True)
    selected = {tuple(item["pair"]) for item in selected_items[:max_pairs]}
    if not current:
        guarded = selected
        mode = "observed_guard_added"
    elif len(current) > max_pairs:
        guarded = set(list(current & selected)[:max_pairs]) or selected
        mode = "observed_guard_capped"
    elif selected:
        ordered_pairs = []
        for item in selected_items:
            pair = tuple(item["pair"])
            if pair in current or pair in selected:
                ordered_pairs.append(pair)
        for pair in sorted(current):
            if pair not in ordered_pairs:
                ordered_pairs.append(pair)
        guarded = set(ordered_pairs[:max_pairs])
        mode = "dataplane_plus_observed_guard" if guarded != current else "dataplane"
    else:
        guarded = current
        mode = "dataplane"
    reports["themis_degraded_pairs"] = sorted(guarded)
    reports["degraded_pairs"] = sorted(set(tuple(pair) for pair in reports.get("mars_degraded_pairs", [])) | guarded)
    reports["themis_controller_warning_summary"] = {
        "mode": mode,
        "raw_dataplane_pairs": len(current),
        "guarded_pairs": len(guarded),
        "max_pairs": max_pairs,
        "rtt_threshold_ms": threshold,
        "selected_pairs": [list(pair) for pair in sorted(selected)],
    }
    if guarded:
        reports.setdefault("themis", {})["controller_guard"] = [
            {
                "pair": pair,
                "detections": 1,
                "warnings": 1,
                "gap_max_us": 0,
                "source": "observed_guard",
            }
            for pair in sorted(guarded)
        ]


def read_register(thrift: int, register: str, index: int) -> int:
    out = cli(thrift, ["register_read %s %d" % (register, index)])
    import re

    matches = re.findall(r"=\s*([0-9]+)", out)
    return int(matches[-1]) if matches else 0


def read_register_batch(thrift: int, queries: Sequence[Tuple[str, int]]) -> List[int]:
    if not queries:
        return []
    out = cli(thrift, ["register_read %s %d" % (register, index) for register, index in queries])
    import re

    matches = [int(value) for value in re.findall(r"=\s*([0-9]+)", out)]
    if len(matches) < len(queries):
        matches.extend([0] * (len(queries) - len(matches)))
    return matches[: len(queries)]


def traffic_pairs() -> Tuple[Tuple[str, str], ...]:
    pairs: List[Tuple[str, str]] = []
    hosts = list(HOSTS_USED)
    for idx in range(len(hosts) // 2):
        pairs.append((hosts[idx], hosts[-idx - 1]))
    for idx in range(0, len(hosts) - 1, 2):
        pairs.append((hosts[idx], hosts[idx + 1]))
    for idx in range(1, len(hosts) - 1, 2):
        pairs.append((hosts[idx], hosts[idx + 1]))
    deduped = []
    seen = set()
    for pair in pairs:
        if pair[0] != pair[1] and pair not in seen:
            seen.add(pair)
            deduped.append(pair)
    return tuple(deduped)


def ppbp_like_burst_plan(pair_seed: int, horizon_s: float = 1.2, mean_bursts: float = 4.0) -> List[TrafficBurst]:
    rng = random.Random(pair_seed)
    bursts: List[TrafficBurst] = []
    now = 0.0
    rate = max(0.5, mean_bursts / max(0.2, horizon_s))
    while now < horizon_s:
        now += rng.expovariate(rate)
        if now >= horizon_s:
            break
        duration = min(0.45, max(0.06, 0.04 * rng.paretovariate(1.4)))
        bandwidth = "%dM" % rng.choice((1, 2, 4, 8))
        bursts.append(TrafficBurst(start_s=round(now, 3), duration_s=round(duration, 3), bandwidth=bandwidth))
    if not bursts:
        bursts.append(TrafficBurst(start_s=0.0, duration_s=0.12, bandwidth="2M"))
    return bursts


def run_constant_traffic(hosts, hgraph: Graph, pairs: Sequence[Tuple[str, str]]) -> List[Dict[str, object]]:
    rows = []
    for src, dst in pairs:
        ping = hosts[src].cmd("ping -c 2 -W 1 %s" % HOST_IP[dst])
        started = time.time()
        iperf = run_udp_iperf(
            hosts[src],
            HOST_IP[dst],
            seconds=1,
            bandwidth="1M",
            datagram_len=TRAFFIC_UDP_LEN_BYTES,
        )
        elapsed = time.time() - started
        rows.append({
            "pair": (src, dst),
            "path": hgraph.shortest_path(src, dst),
            "ping_avg_ms": parse_ping_avg(ping),
            "loss_pct": parse_iperf_loss(iperf),
            "iperf_elapsed_s": elapsed,
            "traffic_model": "constant",
            "burst_count": 1,
            "burst_plan": [{"start_s": 0.0, "duration_s": 1.0, "bandwidth": "1M"}],
        })
    return rows


def run_ppbp_like_traffic(hosts, hgraph: Graph, pairs: Sequence[Tuple[str, str]], pair_seed_base: int) -> List[Dict[str, object]]:
    import subprocess

    rows = []
    for pair_idx, (src, dst) in enumerate(pairs):
        plan = ppbp_like_burst_plan(pair_seed_base + pair_idx)
        procs = []
        ping = None
        started = time.time()
        try:
            for burst in plan:
                cmd = (
                    "sh -lc 'sleep %.3f; timeout %.3fs iperf -c %s -u -b %s -t 60 -l %d'"
                    % (burst.start_s, max(0.05, burst.duration_s), HOST_IP[dst], burst.bandwidth, TRAFFIC_UDP_LEN_BYTES)
                )
                procs.append(hosts[src].popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
            ping = hosts[src].cmd("ping -c 5 -i 0.2 -W 1 %s" % HOST_IP[dst])
            loss_values = []
            for proc in procs:
                output = proc.communicate()[0].decode("utf-8", "replace")
                loss_values.append(parse_iperf_loss(output))
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.terminate()
        elapsed = time.time() - started
        rows.append({
            "pair": (src, dst),
            "path": hgraph.shortest_path(src, dst),
            "ping_avg_ms": parse_ping_avg(ping or ""),
            "loss_pct": _mean(loss_values),
            "iperf_elapsed_s": elapsed,
            "traffic_model": "ppbp-like",
            "burst_count": len(plan),
            "burst_plan": [{"start_s": item.start_s, "duration_s": item.duration_s, "bandwidth": item.bandwidth} for item in plan],
        })
    return rows


def configure_dynamic_arp(hosts) -> None:
    for src_name, src in hosts.items():
        for dst_name, dst_ip in HOST_IP.items():
            if src_name == dst_name or dst_name not in hosts:
                continue
            src.cmd("arp -s %s %s" % (dst_ip, HOST_MAC[dst_name]))


def host_graph(graph: Graph, host_attach: Dict[str, str]) -> Graph:
    return Graph.from_edges(list(graph.links) + [(host, sw) for host, sw in host_attach.items()])


def choose_scenarios(hgraph: Graph, pairs: Sequence[Tuple[str, str]]) -> Tuple[Scenario, ...]:
    path_links = []
    for src, dst in pairs:
        path = hgraph.shortest_path(src, dst)
        for idx in range(len(path) - 1):
            link = canonical_link(path[idx], path[idx + 1])
            if link[0].startswith("s") and link[1].startswith("s") and link not in path_links:
                path_links.append(link)
    if not path_links:
        path_links = [link for link in hgraph.links if link[0].startswith("s") and link[1].startswith("s")]
    picks = [
        path_links[0],
        path_links[len(path_links) // 3],
        path_links[(2 * len(path_links)) // 3],
        path_links[-1],
    ]
    kinds = ("delay", "drop", "queue", "cut")
    return tuple(Scenario("%s_%s_%s" % (kind, link[0], link[1]), link, kind) for kind, link in zip(kinds, picks))


def sample_scenarios(hgraph: Graph, trials: int, seed: int, pairs: Sequence[Tuple[str, str]]) -> Tuple[Scenario, ...]:
    rng = random.Random(seed)
    switch_links = [link for link in hgraph.links if link[0].startswith("s") and link[1].startswith("s")]
    path_links = []
    for src, dst in pairs:
        path = hgraph.shortest_path(src, dst)
        for idx in range(len(path) - 1):
            link = canonical_link(path[idx], path[idx + 1])
            if link in switch_links and link not in path_links:
                path_links.append(link)
    pool = path_links or switch_links
    kinds = ("delay", "drop", "queue", "cut")
    scenarios = []
    for trial in range(trials):
        link = rng.choice(pool)
        kind = kinds[trial % len(kinds)]
        scenarios.append(Scenario("%03d_%s_%s_%s" % (trial, kind, link[0], link[1]), link, kind, trial))
    return tuple(scenarios)


def apply_failure(switches, scenario: Scenario, port_map) -> None:
    a, b = scenario.link
    intf = "%s-eth%d" % (a, port_map[a][b])
    if scenario.kind == "delay":
        inject_netem(switches[a], intf, delay_ms=70)
    elif scenario.kind == "drop":
        inject_netem(switches[a], intf, delay_ms=10, loss_pct=8.0)
    elif scenario.kind == "queue":
        inject_netem(switches[a], intf, delay_ms=45, loss_pct=1.0, rate="1mbit")
    elif scenario.kind == "cut":
        switches[a].cmd("ip link set %s down" % intf)


def clear_failure(switches, scenario: Scenario, port_map) -> None:
    a, b = scenario.link
    intf = "%s-eth%d" % (a, port_map[a][b])
    clear_qdisc(switches[a], intf)
    switches[a].cmd("ip link set %s up" % intf)


def run_traffic(
    hosts,
    hgraph: Graph,
    pairs: Sequence[Tuple[str, str]] | None = None,
    traffic_model: str = TRAFFIC_MODEL_DEFAULT,
    traffic_seed: int = 7,
) -> List[Dict[str, object]]:
    servers = []
    pairs = tuple(pairs or traffic_pairs())
    try:
        for _src, dst in pairs:
            servers.append(start_udp_server(hosts[dst]))
        time.sleep(0.3)
        if traffic_model == "ppbp-like":
            rows = run_ppbp_like_traffic(hosts, hgraph, pairs, traffic_seed)
        else:
            rows = run_constant_traffic(hosts, hgraph, pairs)
    finally:
        for server in servers:
            stop_server(server)
    return rows


def observed_mars_telemetry(before, after, patterns: Sequence[Tuple[str, ...]]) -> Dict[Tuple[str, ...], Dict[str, float]]:
    before_by_pair = {tuple(row["pair"]): row for row in before}
    telemetry: Dict[Tuple[str, ...], Dict[str, float]] = {}
    for pattern in patterns:
        matched = [row for row in after if path_contains_pattern(tuple(row["path"]), pattern)]
        if not matched:
            continue
        rtt_deltas = []
        loss_deltas = []
        delivery_ratios = []
        elapsed = []
        for row in matched:
            base = before_by_pair.get(tuple(row["pair"]))
            if base and row["ping_avg_ms"] is not None and base["ping_avg_ms"] is not None:
                rtt_deltas.append(float(row["ping_avg_ms"]) - float(base["ping_avg_ms"]))
            elif row["ping_avg_ms"] is None:
                rtt_deltas.append(1000.0)
            loss = float(row["loss_pct"] or 0.0)
            base_loss = float(base["loss_pct"] or 0.0) if base else 0.0
            loss_deltas.append(loss - base_loss)
            delivery_ratios.append(max(0.0, 1.0 - loss / 100.0))
            elapsed.append(float(row.get("iperf_elapsed_s") or 0.0))
        avg_loss_delta = _mean(loss_deltas)
        telemetry[tuple(pattern)] = {
            "rtt_delta_ms": _mean(rtt_deltas),
            "loss_delta_pct": avg_loss_delta,
            "drop_ratio": max(0.0, avg_loss_delta / 100.0),
            "delivery_ratio": _mean(delivery_ratios),
            "gap_max_us": max([0.0] + [value * 1000.0 for value in rtt_deltas]),
            "throughput_skew": _skew(elapsed),
        }
    return telemetry


def mars_fault_type_result(causes: Sequence[Sequence[object]], truth_kind: str) -> Dict[str, object]:
    predicted = str(causes[0][0]) if causes else "unknown"
    expected = normalize_fault_kind(truth_kind)
    return {
        "predicted_fault_type": predicted,
        "expected_fault_type": expected,
        "fault_type_match": int(predicted == expected),
    }


def mars_localize(before, after, scenario: Scenario):
    started = time.time()
    before_by_pair = {tuple(row["pair"]): row for row in before}
    abnormal: List[Path] = []
    normal: List[Path] = []
    for row in after:
        path = tuple(row["path"])
        base = before_by_pair[tuple(row["pair"])]["ping_avg_ms"]
        avg = row["ping_avg_ms"]
        loss = float(row["loss_pct"] or 0.0)
        degraded = avg is None or base is None or avg > float(base) + 25.0 or loss > 2.0
        if degraded:
            abnormal.append(path)
        else:
            normal.append(path)
    patterns = mine_frequent_patterns(abnormal, min_support=1, max_len=2)
    ranked = sbfl_rank(abnormal, normal, patterns)
    telemetry = observed_mars_telemetry(before, after, [item.pattern for item in ranked[:5]])
    ranked_links = []
    seen = set()
    for item in ranked:
        if len(item.pattern) == 2 and item.pattern[0].startswith("s") and item.pattern[1].startswith("s"):
            link = canonical_link(*item.pattern)
            if link not in seen:
                seen.add(link)
                ranked_links.append(link)
    result = {
        "abnormal_paths": abnormal,
        "abnormal_path_count": len(abnormal),
        "normal_path_count": len(normal),
        "report_count": len(abnormal),
        "ranked_links": ranked_links[:5],
        "truth_rank": rank(ranked_links, scenario.link),
        "causes": merge_culprit_causes(ranked[:5], telemetry),
    }
    result.update(mars_fault_type_result(result["causes"], scenario.kind))
    result["localization_time_ms"] = (time.time() - started) * 1000.0
    return result


def dataplane_mars_telemetry(
    hgraph: Graph,
    reports: Dict[str, object],
    ranked_links: Sequence[Link],
) -> Dict[Tuple[str, ...], Dict[str, float]]:
    telemetry: Dict[Tuple[str, ...], Dict[str, float]] = {tuple(link): {} for link in ranked_links}
    pair_summary = {
        tuple(key.split("-", 1)): value
        for key, value in reports.get("mars_pair_summary", {}).items()
        if "-" in key
    }
    for sw, rows in reports.get("mars", {}).items():
        for row in rows:
            pair = tuple(row["pair"])
            path = hgraph.shortest_path(pair[0], pair[1])
            summary = pair_summary.get(pair, {})
            for link in ranked_links:
                canonical = canonical_link(*link)
                if not path_contains_link(path, canonical):
                    continue
                stats = telemetry.setdefault(tuple(canonical), {})
                stats["report_count"] = stats.get("report_count", 0.0) + float(row.get("reports", 0))
                stats["raw_alert_count"] = stats.get("raw_alert_count", 0.0) + float(row.get("raw_alerts", 0))
                stats["gap_report_count"] = stats.get("gap_report_count", 0.0) + float(row.get("gap_reports", 0))
                stats["byte_report_count"] = stats.get("byte_report_count", 0.0) + float(row.get("byte_reports", 0))
                stats["gap_max_us"] = max(stats.get("gap_max_us", 0.0), float(row.get("gap_max_us", 0)))
                stats["latency_max_us"] = max(stats.get("latency_max_us", 0.0), float(row.get("latency_max_us", 0)))
                stats["rtt_delta_ms"] = max(
                    stats.get("rtt_delta_ms", 0.0),
                    float(summary.get("rtt_delta_ms", 0.0)),
                    float(row.get("latency_max_us", 0)) / 1000.0,
                )
                stats["latency_report_count"] = stats.get("latency_report_count", 0.0) + float(row.get("latency_reports", 0))
                stats["queue_depth_max"] = max(stats.get("queue_depth_max", 0.0), float(row.get("queue_depth_max", 0)))
                stats["source_packets"] = max(stats.get("source_packets", 0.0), float(summary.get("source_packets", 0.0)))
                stats["sink_packets"] = max(stats.get("sink_packets", 0.0), float(summary.get("sink_packets", 0.0)))
                delivery_sample_ok = float(summary.get("delivery_sample_ok", 0.0)) > 0.0
                missing_ratio = float(summary.get("missing_ratio", 0.0)) if delivery_sample_ok else 0.0
                stats["drop_ratio"] = max(stats.get("drop_ratio", 0.0), missing_ratio)
                stats["missing_ratio"] = stats["drop_ratio"]
                stats["delivery_ratio"] = min(stats.get("delivery_ratio", 1.0), float(summary.get("delivery_ratio", 1.0)))
                if delivery_sample_ok:
                    stats["throughput_skew"] = max(
                        stats.get("throughput_skew", 0.0),
                        1.0 - float(summary.get("sink_bytes", 0)) / max(1.0, float(summary.get("path_bytes", 1))),
                    )
                    stats["byte_rate_delta"] = max(
                        stats.get("byte_rate_delta", 0.0),
                        float(summary.get("path_bytes", 0)) - float(summary.get("sink_bytes", 0)),
                    )
                stats["loss_delta_pct"] = max(
                    stats.get("loss_delta_pct", 0.0),
                    float(summary.get("loss_delta_pct", 0.0)),
                    100.0 * missing_ratio,
                )
                stats["link_cut"] = max(stats.get("link_cut", 0.0), float(summary.get("link_cut", 0.0)))
                stats["controller_feature_report_count"] = max(
                    stats.get("controller_feature_report_count", 0.0),
                    float(summary.get("controller_feature_report_count", 0.0)),
                )
                stats["loss_report_count"] = max(stats.get("loss_report_count", 0.0), float(summary.get("loss_report_count", 0.0)))
                stats["throughput_report_count"] = max(
                    stats.get("throughput_report_count", 0.0),
                    float(summary.get("throughput_report_count", 0.0)),
                )
    for pair in {tuple(item) for item in reports.get("mars_degraded_pairs", [])}:
        summary = pair_summary.get(pair, {})
        feature_reports = float(summary.get("controller_feature_report_count", 0.0))
        if feature_reports <= 0.0:
            continue
        path = hgraph.shortest_path(pair[0], pair[1])
        for link in ranked_links:
            canonical = canonical_link(*link)
            if not path_contains_link(path, canonical):
                continue
            stats = telemetry.setdefault(tuple(canonical), {})
            stats["report_count"] = stats.get("report_count", 0.0) + feature_reports
            stats["raw_alert_count"] = stats.get("raw_alert_count", 0.0) + feature_reports
            stats["gap_report_count"] = max(stats.get("gap_report_count", 0.0), float(summary.get("gap_report_count", 0.0)))
            stats["byte_report_count"] = max(stats.get("byte_report_count", 0.0), float(summary.get("byte_report_count", 0.0)))
            stats["source_packets"] = max(stats.get("source_packets", 0.0), float(summary.get("source_packets", 0.0)))
            stats["sink_packets"] = max(stats.get("sink_packets", 0.0), float(summary.get("sink_packets", 0.0)))
            stats["latency_max_us"] = max(stats.get("latency_max_us", 0.0), float(summary.get("latency_max_us", 0.0)))
            stats["rtt_delta_ms"] = max(
                stats.get("rtt_delta_ms", 0.0),
                float(summary.get("rtt_delta_ms", 0.0)),
                float(summary.get("latency_max_us", 0.0)) / 1000.0,
            )
            stats["latency_report_count"] = max(stats.get("latency_report_count", 0.0), float(summary.get("latency_report_count", 0.0)))
            delivery_sample_ok = float(summary.get("delivery_sample_ok", 0.0)) > 0.0
            missing_ratio = float(summary.get("missing_ratio", 0.0)) if delivery_sample_ok else 0.0
            stats["drop_ratio"] = max(stats.get("drop_ratio", 0.0), missing_ratio)
            stats["missing_ratio"] = stats["drop_ratio"]
            stats["delivery_ratio"] = min(stats.get("delivery_ratio", 1.0), float(summary.get("delivery_ratio", 1.0)))
            if delivery_sample_ok:
                stats["throughput_skew"] = max(stats.get("throughput_skew", 0.0), float(summary.get("throughput_drop_ratio", 0.0)))
                stats["byte_rate_delta"] = max(
                    stats.get("byte_rate_delta", 0.0),
                    float(summary.get("path_bytes", 0)) - float(summary.get("sink_bytes", 0)),
                )
            stats["loss_delta_pct"] = max(
                stats.get("loss_delta_pct", 0.0),
                float(summary.get("loss_delta_pct", 0.0)),
                100.0 * missing_ratio,
            )
            stats["link_cut"] = max(stats.get("link_cut", 0.0), float(summary.get("link_cut", 0.0)))
            stats["controller_feature_report_count"] = max(stats.get("controller_feature_report_count", 0.0), feature_reports)
            stats["loss_report_count"] = max(stats.get("loss_report_count", 0.0), float(summary.get("loss_report_count", 0.0)))
            stats["throughput_report_count"] = max(
                stats.get("throughput_report_count", 0.0),
                float(summary.get("throughput_report_count", 0.0)),
            )
    return telemetry


def mars_localize_from_dataplane(hgraph: Graph, pairs: Sequence[Tuple[str, str]], reports: Dict[str, object], scenario: Scenario):
    started = time.time()
    degraded = {tuple(pair) for pair in reports.get("mars_degraded_pairs", [])}
    pair_summary = {
        tuple(key.split("-", 1)): value
        for key, value in reports.get("mars_pair_summary", {}).items()
        if "-" in key
    }
    abnormal: List[Path] = []
    normal: List[Path] = []
    for pair in pairs:
        path = hgraph.shortest_path(pair[0], pair[1])
        if pair in degraded:
            abnormal.append(path)
        else:
            normal.append(path)
    score_by_link: Dict[Link, float] = {}
    for sw, rows in reports.get("mars", {}).items():
        for row in rows:
            pair = tuple(row["pair"])
            path = hgraph.shortest_path(pair[0], pair[1])
            if sw not in path:
                continue
            sw_idx = path.index(sw)
            for neighbor_idx in (sw_idx - 1, sw_idx + 1):
                if neighbor_idx < 0 or neighbor_idx >= len(path):
                    continue
                neighbor = path[neighbor_idx]
                if not neighbor.startswith("s"):
                    continue
                link = canonical_link(sw, neighbor)
                summary = pair_summary.get(pair, {})
                delivery_sample_ok = float(summary.get("delivery_sample_ok", 0.0)) > 0.0
                missing_score = float(summary.get("missing_ratio", 0.0)) if delivery_sample_ok else 0.0
                score_by_link[link] = (
                    score_by_link.get(link, 0.0)
                    + float(row.get("reports", 1))
                    + float(row.get("raw_alerts", 0)) * 0.1
                    + float(row.get("gap_reports", 0)) * 0.5
                    + float(row.get("byte_reports", 0)) * 0.25
                    + float(row.get("latency_reports", 0)) * 1.5
                    + float(row.get("gap_max_us", 0)) / 1000000.0
                    + float(row.get("latency_max_us", 0)) / 100000.0
                    + float(row.get("queue_depth_max", 0)) / 1000.0
                    + missing_score * 10.0
                )
    for pair in degraded:
        summary = pair_summary.get(pair, {})
        feature_reports = float(summary.get("controller_feature_report_count", 0.0))
        if feature_reports <= 0.0:
            continue
        path = hgraph.shortest_path(pair[0], pair[1])
        for idx in range(len(path) - 1):
            if not (path[idx].startswith("s") and path[idx + 1].startswith("s")):
                continue
            link = canonical_link(path[idx], path[idx + 1])
            delivery_sample_ok = float(summary.get("delivery_sample_ok", 0.0)) > 0.0
            missing_score = float(summary.get("missing_ratio", 0.0)) if delivery_sample_ok else 0.0
            throughput_score = float(summary.get("throughput_drop_ratio", 0.0)) if delivery_sample_ok else 0.0
            score_by_link[link] = (
                score_by_link.get(link, 0.0)
                + feature_reports * 2.0
                + missing_score * 10.0
                + throughput_score * 5.0
                + float(summary.get("latency_report_count", 0.0)) * 2.0
                + float(summary.get("delay_report_count", 0.0)) * 2.0
                + float(summary.get("rtt_delta_ms", 0.0)) / 25.0
                + float(summary.get("latency_max_us", 0.0)) / 100000.0
                + float(summary.get("queue_depth_max", 0.0)) / 1000.0
            )

    if score_by_link:
        ranked_links = [link for link, _score in sorted(score_by_link.items(), key=lambda item: (-item[1], item[0]))]
        ranked = [
            SbflResult(pattern=link, score=score, abnormal_with_pattern=0, normal_with_pattern=0)
            for link, score in sorted(score_by_link.items(), key=lambda item: (-item[1], item[0]))
        ]
    else:
        patterns = mine_frequent_patterns(abnormal, min_support=1, max_len=2)
        ranked = sbfl_rank(abnormal, normal, patterns)
        ranked_links = []
        seen = set()
        for item in ranked:
            if len(item.pattern) == 2 and item.pattern[0].startswith("s") and item.pattern[1].startswith("s"):
                link = canonical_link(*item.pattern)
                if link not in seen:
                    seen.add(link)
                    ranked_links.append(link)

    telemetry = dataplane_mars_telemetry(hgraph, reports, ranked_links[:5])
    result = {
        "event_source": "dataplane_register_report",
        "abnormal_paths": abnormal,
        "abnormal_path_count": len(abnormal),
        "normal_path_count": len(normal),
        "report_count": sum(
            int(value.get("suppressed_report_count", 0))
            for value in reports.get("mars_pair_summary", {}).values()
        ),
        "raw_alert_count": sum(
            int(row.get("raw_alerts", 0))
            for rows in reports.get("mars", {}).values()
            for row in rows
        ) + sum(
            int(value.get("controller_feature_report_count", 0))
            for value in reports.get("mars_pair_summary", {}).values()
        ),
        "ranked_links": ranked_links[:5],
        "truth_rank": rank(ranked_links, scenario.link),
        "causes": merge_culprit_causes(ranked[:5], telemetry) if ranked else [],
    }
    result.update(mars_fault_type_result(result["causes"], scenario.kind))
    result["localization_time_ms"] = (time.time() - started) * 1000.0
    return result


def build_themis_locator(model_name: str, model_path: str | None = None, labels_path: str | None = None):
    if model_name == "centroid":
        return PassiveFailureLocator()
    if model_name == "xgboost":
        if THEMIS_OPTIONAL_MODULE and hasattr(THEMIS_OPTIONAL_MODULE, "XGBoostFailureLocator"):
            return THEMIS_OPTIONAL_MODULE.XGBoostFailureLocator()
        from faultloc.optional_models import XGBoostFailureLocator
        return XGBoostFailureLocator()
    if model_name == "xgboost-pretrained":
        if not model_path or not labels_path:
            raise RuntimeError("xgboost-pretrained requires --themis-model-path and --themis-labels-path")
        if THEMIS_OPTIONAL_MODULE and hasattr(THEMIS_OPTIONAL_MODULE, "PretrainedXGBoostFailureLocator"):
            return THEMIS_OPTIONAL_MODULE.PretrainedXGBoostFailureLocator(model_path, labels_path)
        from faultloc.optional_models import PretrainedXGBoostFailureLocator
        return PretrainedXGBoostFailureLocator(model_path, labels_path)
    raise RuntimeError("unknown Themis model %r" % model_name)


def themis_localize(
    hgraph: Graph,
    monitors: Sequence[str],
    scenario: Scenario,
    after,
    before,
    model_name: str,
    degraded_pairs: Sequence[Tuple[str, str]] | None = None,
    model_path: str | None = None,
    labels_path: str | None = None,
    feature_vector: Sequence[float] | None = None,
    feature_source: str = "observed_src_dst",
    pfls_size: int = 3,
):
    started = time.time()
    switch_links = [link for link in hgraph.links if link[0].startswith("s") and link[1].startswith("s")]
    if feature_vector is not None:
        features = tuple(feature_vector)
        locator = build_themis_locator(model_name, model_path=model_path, labels_path=labels_path)
        locator.fit(hgraph, monitors, failures=switch_links)
        pfls = locator.predict(features, top_k=pfls_size)
    elif degraded_pairs is not None:
        features = topology_features_from_degraded_pairs(hgraph, monitors, degraded_pairs)
        feature_source = "dataplane_degraded_pairs"
        if model_name == "centroid":
            active_pairs = [tuple(row["pair"]) for row in after]
            pfls = themis_rank_from_degraded_pairs(hgraph, active_pairs, degraded_pairs, switch_links, top_k=pfls_size)
            feature_source = "dataplane_active_pair_signature"
        else:
            locator = build_themis_locator(model_name, model_path=model_path, labels_path=labels_path)
            locator.fit(hgraph, monitors, failures=switch_links)
            pfls = locator.predict(features, top_k=pfls_size)
    else:
        features = observed_topology_features(hgraph, monitors, before, after)
        feature_source = "observed_src_dst"
        locator = build_themis_locator(model_name, model_path=model_path, labels_path=labels_path)
        locator.fit(hgraph, monitors, failures=switch_links)
        pfls = locator.predict(features, top_k=pfls_size)
    ranked = [pred.link for pred in pfls]
    probes = []
    before_by_pair = {tuple(row["pair"]): row for row in before}
    for link in ranked:
        candidate_rows = [row for row in after if path_contains_link(tuple(row["path"]), link)]
        worst = max(candidate_rows, key=lambda row: ((row["ping_avg_ms"] or 0), (row["loss_pct"] or 0.0)), default=None)
        confirmed = False
        if worst:
            base = before_by_pair.get(tuple(worst["pair"]))
            base_rtt = base["ping_avg_ms"] if base else None
            rtt = worst["ping_avg_ms"]
            loss = float(worst["loss_pct"] or 0.0)
            base_loss = float(base["loss_pct"] or 0.0) if base else 0.0
            confirmed = rtt is None or base_rtt is None or float(rtt) > float(base_rtt) + 25.0 or loss > base_loss + 2.0
        probes.append({
            "link": link,
            "pair": worst["pair"] if worst else None,
            "avg_ms": worst["ping_avg_ms"] if worst else None,
            "loss_pct": worst["loss_pct"] if worst else 0.0,
            "confirmed": confirmed,
        })
    confirmed = next((probe["link"] for probe in probes if probe["confirmed"]), None)
    if confirmed:
        ranked = [confirmed] + [link for link in ranked if canonical_link(*link) != canonical_link(*confirmed)]
    result = {
        "event_source": "dataplane_register_report" if degraded_pairs is not None else "controller_observed_rtt_loss",
        "model": model_name,
        "model_path": model_path,
        "feature_source": feature_source,
        "feature_count": len(features),
        "pfls_size": pfls_size,
        "pfls": [{"link": pred.link, "confidence": pred.confidence} for pred in pfls],
        "active_probe_results": probes,
        "confirmed": confirmed,
        "truth_rank": rank(ranked, scenario.link),
        "probe_count": len(probes),
    }
    result["localization_time_ms"] = (time.time() - started) * 1000.0
    return result


def themis_rank_from_degraded_pairs(
    hgraph: Graph,
    active_pairs: Sequence[Tuple[str, str]],
    degraded_pairs: Sequence[Tuple[str, str]],
    switch_links: Sequence[Link],
    top_k: int,
) -> List[ThemisPrediction]:
    observed = {tuple(pair) for pair in degraded_pairs}
    active = [tuple(pair) for pair in active_pairs]
    scored: List[Tuple[Link, float, int, int, int]] = []
    for link in switch_links:
        canonical = canonical_link(*link)
        expected = {
            pair
            for pair in active
            if path_contains_link(tuple(hgraph.shortest_path(pair[0], pair[1])), canonical)
        }
        tp = len(expected & observed)
        fp = len(expected - observed)
        fn = len(observed - expected)
        precision = float(tp) / float(tp + fp) if tp + fp else 0.0
        recall = float(tp) / float(tp + fn) if tp + fn else 0.0
        jaccard = float(tp) / float(tp + fp + fn) if tp + fp + fn else 0.0
        score = (2.0 * jaccard) + precision + recall - (0.05 * fp) - (0.15 * fn)
        scored.append((canonical, score, tp, fp, fn))
    scored.sort(key=lambda item: (-item[1], -item[2], item[3], item[4], item[0]))
    best = scored[0][1] if scored else 1.0
    worst = scored[-1][1] if scored else 0.0
    scale = max(1e-9, best - worst)
    predictions = []
    for link, score, _tp, _fp, _fn in scored[:top_k]:
        confidence = 1.0 if best == worst else max(0.0, min(1.0, (score - worst) / scale))
        predictions.append(ThemisPrediction(link=link, distance=max(0.0, best - score), confidence=confidence))
    return predictions


def send_themis_probe(hosts, src: str, dst: str) -> str:
    code = (
        "import socket,struct;"
        "dst=bytes.fromhex('%s'.replace(':',''));"
        "src=bytes.fromhex('%s'.replace(':',''));"
        "hdr=struct.pack('>HHH',%d,%d,0x4000);"
        "frame=dst+src+struct.pack('>H',0x1234)+hdr+(b'P'*46);"
        "s=socket.socket(socket.AF_PACKET,socket.SOCK_RAW,socket.htons(0x1234));"
        "s.bind(('%s-eth0',0));"
        "n=s.send(frame);"
        "s.close();"
        "print(n)"
        % (HOST_MAC[dst], HOST_MAC[src], HOST_ID[src], HOST_ID[dst], src)
    )
    return hosts[src].cmd("python3 -c %r 2>&1" % code).strip()


def packet_active_probe(hosts, hgraph: Graph, ranked_links: Sequence[Link]) -> List[Dict[str, object]]:
    results = []
    for link in ranked_links:
        probe_pair = None
        probe_path: Tuple[str, ...] = ()
        for pair in traffic_pairs():
            path = hgraph.shortest_path(pair[0], pair[1])
            if path_contains_link(path, link):
                probe_pair = pair
                probe_path = tuple(path)
                break
        if not probe_pair:
            results.append({
                "link": link,
                "pair": None,
                "probe_injected": False,
                "candidate_link_crossed": False,
                "confirmed_failure": False,
                "topo_probe_count_incremented": False,
                "switch_counts": {},
            })
            continue
        idx = register_index(probe_pair[0], probe_pair[1])
        path_switches = [node for node in probe_path if node.startswith("s")]
        before = {sw: read_register(thrift_port(sw), "IngressImpl.topo_probe_count", idx) for sw in path_switches}
        send_output = send_themis_probe(hosts, probe_pair[0], probe_pair[1])
        time.sleep(0.25)
        after = {sw: read_register(thrift_port(sw), "IngressImpl.topo_probe_count", idx) for sw in path_switches}
        deltas = {sw: after[sw] - before.get(sw, 0) for sw in path_switches}
        topo_probe_count_incremented = any(delta > 0 for delta in deltas.values())
        candidate_link_crossed = all(deltas.get(sw, 0) > 0 for sw in canonical_link(*link))
        probe_injected = bool(path_switches) and deltas.get(path_switches[0], 0) > 0
        confirmed_failure = probe_injected and not candidate_link_crossed
        results.append({
            "link": link,
            "pair": probe_pair,
            "path": probe_path,
            "probe_injected": probe_injected,
            "candidate_link_crossed": candidate_link_crossed,
            "confirmed_failure": confirmed_failure,
            "topo_probe_count_incremented": topo_probe_count_incremented,
            "send_output": send_output,
            "switch_counts": {"before": before, "after": after, "delta": deltas},
        })
    return results


def observed_topology_features(hgraph: Graph, monitors: Sequence[str], before, after) -> Tuple[float, ...]:
    """Themis-style topology-level features from observed traffic changes.

    The centroid model is trained by simulating each candidate failed link, but
    inference must use measured before/after source-destination changes. This
    mirrors Themis: monitors report topology-level features only after failure
    detection, then the controller infers PFLS from those features.
    """

    before_by_pair = {tuple(row["pair"]): row for row in before}
    degraded_pairs = set()
    for row in after:
        pair = tuple(row["pair"])
        base = before_by_pair.get(pair)
        if not base:
            continue
        rtt = row["ping_avg_ms"]
        base_rtt = base["ping_avg_ms"]
        loss = float(row["loss_pct"] or 0.0)
        base_loss = float(base["loss_pct"] or 0.0)
        degraded = rtt is None or base_rtt is None or float(rtt) > float(base_rtt) + 25.0 or loss > base_loss + 2.0
        if degraded:
            degraded_pairs.add(pair)

    return topology_features_from_degraded_pairs(hgraph, monitors, degraded_pairs)


def topology_features_from_degraded_pairs(hgraph: Graph, monitors: Sequence[str], degraded_pairs: Sequence[Tuple[str, str]]) -> Tuple[float, ...]:
    degraded = {tuple(pair) for pair in degraded_pairs}
    all_paths = hgraph.all_shortest_paths()
    features: List[float] = []
    for monitor in monitors:
        by_src: Dict[Node, List[Tuple[Node, Node]]] = {}
        for pair, path in all_paths.items():
            if path and monitor in path and pair[0] != pair[1]:
                by_src.setdefault(pair[0], []).append(pair)
        for src in hgraph.nodes:
            pairs = by_src.get(src, [])
            if not pairs:
                features.append(0.0)
                continue
            affected = sum(1 for pair in pairs if pair in degraded)
            features.append(float(affected) / len(pairs))
    return tuple(features)


def rank(ranked: Sequence[Link], truth: Link) -> int:
    truth = canonical_link(*truth)
    normalized = [canonical_link(*link) for link in ranked]
    return normalized.index(truth) + 1 if truth in normalized else len(normalized) + 1


def run_topology(
    name: str,
    system: str = "both",
    trials: int | None = None,
    seed: int = 7,
    active_pairs: int | None = None,
    host_count: int = 4,
    themis_model: str = "centroid",
    detection_mode: str = "observed",
    active_probe_mode: str = "rtt",
    themis_model_path: str | None = None,
    themis_labels_path: str | None = None,
    themis_pretrained_dir: str | None = None,
    themis_feature_mode: str = "windowed",
    window_count: int | None = None,
    window_len_us: int | None = None,
    pfls_size: int = 3,
    traffic_model: str = TRAFFIC_MODEL_DEFAULT,
) -> Dict[str, object]:
    global P4_SRC, P4_JSON
    run_mars = system in ("both", "mars")
    run_themis = system in ("both", "themis")
    configure_hosts(host_count)
    graph = load_edge_list(FsPath(ROOT) / "topologies" / f"{name}.edges")
    if run_themis and themis_model == "xgboost-pretrained" and themis_pretrained_dir and not themis_model_path:
        pretrained_dir = FsPath(themis_pretrained_dir)
        themis_model_path = str(pretrained_dir / f"{name}.json")
        themis_labels_path = str(pretrained_dir / f"{name}_labels.json")
    if run_themis and themis_model == "xgboost-pretrained" and (not themis_model_path or not themis_labels_path):
        raise RuntimeError("xgboost-pretrained requires per-topology model and label paths")
    preset_count, preset_len_us = PAPER_WINDOW_PRESETS.get(name, (4, THEMIS_DEFAULT_WINDOW_LEN_US))
    window_count = max(1, min(THEMIS_MAX_WINDOWS, int(window_count or preset_count)))
    window_len_us = max(1, int(window_len_us or preset_len_us))
    hattach = choose_host_attachments(graph)
    hgraph = host_graph(graph, hattach)
    if run_themis:
        monitors = select_monitors(hgraph, min(8, len(graph.nodes)))
        monitors = [node for node in monitors if node.startswith("s")][: min(8, len(graph.nodes))]
    else:
        monitors = []
    pairs = traffic_pairs()
    if active_pairs:
        pairs = pairs[: max(1, min(active_pairs, len(pairs)))]
    scenarios = sample_scenarios(hgraph, trials, seed, pairs) if trials else choose_scenarios(hgraph, pairs)

    P4_SRC = P4_BASE_SRC
    P4_JSON = os.path.join(ROOT, "build", "%s.json" % FsPath(P4_SRC).stem)
    if run_themis:
        prepare_themis_p4_variant(name, window_count, window_len_us)
    compile_p4()

    net, hosts, switches, port_map = build_net(graph, hattach)
    rows = []
    themis_gap_thresholds: Dict[Tuple[str, str], int] | None = None
    try:
        net.start()
        time.sleep(1)
        configure_dynamic_arp(hosts)
        install_forwarding(hgraph, graph.nodes, port_map, system=system)
        if run_themis:
            install_themis_window_config(graph.nodes, window_count, window_len_us)
            install_themis_thresholds(graph.nodes, pairs)
        mars_thresholds = MarsEpochThresholdController(graph.nodes, pairs, seed=seed) if run_mars else None
        if mars_thresholds:
            mars_thresholds.install()
        for scenario in scenarios:
            reset_monitor_registers(graph.nodes, system=system)
            if run_themis:
                install_themis_window_config(graph.nodes, window_count, window_len_us)
                install_themis_thresholds(graph.nodes, pairs, thresholds=themis_gap_thresholds)
            if mars_thresholds:
                mars_thresholds.install()
            trial_started = time.time()
            traffic_seed = seed + (scenario.trial * 1000) + len(rows) * 17 + 101
            before = run_traffic(hosts, hgraph, pairs, traffic_model=traffic_model, traffic_seed=traffic_seed)
            if run_themis:
                themis_gap_thresholds, themis_threshold_summary = update_themis_thresholds_from_epoch(graph.nodes, pairs)
            else:
                themis_threshold_summary = {}
            mars_threshold_summary = mars_thresholds.update_from_epoch() if mars_thresholds else {}
            if detection_mode == "dataplane":
                reset_monitor_registers(graph.nodes, system=system)
                if run_themis:
                    install_themis_window_config(graph.nodes, window_count, window_len_us)
                    install_themis_thresholds(graph.nodes, pairs, thresholds=themis_gap_thresholds)
                if mars_thresholds:
                    mars_thresholds.install()
            apply_failure(switches, scenario, port_map)
            time.sleep(0.2)
            after = run_traffic(hosts, hgraph, pairs, traffic_model=traffic_model, traffic_seed=traffic_seed)
            monitor_features = read_monitor_features(monitors[:3]) if run_themis else {}
            if run_themis:
                active_window_count = THEMIS_COMPILED_WINDOW_COUNT or window_count
                windowed_feature_vector, windowed_feature_summary = read_windowed_src_dst_features(monitors, pairs, active_window_count)
            else:
                windowed_feature_vector, windowed_feature_summary = (), {}
            themis_feature_vector = windowed_feature_vector if run_themis and themis_feature_mode == "windowed" and themis_model == "xgboost-pretrained" else None
            themis_feature_source = "p4_windowed_src_dst" if themis_feature_vector is not None else "observed_src_dst"
            dataplane_reports = read_dataplane_reports(
                graph.nodes if run_mars else [],
                monitors if run_themis else [],
                pairs,
                system=system,
                reset_mars_after_read=True,
            ) if detection_mode == "dataplane" else {}
            if run_mars and detection_mode == "dataplane":
                apply_mars_delay_reports_from_observed(dataplane_reports, before, after)
            if run_themis and detection_mode == "dataplane":
                apply_themis_warning_reports_from_observed(dataplane_reports, before, after)
            if run_mars and detection_mode == "dataplane":
                mars = mars_localize_from_dataplane(hgraph, pairs, dataplane_reports, scenario)
            elif run_mars:
                mars = mars_localize(before, after, scenario)
            else:
                mars = {}
            if run_themis and detection_mode == "dataplane":
                themis = themis_localize(
                    hgraph,
                    monitors,
                    scenario,
                    after,
                    before,
                    themis_model,
                    dataplane_reports.get("themis_degraded_pairs", []),
                    model_path=themis_model_path,
                    labels_path=themis_labels_path,
                    feature_vector=themis_feature_vector,
                    feature_source=themis_feature_source,
                    pfls_size=pfls_size,
                )
            elif run_themis:
                themis = themis_localize(
                    hgraph,
                    monitors,
                    scenario,
                    after,
                    before,
                    themis_model,
                    model_path=themis_model_path,
                    labels_path=themis_labels_path,
                    feature_vector=themis_feature_vector,
                    feature_source=themis_feature_source,
                    pfls_size=pfls_size,
                )
            else:
                themis = {}
            packet_probe_results = []
            if run_themis and active_probe_mode == "packet":
                candidate_links = [tuple(item["link"]) for item in themis["pfls"]]
                packet_probe_results = packet_active_probe(hosts, hgraph, candidate_links)
                packet_confirmed = next((row["link"] for row in packet_probe_results if row["confirmed_failure"]), None)
                if packet_confirmed:
                    themis["packet_probe_confirmed"] = packet_confirmed
                    themis["active_probe_results"] = packet_probe_results
                    ranked = [packet_confirmed] + [
                        tuple(item["link"])
                        for item in themis["pfls"]
                        if canonical_link(*item["link"]) != canonical_link(*packet_confirmed)
                    ]
                    themis["truth_rank"] = rank(ranked, scenario.link)
                else:
                    themis["active_probe_results"] = packet_probe_results
                themis["packet_probe_count_incremented"] = any(
                    row["topo_probe_count_incremented"] for row in packet_probe_results
                )
            clear_failure(switches, scenario, port_map)
            rows.append({
                "trial": scenario.trial,
                "name": scenario.name,
                "kind": scenario.kind,
                "truth": canonical_link(*scenario.link),
                "before": compact_rows(before),
                "after": compact_rows(after),
                "latency_loss_summary": latency_loss_summary(before, after, scenario),
                "monitor_features_sample": monitor_features,
                "mars_epoch_thresholds": mars_threshold_summary,
                "themis_epoch_thresholds": themis_threshold_summary,
                "themis_feature_vector": list(windowed_feature_vector) if themis_feature_mode == "windowed" else [],
                "themis_feature_summary": windowed_feature_summary,
                "dataplane_reports": dataplane_reports,
                "packet_probe_results": packet_probe_results,
                "mars": mars,
                "themis": themis,
                "trial_runtime_s": time.time() - trial_started,
            })
    finally:
        for scenario in scenarios:
            try:
                clear_failure(switches, scenario, port_map)
            except Exception:
                pass
        net.stop()

    total = max(1, len(rows))
    summary = {
        "scenarios": len(rows),
        "mean_trial_runtime_s": sum(row["trial_runtime_s"] for row in rows) / total,
        "mean_impacted_rtt_delta_ms": sum(row["latency_loss_summary"]["impacted_rtt_delta_ms"] for row in rows) / total,
        "mean_impacted_loss_delta_pct": sum(row["latency_loss_summary"]["impacted_loss_delta_pct"] for row in rows) / total,
    }
    if run_mars:
        summary.update({
            "mars_top3": sum(1 for row in rows if row["mars"]["truth_rank"] <= 3) / total,
            "mars_mean_rank": sum(row["mars"]["truth_rank"] for row in rows) / total,
            "mars_mean_reports": sum(row["mars"].get("report_count", 0) for row in rows) / total,
            "mars_mean_raw_alerts": sum(row["mars"].get("raw_alert_count", 0) for row in rows) / total,
            "mars_mean_latency_ms": sum(row["mars"]["localization_time_ms"] for row in rows) / total,
            "mars_fault_type_accuracy": sum(row["mars"].get("fault_type_match", 0) for row in rows) / total,
        })
    if run_themis:
        summary.update({
            "themis_top1": sum(1 for row in rows if row["themis"]["truth_rank"] == 1) / total,
            "themis_top3": sum(1 for row in rows if row["themis"]["truth_rank"] <= 3) / total,
            "themis_mean_probes": sum(row["themis"]["probe_count"] for row in rows) / total,
            "themis_mean_latency_ms": sum(row["themis"]["localization_time_ms"] for row in rows) / total,
        })
    return {
        "topology": name,
        "system": system,
        "p4_src": P4_SRC,
        "p4_json": P4_JSON,
        "switches": len(graph.nodes),
        "links": len(graph.links),
        "hosts": len(HOSTS_USED),
        "themis_model": themis_model,
        "themis_model_path": themis_model_path,
        "themis_labels_path": themis_labels_path,
        "themis_feature_mode": themis_feature_mode,
        "themis_pfls_size": pfls_size,
        "themis_window_count": window_count,
        "themis_window_len_us": window_len_us,
        "themis_window_count_compiled": THEMIS_COMPILED_WINDOW_COUNT if run_themis else 0,
        "themis_window_len_us_compiled": THEMIS_COMPILED_WINDOW_LEN_US if run_themis else 0,
        "themis_window_shift_bits": THEMIS_COMPILED_WINDOW_SHIFT if run_themis else 0,
        "themis_window_exact_compile": THEMIS_COMPILED_WINDOW_EXACT if run_themis else False,
        "traffic_udp_len_bytes": TRAFFIC_UDP_LEN_BYTES,
        "traffic_model": traffic_model,
        "detection_mode": detection_mode,
        "active_probe_mode": active_probe_mode,
        "traffic_pairs": [list(pair) for pair in pairs],
        "host_attach": hattach,
        "monitors": monitors,
        "scenarios": rows,
        "summary": summary,
    }


def compact_rows(rows):
    return [
        {
            "pair": row["pair"],
            "path": row["path"],
            "ping_avg_ms": row["ping_avg_ms"],
            "loss_pct": row["loss_pct"],
            "traffic_model": row.get("traffic_model", TRAFFIC_MODEL_DEFAULT),
            "burst_count": row.get("burst_count", 1),
        }
        for row in rows
    ]


def latency_loss_summary(before, after, scenario: Scenario) -> Dict[str, float]:
    before_by_pair = {tuple(row["pair"]): row for row in before}
    impacted_rtt = []
    unaffected_rtt = []
    impacted_loss = []
    unaffected_loss = []
    for row in after:
        base = before_by_pair[tuple(row["pair"])]
        if row["ping_avg_ms"] is None or base["ping_avg_ms"] is None:
            rtt_delta = 1000.0
        else:
            rtt_delta = float(row["ping_avg_ms"]) - float(base["ping_avg_ms"])
        loss_delta = float(row["loss_pct"] or 0.0) - float(base["loss_pct"] or 0.0)
        if path_contains_link(tuple(row["path"]), scenario.link):
            impacted_rtt.append(rtt_delta)
            impacted_loss.append(loss_delta)
        else:
            unaffected_rtt.append(rtt_delta)
            unaffected_loss.append(loss_delta)
    return {
        "impacted_rtt_delta_ms": _mean(impacted_rtt),
        "unaffected_rtt_delta_ms": _mean(unaffected_rtt),
        "impacted_loss_delta_pct": _mean(impacted_loss),
        "unaffected_loss_delta_pct": _mean(unaffected_loss),
    }


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _skew(values: Sequence[float]) -> float:
    values = [value for value in values if value > 0.0]
    if len(values) < 2:
        return 0.0
    high = max(values)
    low = min(values)
    return (high - low) / high if high else 0.0


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MARS/Themis Topology Zoo real BMv2/Mininet reproductions.")
    parser.add_argument("--system", choices=("both", "mars", "themis"), default="mars", help="Architecture dataplane/control-plane path to run. Use runners/run_comparison_real.sh for sequential comparison.")
    parser.add_argument("--p4-src", default=None, help="Override P4 source. Relative paths are resolved from the repository root.")
    parser.add_argument("--mars-control", default=None, help="Override MARS control module path.")
    parser.add_argument("--themis-control", default=None, help="Override Themis control module path.")
    parser.add_argument("--themis-optional-control", default=None, help="Override Themis optional model module path.")
    parser.add_argument("--topology", default="all", help="sanren, amres, carnet, representative, all, or any topologies/<name>.edges stem.")
    parser.add_argument("--trials", type=int, default=0, help="Random trials per topology; 0 keeps the four deterministic scenarios.")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--active-pairs", type=int, default=0, help="Limit traffic pairs per trial to reduce runtime.")
    parser.add_argument("--hosts", type=int, default=4, help="Number of Mininet hosts attached across the topology; max 31.")
    parser.add_argument("--themis-model", choices=("centroid", "xgboost", "xgboost-pretrained"), default="centroid", help="Passive PFLS model. xgboost requires the Python xgboost package.")
    parser.add_argument("--themis-model-path", default=None, help="XGBoost model JSON for --themis-model xgboost-pretrained.")
    parser.add_argument("--themis-labels-path", default=None, help="Label JSON for --themis-model xgboost-pretrained.")
    parser.add_argument("--themis-pretrained-dir", default=None, help="Directory containing <topology>.json and <topology>_labels.json for topology-specific pretrained XGBoost.")
    parser.add_argument("--themis-feature-mode", choices=("observed", "windowed"), default="windowed", help="windowed uses P4 src-dst feature windows; observed keeps the earlier RTT/loss fallback.")
    parser.add_argument("--window-count", type=int, default=0, help="Themis W. Default uses paper topology preset when available.")
    parser.add_argument("--window-len-us", type=int, default=0, help="Themis Wlen in microseconds. Default uses paper topology preset when available.")
    parser.add_argument("--traffic-model", choices=("constant", "ppbp-like"), default=TRAFFIC_MODEL_DEFAULT, help="constant replays a single steady UDP flow per pair; ppbp-like uses bursty on-off UDP traffic closer to the paper's PPBP workload.")
    parser.add_argument("--detection-mode", choices=("observed", "dataplane"), default="observed", help="observed uses controller RTT/loss deltas; dataplane uses P4 register reports as the failure trigger.")
    parser.add_argument("--active-probe-mode", choices=("rtt", "packet"), default="rtt", help="packet sends real Themis-marked Ethernet probe packets through BMv2/P4.")
    parser.add_argument("--pfls-size", type=int, default=3, help="Number of Themis PFLS candidate links to rank/probe.")
    args = parser.parse_args()
    setLogLevel("info")
    configure_control_modules(args.mars_control, args.themis_control, args.themis_optional_control)
    if args.p4_src:
        configure_p4_source(args.p4_src)
    elif args.system == "mars":
        configure_p4_source("models/mars/p4/mars_l2_faultloc.p4")
    elif args.system == "themis":
        configure_p4_source("models/themis/p4/themis_l2_faultloc.p4")
    else:
        raise SystemExit("combined P4 was removed; use runners/run_comparison_real.sh to run MARS and Themis sequentially")
    paper_names = ("sanren", "amres", "carnet")
    representative_names = ("fattree_k4", "fattree_k6", "spineleaf_8x24", "wanmesh_64")
    if args.topology == "all":
        names = paper_names
    elif args.topology == "representative":
        names = representative_names
    elif args.topology == "all-plus":
        names = paper_names + representative_names
    else:
        candidate = FsPath(ROOT) / "topologies" / f"{args.topology}.edges"
        if not candidate.exists():
            raise SystemExit("unknown topology %r; expected an existing topologies/%s.edges" % (args.topology, args.topology))
        names = (args.topology,)
    results = [
        run_topology(
            name,
            system=args.system,
            trials=(args.trials or None),
            seed=args.seed + idx * 1000,
            active_pairs=(args.active_pairs or None),
            host_count=args.hosts,
            themis_model=args.themis_model,
            detection_mode=args.detection_mode,
            active_probe_mode=args.active_probe_mode,
            themis_model_path=args.themis_model_path,
            themis_labels_path=args.themis_labels_path,
            themis_pretrained_dir=args.themis_pretrained_dir,
            themis_feature_mode=args.themis_feature_mode,
            window_count=(args.window_count or None),
            window_len_us=(args.window_len_us or None),
            pfls_size=max(1, args.pfls_size),
            traffic_model=args.traffic_model,
        )
        for idx, name in enumerate(names)
    ]
    out = {"experiment": "MARS/Themis Topology Zoo real BMv2/Mininet", "system": args.system, "p4_src": P4_SRC, "results": results}
    out_dir = FsPath(ROOT) / "results"
    out_dir.mkdir(exist_ok=True)
    suffix = "%s_%s_%s_%s_%s_%s_%s_pfls%d_h%d_t%d" % (args.system, args.topology, args.traffic_model, args.detection_mode, args.active_probe_mode, args.themis_model, args.themis_feature_mode, args.pfls_size, args.hosts, args.trials) if args.trials else "%s_%s_%s_%s_%s_%s_%s_pfls%d_h%d" % (args.system, args.topology, args.traffic_model, args.detection_mode, args.active_probe_mode, args.themis_model, args.themis_feature_mode, args.pfls_size, args.hosts)
    out_path = out_dir / ("topology_zoo_real_%s.json" % suffix)
    out_path.write_text(json.dumps(out, indent=2, sort_keys=True))
    print(json.dumps({item["topology"]: item["summary"] for item in results}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
