#!/usr/bin/env python3
"""wifi_boost.py - chẩn đoán wifi chậm và gợi ý cách tăng tốc.

Chạy trên máy tính đang kết nối wifi nhà bạn:
    python3 wifi_boost.py

Chỉ dùng thư viện chuẩn của Python. Không thay đổi cài đặt nào, chỉ đo và gợi ý.
"""
import platform
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.request
from collections import Counter

OS = platform.system()

DNS_SERVERS = {
    "Cloudflare": "1.1.1.1",
    "Google": "8.8.8.8",
    "Quad9": "9.9.9.9",
    "OpenDNS": "208.67.222.222",
    "Viettel": "203.113.131.1",
    "VNPT": "123.23.23.23",
    "FPT": "210.245.24.20",
}
TEST_DOMAINS = ["google.com", "facebook.com", "youtube.com", "zalo.me", "shopee.vn"]


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return ""


# ---------- 1. Gateway + internet ping ----------
def default_gateway():
    if OS == "Windows":
        m = re.search(r"Default Gateway[ .]*: ([\d.]+)", run(["ipconfig"]))
    elif OS == "Darwin":
        m = re.search(r"gateway: ([\d.]+)", run(["route", "-n", "get", "default"]))
    else:
        m = re.search(r"default via ([\d.]+)", run(["ip", "route"]))
    return m.group(1) if m else None


def ping(host, count=10):
    flag = "-n" if OS == "Windows" else "-c"
    out = run(["ping", flag, str(count), host])
    loss = re.search(r"(\d+(?:\.\d+)?)% (?:packet )?loss", out)
    avg = re.search(r"(?:Average = |= [\d.]+/)(\d+(?:\.\d+)?)", out)
    return (float(avg.group(1)) if avg else None,
            float(loss.group(1)) if loss else None)


def check_ping():
    print("\n[1] Độ trễ & mất gói")
    gw = default_gateway()
    for name, host in (("Router", gw), ("Internet (8.8.8.8)", "8.8.8.8")):
        if not host:
            continue
        avg, loss = ping(host)
        print(f"  {name:20s} {host:16s} trung bình={avg} ms, mất gói={loss}%")
        if name == "Router" and avg and (avg > 20 or (loss or 0) > 2):
            print("   -> Sóng wifi tới router yếu/nhiễu. Lại gần router hoặc đổi kênh/băng tần 5GHz.")
        if name.startswith("Internet") and avg and avg > 80:
            print("   -> Ping ra internet cao. Có thể do nhà mạng, hãy test bằng dây LAN.")


# ---------- 2. DNS benchmark ----------
def dns_query_time(server, domain, timeout=2):
    qid = 0x1234
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    question = b"".join(bytes([len(p)]) + p.encode() for p in domain.split(".")) + b"\0"
    packet = header + question + struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        t = time.perf_counter()
        s.sendto(packet, (server, 53))
        s.recvfrom(512)
        return (time.perf_counter() - t) * 1000
    except Exception:
        return None
    finally:
        s.close()


def check_dns():
    print("\n[2] Tốc độ DNS (ms, càng thấp càng tốt)")
    results = {}
    for name, ip in DNS_SERVERS.items():
        times = [dns_query_time(ip, d) for d in TEST_DOMAINS]
        times = [t for t in times if t is not None]
        if times:
            results[name] = (sum(times) / len(times), ip)
    for name, (ms, ip) in sorted(results.items(), key=lambda x: x[1][0]):
        print(f"  {name:11s} {ip:16s} {ms:6.1f} ms")
    if results:
        best = min(results.items(), key=lambda x: x[1][0])
        print(f"  -> Nên đặt DNS trong router (hoặc máy) thành {best[1][1]} ({best[0]}).")


# ---------- 3. Quét kênh wifi ----------
def scan_channels():
    if OS == "Linux":
        out = run(["nmcli", "-t", "-f", "SSID,CHAN,SIGNAL", "device", "wifi", "list", "--rescan", "yes"])
        return [(l.split(":")[0], int(l.split(":")[-2]), int(l.split(":")[-1]))
                for l in out.splitlines() if l.count(":") >= 2 and l.split(":")[-2].isdigit()]
    if OS == "Windows":
        out = run(["netsh", "wlan", "show", "networks", "mode=bssid"])
        ssids = re.findall(r"^SSID \d+ : (.*)$", out, re.M)
        chans = re.findall(r"Channel\s+: (\d+)", out)
        return [("", int(c), 0) for c in chans]
    if OS == "Darwin":
        out = run(["/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport", "-s"])
        res = []
        for l in out.splitlines()[1:]:
            m = re.search(r"(-\d+)\s+(\d+)", l)
            if m:
                res.append(("", int(m.group(2)), 0))
        return res
    return []


def check_channels():
    print("\n[3] Kênh wifi xung quanh")
    nets = scan_channels()
    if not nets:
        print("  Không quét được (cần nmcli trên Linux, netsh trên Windows).")
        return
    count = Counter(c for _, c, _ in nets if c <= 14)
    for ch in sorted(count):
        print(f"  Kênh {ch:2d}: {'#' * count[ch]} ({count[ch]} mạng)")
    # 2.4GHz: chỉ 1, 6, 11 không chồng lấn; tính cả kênh lân cận
    load = {ch: sum(n for c, n in count.items() if abs(c - ch) < 5) for ch in (1, 6, 11)}
    best = min(load, key=load.get)
    print(f"  -> Với 2.4GHz, đặt kênh {best} (ít nhiễu nhất). Với 5GHz, chọn kênh ít mạng hoặc Auto.")


# ---------- 4. Tốc độ tải ----------
def check_speed():
    print("\n[4] Tốc độ tải xuống (Cloudflare)")
    url = "https://speed.cloudflare.com/__down?bytes=25000000"
    try:
        t = time.perf_counter()
        n = 0
        with urllib.request.urlopen(url, timeout=30) as r:
            while chunk := r.read(65536):
                n += len(chunk)
        dt = time.perf_counter() - t
        print(f"  {n * 8 / dt / 1e6:.1f} Mbps")
        print("  So với gói cước của bạn. Nếu thấp hơn nhiều: thử lại bằng dây LAN để biết lỗi do wifi hay nhà mạng.")
    except Exception as e:
        print(f"  Không test được: {e}")


if __name__ == "__main__":
    print(f"Chẩn đoán wifi ({OS})")
    check_ping()
    check_dns()
    check_channels()
    check_speed()
    print("\nGợi ý chung: khởi động lại router, đặt router ở nơi cao & thoáng, "
          "dùng 5GHz khi ở gần, cập nhật firmware, đổi mật khẩu nếu nghi bị dùng ké.")
