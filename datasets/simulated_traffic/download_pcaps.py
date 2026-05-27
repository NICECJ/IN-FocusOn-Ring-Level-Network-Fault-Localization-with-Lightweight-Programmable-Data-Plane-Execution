#!/usr/bin/env python3
from __future__ import annotations

import csv
import hashlib
import json
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List


ROOT = Path(__file__).resolve().parent
PCAP_DIR = ROOT / "pcaps"
META_DIR = ROOT / "metadata"
SOURCE_BASE = "https://wiki.wireshark.org"

CAPTURES: List[Dict[str, str]] = [
    {
        "file": "dns.cap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/dns.cap",
        "category": "dns",
        "description": "Classic DNS lookup trace.",
    },
    {
        "file": "dns-icmp.pcapng.gz",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/dns-icmp.pcapng.gz",
        "category": "dns/icmp",
        "description": "DNS and ICMP traffic in gzipped pcapng.",
    },
    {
        "file": "dhcp.pcap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/dhcp.pcap",
        "category": "dhcp",
        "description": "DHCP address assignment traffic.",
    },
    {
        "file": "dhcp-and-dyndns.pcap.gz",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/dhcp-and-dyndns.pcap.gz",
        "category": "dhcp/dns",
        "description": "DHCP followed by dynamic DNS.",
    },
    {
        "file": "DHCPv6.pcap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/DHCPv6.pcap",
        "category": "dhcpv6",
        "description": "DHCPv6 sample traffic.",
    },
    {
        "file": "http.cap",
        "url": f"{SOURCE_BASE}/uploads/27707187aeb30df68e70c8fb9d614981/http.cap",
        "category": "http",
        "description": "Plain HTTP request/response traffic.",
    },
    {
        "file": "http_gzip.cap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/http_gzip.cap",
        "category": "http",
        "description": "HTTP gzip transfer sample.",
    },
    {
        "file": "http2-16-ssl.pcapng",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/http2-16-ssl.pcapng",
        "category": "http2/tls",
        "description": "HTTP/2 over TLS sample.",
    },
    {
        "file": "tcp-ecn-sample.pcap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/tcp-ecn-sample.pcap",
        "category": "tcp",
        "description": "TCP ECN behavior sample.",
    },
    {
        "file": "200722_tcp_anon.pcapng",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/200722_tcp_anon.pcapng",
        "category": "tcp",
        "description": "Anonymized TCP sample.",
    },
    {
        "file": "iperf3-udp.pcapng.gz",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/iperf3-udp.pcapng.gz",
        "category": "udp/throughput",
        "description": "iperf3 UDP traffic, useful for throughput replay profiles.",
    },
    {
        "file": "iperf-mptcp-0-0.pcap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/iperf-mptcp-0-0.pcap",
        "category": "mptcp/throughput",
        "description": "iperf traffic over MPTCP.",
    },
    {
        "file": "ipv4frags.pcap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/ipv4frags.pcap",
        "category": "ipv4/fragmentation",
        "description": "IPv4 fragmentation around MTU behavior.",
    },
    {
        "file": "bgp.pcap.gz",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/bgp.pcap.gz",
        "category": "routing/bgp",
        "description": "BGP control-plane messages.",
    },
    {
        "file": "ospf.cap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/ospf.cap",
        "category": "routing/ospf",
        "description": "OSPF control-plane messages.",
    },
    {
        "file": "vlan.cap.gz",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/vlan.cap.gz",
        "category": "l2/vlan",
        "description": "VLAN-tagged Ethernet frames.",
    },
    {
        "file": "mpls-basic.cap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/mpls-basic.cap",
        "category": "mpls",
        "description": "Basic MPLS-encapsulated IP traffic.",
    },
    {
        "file": "openflow_v1.3_messages.pcapng.gz",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/openflow_v1.3_messages.pcapng.gz",
        "category": "sdn/openflow",
        "description": "OpenFlow 1.3 control messages.",
    },
    {
        "file": "sip-rtp-g711.pcap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/sip-rtp-g711.pcap",
        "category": "voip/sip-rtp",
        "description": "SIP call with RTP G.711 media.",
    },
    {
        "file": "NTP_sync.pcap",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/NTP_sync.pcap",
        "category": "ntp",
        "description": "NTP synchronization traffic.",
    },
    {
        "file": "smb-on-windows-10.pcapng",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/smb-on-windows-10.pcapng",
        "category": "smb",
        "description": "SMB traffic captured on Windows 10.",
    },
    {
        "file": "nfsv3.pcap.gz",
        "url": f"{SOURCE_BASE}/uploads/__moin_import__/attachments/SampleCaptures/nfsv3.pcap.gz",
        "category": "nfs",
        "description": "NFSv3 sample traffic.",
    },
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, path: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "mars-themis-repro/traffic-fetcher"})
    context = ssl.create_default_context()
    with urllib.request.urlopen(request, timeout=60, context=context) as response:
        path.write_bytes(response.read())


def main() -> None:
    PCAP_DIR.mkdir(parents=True, exist_ok=True)
    META_DIR.mkdir(parents=True, exist_ok=True)
    inventory = []
    failed = []
    for item in CAPTURES:
        path = PCAP_DIR / item["file"]
        status = "existing" if path.exists() and path.stat().st_size > 0 else "downloaded"
        if status == "downloaded":
            for attempt in range(3):
                try:
                    download(item["url"], path)
                    break
                except Exception as exc:
                    if attempt == 2:
                        failed.append({**item, "error": str(exc)})
                        print(f"{'failed':10s} {'-':>9s} {item['file']} {exc}", flush=True)
                        break
                    time.sleep(1 + attempt)
        if not path.exists() or path.stat().st_size <= 0:
            continue
        entry = dict(item)
        entry.update({
            "path": str(path.relative_to(ROOT)),
            "bytes": path.stat().st_size,
            "sha256": sha256(path),
            "status": status,
        })
        inventory.append(entry)
        print(f"{status:10s} {entry['bytes']:9d} {item['file']}", flush=True)

    manifest_path = META_DIR / "traffic_manifest.json"
    csv_path = META_DIR / "traffic_inventory.csv"
    failed_path = META_DIR / "failed_downloads.json"
    manifest_path.write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n")
    with csv_path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(inventory[0].keys()))
        writer.writeheader()
        writer.writerows(inventory)
    failed_path.write_text(json.dumps(failed, indent=2, sort_keys=True) + "\n")
    print(f"wrote {manifest_path.relative_to(ROOT)}")
    print(f"wrote {csv_path.relative_to(ROOT)}")
    print(f"wrote {failed_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
