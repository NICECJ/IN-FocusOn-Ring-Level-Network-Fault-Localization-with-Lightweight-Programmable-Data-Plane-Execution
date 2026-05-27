from __future__ import print_function

import os
import re
import signal
import socket
import subprocess
import time

from mininet.node import Host, Switch
from mininet.link import TCLink
from mininet.net import Mininet

try:
    from p4_mininet import P4Host, P4Switch
    HAVE_P4_MININET = True
except ImportError:
    HAVE_P4_MININET = False

    class P4Host(Host):
        def config(self, **params):
            result = Host.config(self, **params)
            self.cmd("sysctl -w net.ipv6.conf.%s.disable_ipv6=1 >/dev/null 2>&1" % self.defaultIntf())
            self.cmd("ethtool --offload %s rx off tx off >/dev/null 2>&1 || true" % self.defaultIntf())
            return result

ROOT = os.environ.get("REPRO_ROOT")
if not ROOT:
    here = os.path.abspath(os.path.dirname(__file__))
    ROOT = "/workspace" if os.path.isdir("/workspace/p4") else os.path.dirname(here)

if not HAVE_P4_MININET:
    class P4Switch(Switch):
        device_id = 0

        def __init__(self, name, sw_path=None, json_path=None, thrift_port=None, log_console=False, pcap_dump=False, **kwargs):
            Switch.__init__(self, name, **kwargs)
            self.sw_path = sw_path or "/usr/local/bin/simple_switch"
            self.json_path = json_path
            self.thrift_port = int(thrift_port or 9090)
            self.log_console = log_console
            self.pcap_dump = pcap_dump
            self.process = None
            self.device_id = P4Switch.device_id
            P4Switch.device_id += 1

        def start(self, controllers):
            intf_args = []
            for port, intf in sorted(self.intfs.items()):
                if not intf or intf.name == "lo":
                    continue
                intf_args.extend(["-i", "%d@%s" % (port, intf.name)])
            log_path = os.path.join(ROOT, "build", "%s.log" % self.name)
            args = [
                self.sw_path,
                "--device-id",
                str(self.device_id),
                "--thrift-port",
                str(self.thrift_port),
            ] + intf_args + [self.json_path]
            if self.log_console:
                args.insert(1, "--log-console")
            if self.pcap_dump:
                args.extend(["--pcap", os.path.join(ROOT, "build", "%s.pcap" % self.name)])
            log = open(log_path, "w")
            self.process = self.popen(args, stdout=log, stderr=log)
            self._wait_for_thrift()

        def _wait_for_thrift(self, timeout=8.0):
            deadline = time.time() + timeout
            while time.time() < deadline:
                if self.process and self.process.poll() is not None:
                    raise RuntimeError("%s exited early; check build/%s.log" % (self.name, self.name))
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(0.2)
                try:
                    if sock.connect_ex(("127.0.0.1", self.thrift_port)) == 0:
                        return
                finally:
                    sock.close()
                time.sleep(0.1)
            raise RuntimeError("Timed out waiting for %s thrift port %d" % (self.name, self.thrift_port))

        def stop(self):
            if self.process:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except Exception:
                    self.process.send_signal(signal.SIGKILL)
                    self.process.wait()
                self.process = None
            self.deleteIntfs()

P4_SRC = os.path.join(ROOT, "p4", "l2_counter.p4")
P4_JSON = os.path.join(ROOT, "build", "l2_counter.json")
SWITCH_PATH = "/usr/local/bin/simple_switch"
CLI_PATH = "/usr/local/bin/simple_switch_CLI"


HOSTS = {
    "h1": ("10.0.0.1/24", "00:00:00:00:00:01"),
    "h2": ("10.0.0.2/24", "00:00:00:00:00:02"),
    "h3": ("10.0.0.3/24", "00:00:00:00:00:03"),
    "h4": ("10.0.0.4/24", "00:00:00:00:00:04"),
}


def compile_l2_counter():
    if os.path.exists(P4_JSON):
        return
    if not os.path.isdir(os.path.join(ROOT, "build")):
        os.makedirs(os.path.join(ROOT, "build"))
    subprocess.check_call(
        ["p4c", "--target", "bmv2", "--arch", "v1model", P4_SRC, "-o", os.path.join(ROOT, "build")]
    )


