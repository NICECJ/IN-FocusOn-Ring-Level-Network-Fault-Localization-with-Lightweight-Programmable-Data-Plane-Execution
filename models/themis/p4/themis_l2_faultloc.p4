/*
 * Themis-only BMv2/v1model data plane.
 *
 * Scope:
 * - L2 forwarding by destination MAC.
 * - Source/destination ID classification from Ethernet addresses.
 * - Source-destination counters, gap features, warning counters and probe
 *   counters used by Themis PFLS inference and active probing.
 */

#include <core.p4>
#include <v1model.p4>

typedef bit<48> mac_addr_t;
typedef bit<9> egress_spec_t;
typedef bit<16> node_id_t;
typedef bit<32> reg_idx_t;

const bit<16> THEMIS_ETHER_TYPE = 0x1234;
const bit<32> THEMIS_PAIR_STRIDE = 1024;
const bit<32> THEMIS_MAX_WINDOWS = 8;
const bit<32> THEMIS_WINDOW_COUNT = 3;
const bit<8> THEMIS_WINDOW_SHIFT = 13;

header ethernet_t {
    mac_addr_t dst_addr;
    mac_addr_t src_addr;
    bit<16> ether_type;
}

header themis_t {
    bit<16> src_id;
    bit<16> dst_id;
    bit<1> warn_mark;
    bit<1> probe_mark;
    bit<14> reserved;
}

struct headers_t {
    ethernet_t ethernet;
    themis_t themis;
}

struct metadata_t {
    node_id_t src_id;
    node_id_t dst_id;
    bit<1> warn_mark;
    bit<1> probe_mark;
}

parser ParserImpl(packet_in packet, out headers_t hdr, inout metadata_t meta, inout standard_metadata_t standard_metadata) {
    state start {
        packet.extract(hdr.ethernet);
        transition select(hdr.ethernet.ether_type) {
            THEMIS_ETHER_TYPE: parse_themis;
            default: accept;
        }
    }

    state parse_themis {
        packet.extract(hdr.themis);
        transition accept;
    }
}

control VerifyChecksumImpl(inout headers_t hdr, inout metadata_t meta) {
    apply {
    }
}

