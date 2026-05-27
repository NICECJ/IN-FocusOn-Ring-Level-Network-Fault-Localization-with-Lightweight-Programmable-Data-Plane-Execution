#!/usr/bin/env python3
from __future__ import annotations

import csv
import gzip
import json
import struct
from pathlib import Path
from typing import Dict, Iterable, Tuple


ROOT = Path(__file__).resolve().parent
PCAP_DIR = ROOT / "pcaps"
META_DIR = ROOT / "metadata"


def open_capture(path: Path) -> bytes:
    data = path.read_bytes()
    if data[:2] == b"\x1f\x8b":
        return gzip.decompress(data)
    return data


def inspect_pcap(data: bytes) -> Tuple[str, int, int | None]:
    if len(data) < 24:
        return "pcap/truncated", 0, None
    magic = data[:4]
    endian_by_magic = {
        b"\xd4\xc3\xb2\xa1": "<",
        b"\xa1\xb2\xc3\xd4": ">",
        b"\x4d\x3c\xb2\xa1": "<",
        b"\xa1\xb2\x3c\x4d": ">",
    }
    endian = endian_by_magic.get(magic)
    if endian is None:
        return "unknown", 0, None
    _magic, _major, _minor, _tz, _sigfigs, _snaplen, linktype = struct.unpack(endian + "IHHIIII", data[:24])
    offset = 24
    packets = 0
    while offset + 16 <= len(data):
        _ts_sec, _ts_usec, incl_len, _orig_len = struct.unpack(endian + "IIII", data[offset : offset + 16])
        offset += 16
        if incl_len < 0 or offset + incl_len > len(data):
            break
        offset += incl_len
        packets += 1
    return "pcap", packets, linktype


def inspect_pcapng(data: bytes) -> Tuple[str, int, int | None]:
    if len(data) < 12 or data[:4] != b"\x0a\x0d\x0d\x0a":
        return "unknown", 0, None
    byte_order_magic = data[8:12]
    endian = "<" if byte_order_magic == b"\x4d\x3c\x2b\x1a" else ">"
    offset = 0
    packets = 0
    first_linktype = None
    while offset + 12 <= len(data):
        block_type, block_len = struct.unpack(endian + "II", data[offset : offset + 8])
        if block_len < 12 or offset + block_len > len(data):
            break
        body = data[offset + 8 : offset + block_len - 4]
        if block_type == 0x00000001 and first_linktype is None and len(body) >= 2:
            first_linktype = struct.unpack(endian + "H", body[:2])[0]
        elif block_type in (0x00000003, 0x00000006):
            packets += 1
        offset += block_len
    return "pcapng", packets, first_linktype


def inspect_file(path: Path) -> Dict[str, object]:
    data = open_capture(path)
    compressed = path.read_bytes()[:2] == b"\x1f\x8b"
    if data[:4] == b"\x0a\x0d\x0d\x0a":
        capture_type, packets, linktype = inspect_pcapng(data)
    else:
        capture_type, packets, linktype = inspect_pcap(data)
    return {
        "file": path.name,
        "bytes_on_disk": path.stat().st_size,
        "bytes_uncompressed": len(data),
        "compressed": int(compressed),
        "capture_type": capture_type,
        "packet_count": packets,
        "linktype": linktype,
    }


def main() -> None:
    META_DIR.mkdir(parents=True, exist_ok=True)
    rows = [inspect_file(path) for path in sorted(PCAP_DIR.iterdir()) if path.is_file()]
    json_path = META_DIR / "traffic_stats.json"
    csv_path = META_DIR / "traffic_stats.csv"
    json_path.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n")
    with csv_path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    total_packets = sum(int(row["packet_count"]) for row in rows)
    total_bytes = sum(int(row["bytes_on_disk"]) for row in rows)
    print(f"files={len(rows)} packets={total_packets} bytes={total_bytes}")
    print(f"wrote {json_path.relative_to(ROOT)}")
    print(f"wrote {csv_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
