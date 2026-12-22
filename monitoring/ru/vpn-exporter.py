#!/usr/bin/env python3
"""Prometheus exporter for the RU entry box.

Exposes xray's per-route byte counters and the Amnezia health check (from
xray's /debug/vars), an hourly check of the backup route, connection counts
per route parsed from xray's access log, the number of client addresses seen
in the last 5 minutes per entry, and the AmneziaWG handshake age.

The backup (gcs) is checked here, hourly, rather than by xray's observatory
every 30 s: each check writes objects to the bucket, which are billed.
"""
import http.server
import json
import re
import subprocess
import threading
import time
import urllib.request

LISTEN = ("10.68.0.1", 9101)
XRAY_VARS = "http://127.0.0.1:11111/debug/vars"
BACKUP_SOCKS = "socks5h://127.0.0.1:10921"
BACKUP_CHECK_EVERY = 3600
PROBE_URL = "https://www.gstatic.com/generate_204"
ACCEPTED = re.compile(r"accepted (tcp|udp):\S+ \[(?:(\S+) -> )?([A-Za-z0-9_-]+)\]")
SOURCE = re.compile(r"from (?:tcp:|udp:)?\[?([0-9A-Fa-f.:]+?)\]?:\d+ accepted")
IP_WINDOW = 300  # an address counts as connected for 5 min after its last connection

lock = threading.Lock()
conns = {}  # (network, entry, route) -> count
rejected = 0
last_seen = {}  # (entry, source ip) -> time of last connection
backup = {}  # alive, ms, ok_at


def check_backup():
    while True:
        started = time.time()
        r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code} %{time_total}",
                            "--max-time", "30", "-x", BACKUP_SOCKS, PROBE_URL],
                           capture_output=True, text=True)
        code, _, secs = r.stdout.partition(" ")
        with lock:
            backup["alive"] = code == "204"
            if backup["alive"]:
                backup["ms"] = float(secs) * 1000
                backup["ok_at"] = time.time()
        # A failed check is retried after 5 min so a blip doesn't show as an hour down.
        every = BACKUP_CHECK_EVERY if backup["alive"] else 300
        time.sleep(max(60, every - (time.time() - started)))


def follow_log():
    global rejected
    while True:
        proc = subprocess.Popen(
            ["journalctl", "-f", "-n0", "-o", "cat", "-u", "xray-entry"],
            stdout=subprocess.PIPE, text=True, errors="replace")
        for line in proc.stdout:
            m = ACCEPTED.search(line)
            with lock:
                if m:
                    key = (m.group(1), m.group(2) or "", m.group(3))
                    conns[key] = conns.get(key, 0) + 1
                    src = SOURCE.search(line)
                    if src:
                        last_seen[(key[1], src.group(1))] = time.time()
                elif " rejected " in line:
                    rejected += 1
        proc.wait()
        time.sleep(2)


def xray_lines():
    try:
        with urllib.request.urlopen(XRAY_VARS, timeout=3) as r:
            v = json.load(r)
    except Exception:
        return ["xray_up 0"]
    out = ["xray_up 1", "# TYPE xray_outbound_bytes_total counter"]
    for tag, s in (v.get("stats") or {}).get("outbound", {}).items():
        for direction, key in (("down", "downlink"), ("up", "uplink")):
            out.append(f'xray_outbound_bytes_total{{route="{tag}",direction="{direction}"}} {s.get(key, 0)}')
    now = time.time()
    for tag, o in (v.get("observatory") or {}).items():
        out.append(f'xray_route_alive{{route="{tag}"}} {1 if o.get("alive") else 0}')
        if o.get("alive"):
            out.append(f'xray_route_probe_ms{{route="{tag}"}} {o.get("delay", 0)}')
        if o.get("last_seen_time"):
            out.append(f'xray_route_last_ok_age_seconds{{route="{tag}"}} {now - o["last_seen_time"]:.0f}')
    with lock:
        if "alive" in backup:
            out.append(f'xray_route_alive{{route="gcs"}} {1 if backup["alive"] else 0}')
            if backup["alive"]:
                out.append(f'xray_route_probe_ms{{route="gcs"}} {backup["ms"]:.0f}')
        if "ok_at" in backup:
            out.append(f'xray_route_last_ok_age_seconds{{route="gcs"}} {now - backup["ok_at"]:.0f}')
    return out


def awg_lines():
    try:
        r = subprocess.run(["/usr/local/bin/awg", "show", "awg-exit", "latest-handshakes"],
                           capture_output=True, text=True, timeout=3)
        ts = int(r.stdout.split()[1])
    except Exception:
        return []
    return [f"awg_last_handshake_age_seconds {time.time() - ts:.0f}" if ts else "awg_last_handshake_age_seconds -1"]


def render():
    out = xray_lines() + awg_lines()
    with lock:
        out.append("# TYPE xray_connections_total counter")
        for (net, entry, route), n in sorted(conns.items()):
            out.append(f'xray_connections_total{{network="{net}",entry="{entry}",route="{route}"}} {n}')
        cutoff = time.time() - IP_WINDOW
        for k in [k for k, t in last_seen.items() if t < cutoff]:
            del last_seen[k]
        ips = {}
        for entry, _ in last_seen:
            ips[entry] = ips.get(entry, 0) + 1
        out.append("# TYPE xray_client_ips gauge")
        for entry in ("vless-reality", "vless-plain"):
            out.append(f'xray_client_ips{{entry="{entry}"}} {ips.get(entry, 0)}')
        out.append("# TYPE xray_rejected_total counter")
        out.append(f"xray_rejected_total {rejected}")
    return ("\n".join(out) + "\n").encode()


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = render()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=follow_log, daemon=True).start()
    threading.Thread(target=check_backup, daemon=True).start()
    http.server.ThreadingHTTPServer(LISTEN, Handler).serve_forever()