def add_p4_switch(net, name, thrift_port):
    return net.addSwitch(
        name,
        cls=P4Switch,
        sw_path=SWITCH_PATH,
        json_path=P4_JSON,
        thrift_port=thrift_port,
        log_console=False,
        pcap_dump=False,
    )


def add_host(net, name):
    ip, mac = HOSTS[name]
    return net.addHost(name, ip=ip, mac=mac)


def configure_static_arp(hosts):
    for src_name, src in hosts.items():
        for dst_name, (_ip_cidr, dst_mac) in HOSTS.items():
            if src_name == dst_name or dst_name not in hosts:
                continue
            dst_ip = _ip_cidr.split("/")[0]
            src.cmd("arp -s %s %s" % (dst_ip, dst_mac))


def cli(thrift_port, commands):
    proc = subprocess.Popen([CLI_PATH, "--thrift-port", str(thrift_port)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    stdout, _ = proc.communicate(("\n".join(commands + ["EOF"]) + "\n").encode("utf-8"))
    if proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, [CLI_PATH, "--thrift-port", str(thrift_port)])
    return stdout.decode("utf-8", "replace")


def add_l2_entry(thrift_port, mac, port):
    return cli(
        thrift_port,
        ["table_add IngressImpl.l2_fwd IngressImpl.set_egress %s => %d" % (mac, port)],
    )


def read_l2_counter(thrift_port, entry_handle):
    out = cli(thrift_port, ["counter_read IngressImpl.fwd_counter %d" % entry_handle])
    packets = bytes_ = 0
    match = re.search(r"\((\d+)\s+packets,\s+(\d+)\s+bytes\)", out, re.IGNORECASE)
    if match:
        packets = int(match.group(1))
        bytes_ = int(match.group(2))
    else:
        match = re.search(r"\((\d+)\s+bytes,\s+(\d+)\s+packets\)", out, re.IGNORECASE)
        if match:
            bytes_ = int(match.group(1))
            packets = int(match.group(2))
        else:
            match = re.search(r"packets\s*[:=]\s*(\d+).*bytes\s*[:=]\s*(\d+)", out, re.IGNORECASE | re.DOTALL)
            if match:
                packets = int(match.group(1))
                bytes_ = int(match.group(2))
            else:
                match = re.search(r"bytes\s*[:=]\s*(\d+).*packets\s*[:=]\s*(\d+)", out, re.IGNORECASE | re.DOTALL)
                if match:
                    bytes_ = int(match.group(1))
                    packets = int(match.group(2))
    return packets, bytes_, out


def make_net():
    return Mininet(controller=None, link=TCLink, host=P4Host)


def clear_qdisc(node, intf):
    node.cmd("tc qdisc del dev %s root 2>/dev/null || true" % intf)


def inject_netem(node, intf, delay_ms=0, loss_pct=0, rate=None):
    clear_qdisc(node, intf)
    parts = []
    if delay_ms:
        parts.append("delay %dms" % delay_ms)
    if loss_pct:
        parts.append("loss %.2f%%" % loss_pct)
    if rate:
        parts.append("rate %s" % rate)
    if parts:
        node.cmd("tc qdisc add dev %s root netem %s" % (intf, " ".join(parts)))


def run_udp_iperf(src, dst_ip, seconds=3, bandwidth="5M", datagram_len=1000):
    length_arg = " -l %d" % datagram_len if datagram_len else ""
    return src.cmd("iperf -c %s -u -t %d -b %s%s" % (dst_ip, seconds, bandwidth, length_arg))


def start_udp_server(host):
    return host.popen("iperf -s -u -i 1")


def parse_iperf_loss(output):
    match = re.search(r"\(([\d.]+)%\)", output)
    return float(match.group(1)) if match else 0.0


def parse_ping_avg(output):
    match = re.search(r"rtt min/avg/max/mdev = [\d.]+/([\d.]+)/", output)
    return float(match.group(1)) if match else None


def stop_server(proc):
    if proc:
        proc.terminate()
        time.sleep(0.2)
