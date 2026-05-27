/*
 * MARS-only BMv2/v1model data plane.
 *
 * Scope:
 * - L2 forwarding by destination MAC.
 * - Source/transit/sink role classification for PathID/FlowID telemetry.
 * - Per-epoch MARS packet, byte, gap, delivery and report registers.
 * - Report suppression so only the first alert in an event window becomes a
 *   controller-facing report.
 */

#include <core.p4>
#include <v1model.p4>

typedef bit<48> mac_addr_t;
typedef bit<9> egress_spec_t;
typedef bit<16> node_id_t;
typedef bit<32> reg_idx_t;

const bit<16> MARS_ETHER_TYPE = 0x1235;

header ethernet_t {
    mac_addr_t dst_addr;
    mac_addr_t src_addr;
    bit<16> ether_type;
}

header mars_int_t {
    bit<16> inner_ether_type;
    bit<16> path_id;
    bit<16> flow_id;
    bit<16> seq_no;
    bit<48> source_ts;
    bit<1> sink_mark;
    bit<1> report_mark;
    bit<14> reserved;
}

struct headers_t {
    ethernet_t ethernet;
    mars_int_t mars;
}

struct metadata_t {
    bit<16> path_id;
    bit<16> flow_id;
    bit<1> mars_source_role;
    bit<1> mars_sink_role;
    bit<1> mars_report_mark;
    bit<1> mars_gap_alert;
    bit<1> mars_byte_alert;
    bit<1> mars_latency_alert;
}

parser ParserImpl(packet_in packet, out headers_t hdr, inout metadata_t meta, inout standard_metadata_t standard_metadata) {
    state start {
        packet.extract(hdr.ethernet);
        transition select(hdr.ethernet.ether_type) {
            MARS_ETHER_TYPE: parse_mars;
            default: accept;
        }
    }

    state parse_mars {
        packet.extract(hdr.mars);
        transition accept;
    }
}

control VerifyChecksumImpl(inout headers_t hdr, inout metadata_t meta) {
    apply {
    }
}

