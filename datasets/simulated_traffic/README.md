# Simulated Traffic PCAP Library

This directory stores public traffic captures for later MARS/Themis replay and traffic-shape experiments.

## Layout

- `pcaps/`: downloaded capture files.
- `metadata/traffic_manifest.json`: source URL, category, size and SHA-256 for each downloaded file.
- `metadata/traffic_inventory.csv`: CSV version of the manifest.
- `metadata/traffic_stats.csv`: basic file type, packet count and linktype summary.
- `metadata/failed_downloads.json`: downloads that failed or were skipped.
- `download_pcaps.py`: idempotent downloader.
- `inspect_pcaps.py`: dependency-free capture counter for pcap, pcapng and `.gz` captures.

## Current Corpus

The current corpus contains 22 public captures:

- Basic services: DNS, DNS+ICMP, DHCP, DHCP+DynDNS, DHCPv6, NTP.
- Web and transport: HTTP, HTTP gzip, HTTP/2 over TLS, TCP ECN, anonymized TCP.
- Throughput/replay: iperf3 UDP, iperf over MPTCP.
- Network behavior: IPv4 fragmentation, VLAN, MPLS.
- Control plane: BGP, OSPF, OpenFlow 1.3.
- Application/storage/media: SIP/RTP G.711, SMB, NFSv3.

The initial inspection summary is:

```text
files=22 packets=6321 bytes=3161334
```

## Refresh

Run from the repository root:

```bash
python3 datasets/simulated_traffic/download_pcaps.py
python3 datasets/simulated_traffic/inspect_pcaps.py
```

The downloader skips existing files and rewrites the metadata.

## Replay Notes

For Mininet/BMv2 experiments, prefer small Ethernet captures first:

```bash
tcpreplay --intf1 h1-eth0 datasets/simulated_traffic/pcaps/http.cap
tcpreplay --intf1 h1-eth0 datasets/simulated_traffic/pcaps/iperf3-udp.pcapng.gz
```

Before replaying in MARS dataplane mode, keep effective frame sizes below the MTU after MARS header insertion. The synthetic iperf generator currently uses 1000-byte UDP datagrams for this reason.

## External Large-Trace Sources

Large backbone/security datasets are not downloaded by default because they can be hundreds of MB to many GB and may have separate citation or access requirements. Use these later for scale experiments:

- MAWI/WIDE traffic archive: `https://mawi.wide.ad.jp/mawi/`
- CAIDA anonymized internet traces: `https://www.caida.org/catalog/datasets/passive_dataset/`
- Canadian Institute for Cybersecurity datasets: `https://www.unb.ca/cic/datasets/`

For published results, cite the original dataset page for every trace used.