control IngressImpl(inout headers_t hdr, inout metadata_t meta, inout standard_metadata_t standard_metadata) {
    direct_counter(CounterType.packets_and_bytes) fwd_counter;

    register<bit<32>>(1024) topo_pkt_count;
    register<bit<32>>(1024) topo_byte_count;
    register<bit<32>>(1024) topo_gap_max_us;
    register<bit<48>>(1024) topo_last_ts;
    register<bit<32>>(1024) topo_probe_count;
    register<bit<32>>(1024) topo_warn_count;
    register<bit<32>>(32768) topo_window_pkt_count;
    register<bit<32>>(32768) topo_window_byte_count;
    register<bit<32>>(32768) topo_window_gap_max_us;
    register<bit<32>>(32768) topo_window_probe_count;
    register<bit<32>>(32768) topo_window_warn_count;
    register<bit<32>>(32768) topo_window_detect_count;
    register<bit<32>>(1024) themis_gap_threshold;
    register<bit<32>>(1024) themis_detect_count;
    register<bit<1>>(1024) themis_warning_seen;

    action drop() {
        mark_to_drop(standard_metadata);
    }

    action set_egress(egress_spec_t port) {
        standard_metadata.egress_spec = port;
    }

    action set_ids(node_id_t src_id, node_id_t dst_id) {
        meta.src_id = src_id;
        meta.dst_id = dst_id;
    }

    table l2_fwd {
        key = {
            hdr.ethernet.dst_addr: exact;
        }
        actions = {
            set_egress;
            drop;
            NoAction;
        }
        counters = fwd_counter;
        size = 2048;
        default_action = drop();
    }

    table classify_pair {
        key = {
            hdr.ethernet.src_addr: exact;
            hdr.ethernet.dst_addr: exact;
        }
        actions = {
            set_ids;
            NoAction;
        }
        size = 4096;
        default_action = NoAction();
    }

    action update_topology_features() {
        reg_idx_t idx;
        reg_idx_t window_idx;
        bit<32> pkt_count;
        bit<32> byte_count;
        bit<32> gap_max;
        bit<48> last_ts;
        bit<32> probe_count;
        bit<32> warn_count;
        bit<32> threshold;
        bit<32> detect_count;
        bit<1> warning_seen;
        bit<48> gap;
        bit<32> raw_window_slot;
        bit<32> window_slot;
        bit<32> sum2;
        bit<32> sum3;
        bit<32> residue;
        bit<32> window_pkt_count;
        bit<32> window_byte_count;
        bit<32> window_gap_max;
        bit<32> window_probe_count;
        bit<32> window_warn_count;
        bit<32> window_detect_count;

        idx = ((reg_idx_t) meta.src_id) * 32w32 + ((reg_idx_t) meta.dst_id);
        raw_window_slot = (bit<32>) (standard_metadata.ingress_global_timestamp >> THEMIS_WINDOW_SHIFT);
        if (THEMIS_WINDOW_COUNT == 1) {
            window_slot = 0;
        } else if (THEMIS_WINDOW_COUNT == 2) {
            window_slot = raw_window_slot & 32w1;
        } else if (THEMIS_WINDOW_COUNT == 3) {
            sum2 = (raw_window_slot & 32w3)
                + ((raw_window_slot >> 2) & 32w3)
                + ((raw_window_slot >> 4) & 32w3)
                + ((raw_window_slot >> 6) & 32w3)
                + ((raw_window_slot >> 8) & 32w3)
                + ((raw_window_slot >> 10) & 32w3);
            residue = (sum2 & 32w3) + ((sum2 >> 2) & 32w3) + ((sum2 >> 4) & 32w3);
            if (residue >= 3) { residue = residue - 3; }
            if (residue >= 3) { residue = residue - 3; }
            if (residue >= 3) { residue = residue - 3; }
            window_slot = residue;
        } else if (THEMIS_WINDOW_COUNT == 4) {
            window_slot = raw_window_slot & 32w3;
        } else if (THEMIS_WINDOW_COUNT == 5) {
            sum3 = (raw_window_slot & 32w15)
                + ((raw_window_slot >> 4) & 32w15)
                + ((raw_window_slot >> 8) & 32w15);
            residue = (sum3 & 32w15) + ((sum3 >> 4) & 32w15);
            if (residue >= 5) { residue = residue - 5; }
            if (residue >= 5) { residue = residue - 5; }
            if (residue >= 5) { residue = residue - 5; }
            if (residue >= 5) { residue = residue - 5; }
            if (residue >= 5) { residue = residue - 5; }
            if (residue >= 5) { residue = residue - 5; }
            window_slot = residue;
        } else {
            window_slot = raw_window_slot & 32w7;
        }
        window_idx = ((reg_idx_t) window_slot) * THEMIS_PAIR_STRIDE + idx;

        topo_pkt_count.read(pkt_count, idx);
        topo_byte_count.read(byte_count, idx);
        topo_gap_max_us.read(gap_max, idx);
        topo_last_ts.read(last_ts, idx);
        topo_probe_count.read(probe_count, idx);
        topo_warn_count.read(warn_count, idx);
        themis_gap_threshold.read(threshold, idx);
        themis_detect_count.read(detect_count, idx);
        themis_warning_seen.read(warning_seen, idx);
        topo_window_pkt_count.read(window_pkt_count, window_idx);
        topo_window_byte_count.read(window_byte_count, window_idx);
        topo_window_gap_max_us.read(window_gap_max, window_idx);
        topo_window_probe_count.read(window_probe_count, window_idx);
        topo_window_warn_count.read(window_warn_count, window_idx);
        topo_window_detect_count.read(window_detect_count, window_idx);

        pkt_count = pkt_count + 1;
        byte_count = byte_count + ((bit<32>) standard_metadata.packet_length);
        window_pkt_count = window_pkt_count + 1;
        window_byte_count = window_byte_count + ((bit<32>) standard_metadata.packet_length);
        if (last_ts != 0) {
            gap = standard_metadata.ingress_global_timestamp - last_ts;
            if (((bit<32>) gap) > gap_max) {
                gap_max = (bit<32>) gap;
            }
            if (((bit<32>) gap) > window_gap_max) {
                window_gap_max = (bit<32>) gap;
            }
        }
        if (meta.probe_mark == 1) {
            probe_count = probe_count + 1;
            window_probe_count = window_probe_count + 1;
        }
        if (meta.warn_mark == 1) {
            warn_count = warn_count + 1;
            window_warn_count = window_warn_count + 1;
        }
        if (threshold != 0 && gap_max > threshold && warning_seen == 0) {
            warn_count = warn_count + 1;
            detect_count = detect_count + 1;
            window_warn_count = window_warn_count + 1;
            window_detect_count = window_detect_count + 1;
            warning_seen = 1;
        }

        topo_pkt_count.write(idx, pkt_count);
        topo_byte_count.write(idx, byte_count);
        topo_gap_max_us.write(idx, gap_max);
        topo_last_ts.write(idx, standard_metadata.ingress_global_timestamp);
        topo_probe_count.write(idx, probe_count);
        topo_warn_count.write(idx, warn_count);
        themis_detect_count.write(idx, detect_count);
        themis_warning_seen.write(idx, warning_seen);
        topo_window_pkt_count.write(window_idx, window_pkt_count);
        topo_window_byte_count.write(window_idx, window_byte_count);
        topo_window_gap_max_us.write(window_idx, window_gap_max);
        topo_window_probe_count.write(window_idx, window_probe_count);
        topo_window_warn_count.write(window_idx, window_warn_count);
        topo_window_detect_count.write(window_idx, window_detect_count);
    }

    apply {
        meta.src_id = 0;
        meta.dst_id = 0;
        meta.warn_mark = 0;
        meta.probe_mark = 0;
        if (hdr.themis.isValid()) {
            meta.src_id = hdr.themis.src_id;
            meta.dst_id = hdr.themis.dst_id;
            meta.warn_mark = hdr.themis.warn_mark;
            meta.probe_mark = hdr.themis.probe_mark;
        }
        classify_pair.apply();
        l2_fwd.apply();
        if (meta.src_id != 0 && meta.dst_id != 0) {
            update_topology_features();
        }
    }
}

control EgressImpl(inout headers_t hdr, inout metadata_t meta, inout standard_metadata_t standard_metadata) {
    apply {
    }
}

control ComputeChecksumImpl(inout headers_t hdr, inout metadata_t meta) {
    apply {
    }
}

control DeparserImpl(packet_out packet, in headers_t hdr) {
    apply {
        packet.emit(hdr.ethernet);
        packet.emit(hdr.themis);
    }
}

V1Switch(
    ParserImpl(),
    VerifyChecksumImpl(),
    IngressImpl(),
    EgressImpl(),
    ComputeChecksumImpl(),
    DeparserImpl()
) main;