control IngressImpl(inout headers_t hdr, inout metadata_t meta, inout standard_metadata_t standard_metadata) {
    direct_counter(CounterType.packets_and_bytes) fwd_counter;

    register<bit<32>>(4096) mars_path_pkt_count;
    register<bit<32>>(4096) mars_path_byte_count;
    register<bit<32>>(4096) mars_path_gap_max_us;
    register<bit<48>>(4096) mars_path_last_ts;
    register<bit<32>>(4096) mars_source_epoch_pkt_count;
    register<bit<32>>(4096) mars_sink_epoch_pkt_count;
    register<bit<32>>(4096) mars_sink_epoch_byte_count;
    register<bit<32>>(4096) mars_reservoir_threshold;
    register<bit<32>>(4096) mars_byte_interval_threshold;
    register<bit<32>>(4096) mars_latency_threshold;
    register<bit<32>>(4096) mars_latency_max_us;
    register<bit<32>>(4096) mars_raw_alert_count;
    register<bit<32>>(4096) mars_outlier_count;
    register<bit<1>>(4096) mars_alert_seen;
    register<bit<32>>(4096) mars_report_count;
    register<bit<32>>(4096) mars_gap_report_count;
    register<bit<32>>(4096) mars_byte_report_count;
    register<bit<32>>(4096) mars_latency_report_count;
    register<bit<48>>(4096) mars_report_suppress_until;
    register<bit<32>>(1) mars_report_suppression_us;

    action drop() {
        mark_to_drop(standard_metadata);
    }

    action set_egress(egress_spec_t port) {
        standard_metadata.egress_spec = port;
    }

    action set_mars_ids(bit<16> path_id, bit<16> flow_id) {
        meta.path_id = path_id;
        meta.flow_id = flow_id;
    }

    action set_mars_source_ids(bit<16> path_id, bit<16> flow_id) {
        meta.path_id = path_id;
        meta.flow_id = flow_id;
        meta.mars_source_role = 1;
    }

    action mark_mars_sink() {
        meta.mars_sink_role = 1;
    }

    action insert_mars_header() {
        hdr.mars.setValid();
        hdr.mars.inner_ether_type = hdr.ethernet.ether_type;
        hdr.mars.path_id = meta.path_id;
        hdr.mars.flow_id = meta.flow_id;
        hdr.mars.seq_no = 0;
        hdr.mars.source_ts = standard_metadata.ingress_global_timestamp;
        hdr.mars.sink_mark = 0;
        hdr.mars.report_mark = 0;
        hdr.mars.reserved = 0;
        hdr.ethernet.ether_type = MARS_ETHER_TYPE;
    }

    action strip_mars_header() {
        hdr.ethernet.ether_type = hdr.mars.inner_ether_type;
        hdr.mars.setInvalid();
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

    table classify_mars_pair {
        key = {
            hdr.ethernet.src_addr: exact;
            hdr.ethernet.dst_addr: exact;
        }
        actions = {
            set_mars_ids;
            NoAction;
        }
        size = 4096;
        default_action = NoAction();
    }

    table classify_mars_source {
        key = {
            standard_metadata.ingress_port: exact;
            hdr.ethernet.src_addr: exact;
            hdr.ethernet.dst_addr: exact;
        }
        actions = {
            set_mars_source_ids;
            NoAction;
        }
        size = 4096;
        default_action = NoAction();
    }

    table classify_mars_sink {
        key = {
            standard_metadata.egress_spec: exact;
            hdr.ethernet.dst_addr: exact;
        }
        actions = {
            mark_mars_sink;
            NoAction;
        }
        size = 1024;
        default_action = NoAction();
    }

    action update_mars_features() {
        reg_idx_t idx;
        bit<32> pkt_count;
        bit<32> byte_count;
        bit<32> gap_max;
        bit<48> last_ts;
        bit<32> threshold;
        bit<32> byte_threshold;
        bit<32> latency_threshold;
        bit<32> latency_max;
        bit<32> raw_alerts;
        bit<32> outliers;
        bit<1> alert_seen;
        bit<32> report_count;
        bit<32> gap_report_count;
        bit<32> byte_report_count;
        bit<32> latency_report_count;
        bit<48> suppress_until;
        bit<48> next_suppress_until;
        bit<32> suppression_us;
        bit<32> source_epoch_pkt_count;
        bit<32> sink_epoch_pkt_count;
        bit<32> sink_epoch_byte_count;
        bit<48> gap;
        bit<48> latency;
        bit<1> should_report;

        idx = ((reg_idx_t) meta.path_id) * 32w64 + ((reg_idx_t) meta.flow_id);

        mars_path_pkt_count.read(pkt_count, idx);
        mars_path_byte_count.read(byte_count, idx);
        mars_path_gap_max_us.read(gap_max, idx);
        mars_path_last_ts.read(last_ts, idx);
        mars_reservoir_threshold.read(threshold, idx);
        mars_byte_interval_threshold.read(byte_threshold, idx);
        mars_latency_threshold.read(latency_threshold, idx);
        mars_latency_max_us.read(latency_max, idx);
        mars_raw_alert_count.read(raw_alerts, idx);
        mars_outlier_count.read(outliers, idx);
        mars_alert_seen.read(alert_seen, idx);
        mars_report_count.read(report_count, idx);
        mars_gap_report_count.read(gap_report_count, idx);
        mars_byte_report_count.read(byte_report_count, idx);
        mars_latency_report_count.read(latency_report_count, idx);
        mars_report_suppress_until.read(suppress_until, idx);
        mars_report_suppression_us.read(suppression_us, 0);
        mars_source_epoch_pkt_count.read(source_epoch_pkt_count, idx);
        mars_sink_epoch_pkt_count.read(sink_epoch_pkt_count, idx);
        mars_sink_epoch_byte_count.read(sink_epoch_byte_count, idx);

        next_suppress_until = suppress_until;
        should_report = 0;
        pkt_count = pkt_count + 1;
        byte_count = byte_count + ((bit<32>) standard_metadata.packet_length);
        if (meta.mars_source_role == 1) {
            source_epoch_pkt_count = source_epoch_pkt_count + 1;
        }
        if (meta.mars_sink_role == 1) {
            sink_epoch_pkt_count = sink_epoch_pkt_count + 1;
            sink_epoch_byte_count = sink_epoch_byte_count + ((bit<32>) standard_metadata.packet_length);
            if (hdr.mars.isValid() && hdr.mars.source_ts != 0 && standard_metadata.ingress_global_timestamp >= hdr.mars.source_ts) {
                latency = standard_metadata.ingress_global_timestamp - hdr.mars.source_ts;
                if (latency <= 48w3000000 && ((bit<32>) latency) > latency_max) {
                    latency_max = (bit<32>) latency;
                }
                if (latency <= 48w3000000 && latency_threshold != 0 && ((bit<32>) latency) > latency_threshold) {
                    meta.mars_latency_alert = 1;
                    if (alert_seen == 0) {
                        raw_alerts = raw_alerts + 1;
                        latency_report_count = latency_report_count + 1;
                        should_report = 1;
                        alert_seen = 1;
                    }
                }
            }
        }
        if (last_ts != 0) {
            gap = standard_metadata.ingress_global_timestamp - last_ts;
            if (((bit<32>) gap) > gap_max) {
                gap_max = (bit<32>) gap;
            }
        }
        if (threshold != 0 && gap_max > threshold) {
            meta.mars_gap_alert = 1;
            if (alert_seen == 0) {
                raw_alerts = raw_alerts + 1;
                gap_report_count = gap_report_count + 1;
                should_report = 1;
                alert_seen = 1;
            }
        }
        if (byte_threshold != 0 && byte_count > byte_threshold) {
            meta.mars_byte_alert = 1;
            if (alert_seen == 0) {
                raw_alerts = raw_alerts + 1;
                byte_report_count = byte_report_count + 1;
                should_report = 1;
                alert_seen = 1;
            }
        }
        if (should_report == 1 && standard_metadata.ingress_global_timestamp >= suppress_until) {
            outliers = outliers + 1;
            report_count = report_count + 1;
            meta.mars_report_mark = 1;
            if (hdr.mars.isValid()) {
                hdr.mars.report_mark = 1;
            }
            next_suppress_until = standard_metadata.ingress_global_timestamp + ((bit<48>) suppression_us);
        }

        mars_path_pkt_count.write(idx, pkt_count);
        mars_path_byte_count.write(idx, byte_count);
        mars_path_gap_max_us.write(idx, gap_max);
        mars_path_last_ts.write(idx, standard_metadata.ingress_global_timestamp);
        mars_latency_max_us.write(idx, latency_max);
        mars_source_epoch_pkt_count.write(idx, source_epoch_pkt_count);
        mars_sink_epoch_pkt_count.write(idx, sink_epoch_pkt_count);
        mars_sink_epoch_byte_count.write(idx, sink_epoch_byte_count);
        mars_raw_alert_count.write(idx, raw_alerts);
        mars_outlier_count.write(idx, outliers);
        mars_alert_seen.write(idx, alert_seen);
        mars_report_count.write(idx, report_count);
        mars_gap_report_count.write(idx, gap_report_count);
        mars_byte_report_count.write(idx, byte_report_count);
        mars_latency_report_count.write(idx, latency_report_count);
        mars_report_suppress_until.write(idx, next_suppress_until);
    }

    apply {
        meta.path_id = 0;
        meta.flow_id = 0;
        meta.mars_source_role = 0;
        meta.mars_sink_role = 0;
        meta.mars_report_mark = 0;
        meta.mars_gap_alert = 0;
        meta.mars_byte_alert = 0;
        meta.mars_latency_alert = 0;
        if (hdr.mars.isValid()) {
            meta.path_id = hdr.mars.path_id;
            meta.flow_id = hdr.mars.flow_id;
            meta.mars_report_mark = hdr.mars.report_mark;
        }
        classify_mars_pair.apply();
        classify_mars_source.apply();
        if (meta.mars_source_role == 1 && !hdr.mars.isValid()) {
            insert_mars_header();
        }
        l2_fwd.apply();
        classify_mars_sink.apply();
        if (meta.path_id != 0 && meta.flow_id != 0) {
            update_mars_features();
        }
        if (meta.mars_sink_role == 1 && hdr.mars.isValid()) {
            strip_mars_header();
        }
    }
}

control EgressImpl(inout headers_t hdr, inout metadata_t meta, inout standard_metadata_t standard_metadata) {
    register<bit<32>>(4096) mars_queue_depth_max;

    action update_mars_queue_features() {
        reg_idx_t idx;
        bit<32> queue_depth;
        bit<32> queue_max;

        idx = ((reg_idx_t) meta.path_id) * 32w64 + ((reg_idx_t) meta.flow_id);
        queue_depth = (bit<32>) standard_metadata.deq_qdepth;
        mars_queue_depth_max.read(queue_max, idx);
        if (queue_depth > queue_max) {
            queue_max = queue_depth;
        }
        mars_queue_depth_max.write(idx, queue_max);
    }

    apply {
        if (meta.path_id != 0 && meta.flow_id != 0) {
            update_mars_queue_features();
        }
    }
}

control ComputeChecksumImpl(inout headers_t hdr, inout metadata_t meta) {
    apply {
    }
}

control DeparserImpl(packet_out packet, in headers_t hdr) {
    apply {
        packet.emit(hdr.ethernet);
        packet.emit(hdr.mars);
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
