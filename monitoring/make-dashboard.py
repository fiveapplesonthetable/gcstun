#!/usr/bin/env python3
"""Generates grafana/dashboards/russia-vpn.json.

Design rules (see the dataviz skill):
- Every number shows its trend: a sparkline on the tile, or (traffic tiles,
  route in use) the detailed chart directly below it. Sparklines use fixed
  scales so the line stays under the number.
- One fixed colour per entity across the whole dashboard (validated CVD-safe
  categorical palette, dark-mode steps); status colours only for state.
- Every card has a plain-English description (the (i) icon).
- Times are UK time.
"""
import json

DS = {"type": "prometheus", "uid": "prom"}

# Categorical slots (dark-mode steps), assigned by entity, never by position.
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, VIOLET = "#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#9887ef"
# Status palette: reserved for state, always paired with a word/symbol.
GOOD, WARN, SERIOUS, CRIT = "#0aac23", "#fbb315", "#f18a59", "#dc3c3d"
NEUTRAL = "#9c9c9c"

# Dict order is legend order everywhere.
ROUTES = {  # route label -> (display name, colour)
    "awg": ("UK via Amnezia", BLUE),
    "gcs": ("UK via backup (paid)", ORANGE),
    "direct": ("Russia direct", AQUA),
    "block": ("Blocked", NEUTRAL),
}
PATHS = {  # ping path -> (display name, colour)
    "amnezia tunnel": ("Amnezia tunnel", BLUE),
    "public internet": ("Public internet", YELLOW),
}
ENTRIES = {  # phone entry -> (display name, colour)
    "vless-reality": ("Encrypted :443", BLUE),
    "vless-plain": ("Unencrypted :2053", ORANGE),
}
HOSTS = {"home-vm": ("Home VM", VIOLET), "russia": ("Russian server", MAGENTA)}
REASONS = {  # exit failure reason -> plain name
    "timeout": "Timed out",
    "dns_failed": "Domain not found",
    "refused": "Refused by site",
    "unreachable": "No route",
    "blocked": "Blocked (private address)",
    "other_error": "Other",
}

panels = []
y = 0


def named(mapping):
    """Overrides that give each series its plain name and its fixed colour."""
    out = []
    for key, (name, colour) in mapping.items():
        out.append({"matcher": {"id": "byName", "options": key},
                    "properties": [{"id": "displayName", "value": name},
                                   {"id": "color", "value": {"mode": "fixed", "fixedColor": colour}}]})
    return out


def upload_style(mapping):
    """Upload series ('<key> up'): same colour, dashed, no fill, kept out of the legend."""
    return [{"matcher": {"id": "byName", "options": f"{key} up"},
             "properties": [{"id": "displayName", "value": f"{name} (upload)"},
                            {"id": "custom.hideFrom", "value": {"legend": True, "tooltip": False, "viz": False}},
                            {"id": "color", "value": {"mode": "fixed", "fixedColor": colour}},
                            {"id": "custom.fillOpacity", "value": 0},
                            {"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [6, 4]}}]}
            for key, (name, colour) in mapping.items()]


def place(p, x, w, h):
    p["gridPos"] = {"x": x, "y": y, "w": w, "h": h}
    panels.append(p)
    return p


def row(title):
    global y
    panels.append({"type": "row", "title": title, "collapsed": False,
                   "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []})
    y += 1


def per_route(template, routes, suffix=""):
    """One query per route, in ROUTES order, so legends never reorder."""
    return [(template.format(route=r), r + suffix) for r in routes]


def targets(*exprs):
    return [{"datasource": DS, "refId": chr(65 + i), "expr": e, "legendFormat": lf}
            for i, (e, lf) in enumerate(exprs)]


def stat(title, desc, expr, x, w=6, h=5, unit=None, decimals=None, colour=BLUE,
         steps=None, mappings=None, background=False, calc="lastNotNull", spark=None, trend=True):
    """A number with its trend (sparkline). Neutral numbers use a fixed colour;
    numbers with good/bad levels colour the value by status."""
    d = {"unit": unit or "none", "mappings": mappings or []}
    if decimals is not None:
        d["decimals"] = decimals
    if spark:
        # Scale for the trend line only: keeps it in the bottom of the tile,
        # clear of the number. Values outside the scale are clipped.
        d["min"], d["max"] = spark
    if steps:
        d["color"] = {"mode": "thresholds"}
        d["thresholds"] = {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in steps]}
    else:
        d["color"] = {"mode": "fixed", "fixedColor": colour}
    return place({
        "type": "stat", "title": title, "description": desc, "datasource": DS,
        "targets": targets((expr, "")),
        # $__interval windows need at least two scrapes in them
        **({"interval": "1m"} if "$__interval" in expr else {}),
        "fieldConfig": {"defaults": d, "overrides": []},
        "options": {"reduceOptions": {"calcs": [calc]}, "graphMode": "area" if trend else "none",
                    "colorMode": "background" if background else ("value" if steps else "none"),
                    "textMode": "value", "justifyMode": "center", "wideLayout": False,  # wide layout draws the number on top of the trend line
                    "showPercentChange": False,
                    # fixed size keeps the number in the space above the trend line
                    "text": {"valueSize": 30 if background else 34}},
    }, x, w, h)


def chart(title, desc, exprs, x, w, h=8, unit=None, overrides=None, stack=False, bars=False,
          fill=0, minv=None, maxv=None, threshold=None, legend=True):
    custom = {"lineWidth": 2, "fillOpacity": fill, "showPoints": "never", "spanNulls": 60000,
              "drawStyle": "bars" if bars else "line", "axisSoftMin": 0,
              "stacking": {"mode": "normal" if stack else "none"},
              "gradientMode": "none"}
    d = {"unit": unit or "none", "custom": custom, "color": {"mode": "fixed", "fixedColor": BLUE}}
    if minv is not None:
        d["min"] = minv
    if maxv is not None:
        d["max"] = maxv
    if threshold is not None:
        value, colour = threshold
        d["thresholds"] = {"mode": "absolute", "steps": [{"color": "transparent", "value": None},
                                                         {"color": colour, "value": value}]}
        custom["thresholdsStyle"] = {"mode": "dashed"}
    return place({
        "type": "timeseries", "title": title, "description": desc, "datasource": DS,
        "targets": targets(*exprs),
        "fieldConfig": {"defaults": d, "overrides": overrides or []},
        "options": {"legend": {"showLegend": legend, "displayMode": "list", "placement": "bottom"},
                    "tooltip": {"mode": "multi", "sort": "desc"}},
    }, x, w, h)


ALIVE = 'max(xray_route_alive{route="awg"})'
SUCCESS = ('sum(increase(vpnexit_tcp_connects_total{result="ok"}[$__interval])) / '
           'clamp_min(sum(increase(vpnexit_tcp_connects_total{result!="blocked"}[$__interval])), 1) * 100')
UPDOWN = [{"type": "value", "options": {"1": {"text": "✓ up", "color": GOOD}, "0": {"text": "✕ down", "color": CRIT}}}]
UK = ("awg", "gcs")
ALL = ("awg", "gcs", "direct")

# ---------------------------------------------------------------- 1. Status
row("Status")
stat("Route in use",
     "Route currently carrying UK traffic. Amnezia is the normal free route. Backup means Amnezia is down and "
     "traffic is relayed through Google Cloud Storage (~£0.10/GB). Red means the Russian server is unreachable.",
     ALIVE, background=True, steps=[(CRIT, None)],
     mappings=[{"type": "value", "options": {
         "1": {"text": "✓ Amnezia", "color": GOOD},
         "0": {"text": "⚠ Backup (paid)", "color": WARN}}},
         {"type": "special", "options": {"match": "null", "result": {"text": "✕ Russia unreachable", "color": CRIT}}}],
     x=0, trend=False)
stat("Amnezia uptime",
     "Share of the selected range in which the Amnezia route passed its health check. Normal: 99.9% or more.",
     'avg(avg_over_time(xray_route_alive{route="awg"}[$__interval])) * 100', unit="percent", decimals=2, x=6,
     calc="mean", spark=(85, 140), steps=[(CRIT, None), (WARN, 99), (GOOD, 99.9)])
stat("Connections OK",
     "Share of UK connections that opened in the selected range. Normal: above 97%. Some failures are always "
     "present (dead sites, bad links in apps). Blocked private addresses are excluded.",
     SUCCESS, unit="percent", decimals=1, x=12, calc="mean", spark=(85, 140),
     steps=[(CRIT, None), (WARN, 90), (GOOD, 97)])
stat("Amnezia latency",
     "Current time to fetch a test page from Russia through Amnezia (Russia → home → Google). "
     "Normal: 250–400 ms. Above 1 s the route is degraded.",
     'max(xray_route_probe_ms{route="awg"}) and on() (' + ALIVE + ' == 1)', unit="ms", decimals=0, x=18,
     steps=[(GOOD, None), (WARN, 800), (CRIT, 2000)], spark=(0, 2500))
y += 5

# ---------------------------------------------------------------- 2. Traffic
row("Traffic")
stat("Download speed",
     "Current download speed to the phone, all routes. 1080p video needs about 5 Mbit/s.",
     'sum(rate(xray_outbound_bytes_total{direction="down"}[$__rate_interval])) * 8', unit="bps", decimals=1, x=0,
     trend=False)
stat("UK data",
     "Data in both directions over Amnezia and the backup in the selected range.",
     'sum(increase(xray_outbound_bytes_total{route=~"awg|gcs"}[$__interval]))', unit="decbytes", decimals=2, x=6,
     colour=BLUE, calc="sum", trend=False)
stat("Russia direct data",
     "Data in both directions for Russian sites in the selected range. These leave the Russian server directly.",
     'sum(increase(xray_outbound_bytes_total{route="direct"}[$__interval]))', unit="decbytes", decimals=2, x=12,
     colour=AQUA, calc="sum", trend=False)
stat("Backup cost",
     "Estimated Google Cloud data charge for backup-route downloads in the selected range, at £0.10/GB. "
     "Excludes the backup's standing cost for checking its bucket while idle (well under £1/month).",
     'sum(increase(xray_outbound_bytes_total{route="gcs",direction="down"}[$__interval])) / 1e9 * 0.10',
     unit="currencyGBP", decimals=2, x=18, colour=ORANGE, calc="sum", trend=False)
y += 5
chart("Throughput by route",
      "Download speed per route above zero, upload below zero (dashed).",
      per_route('sum(rate(xray_outbound_bytes_total{{route="{route}",direction="down"}}[$__rate_interval])) * 8', ALL)
      + per_route('sum(rate(xray_outbound_bytes_total{{route="{route}",direction="up"}}[$__rate_interval])) * -8', ALL, " up"),
      0, 16, 9, "bps", overrides=named(ROUTES) + upload_style(ROUTES), fill=15)
chart("Data volume",
      "Data per bar and route, both directions. Bars are at least one hour; longer ranges use longer bars.",
      per_route('sum(increase(xray_outbound_bytes_total{{route="{route}"}}[$__interval]))', ALL),
      16, 8, 9, "decbytes", overrides=named(ROUTES), stack=True, bars=True, fill=85)
for t in panels[-1]["targets"]:
    t["interval"] = "1h"
y += 9
chart("New connections",
      "Connections opened per minute, by route. A phone in use typically opens 20–60 a minute.",
      per_route('sum(rate(xray_connections_total{{route="{route}"}}[$__rate_interval])) * 60', ALL + ("block",)),
      0, 8, 7, "short", overrides=named(ROUTES), stack=True, fill=60)
chart("Phone addresses connected",
      "Distinct internet addresses that opened a connection in the last 5 minutes, by phone entry. "
      "Not a device count: phones on one Wi-Fi share an address, and a phone on mobile data changes address.",
      [(f'max(xray_client_ips{{entry="{e}"}})', e) for e in ENTRIES],
      8, 8, 7, "short", overrides=named(ENTRIES))
chart("Open connections at home exit",
      "Connections currently open through the home VM. TCP carries web and app traffic; UDP carries calls.",
      [('max(vpnexit_active_connections{kind="tcp"})', "TCP"), ('max(vpnexit_active_connections{kind="udp"})', "UDP")],
      16, 8, 7, "short",
      overrides=[{"matcher": {"id": "byName", "options": k},
                  "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]}
                 for k, c in (("TCP", "#1757ac"), ("UDP", "#9dc8f7"))])
y += 7

# ---------------------------------------------------------------- 3. Errors and latency
row("Errors and latency")
chart("Connection success rate",
      "Share of UK connections that opened. Dashed line: 97%. Short dips are normal.",
      [('sum(rate(vpnexit_tcp_connects_total{result="ok"}[$__rate_interval])) / '
        'clamp_min(sum(rate(vpnexit_tcp_connects_total{result!="blocked"}[$__rate_interval])), 1e-9) * 100', "Success")],
      0, 8, 8, "percent", minv=0, maxv=100, threshold=(97, WARN), legend=False, fill=10)
place({
    "type": "bargauge", "title": "Failed connections by reason",
    "description": "Failed UK connections in the selected range. Timeouts and unknown domains are usually the "
                   "site's fault. Blocked = requests for private addresses, refused by design.",
    "datasource": DS,
    "targets": [{"datasource": DS, "refId": "A", "instant": True, "legendFormat": "{{result}}",
                 "expr": 'sort_desc(sum by (result) (increase(vpnexit_tcp_connects_total{result!="ok"}[$__range])))'}],
    "fieldConfig": {"defaults": {"unit": "short", "decimals": 0, "min": 0,
                                 "color": {"mode": "fixed", "fixedColor": SERIOUS}},
                    "overrides": [{"matcher": {"id": "byName", "options": k},
                                   "properties": [{"id": "displayName", "value": v}]} for k, v in REASONS.items()]},
    "options": {"orientation": "horizontal", "displayMode": "basic", "showUnfilled": True,
                "valueMode": "text", "namePlacement": "top", "sizing": "auto",
                "reduceOptions": {"calcs": ["lastNotNull"]}},
}, 8, 8, 8)
chart("Connect time at home exit",
      "Time for the home VM to open a connection to the requested site. p50 is typical; p90 and p99 are the slow tail.",
      [('histogram_quantile(0.5, sum by (le) (rate(vpnexit_connect_seconds_bucket[$__rate_interval])))', "p50"),
       ('histogram_quantile(0.9, sum by (le) (rate(vpnexit_connect_seconds_bucket[$__rate_interval])))', "p90"),
       ('histogram_quantile(0.99, sum by (le) (rate(vpnexit_connect_seconds_bucket[$__rate_interval])))', "p99")],
      16, 8, 8, "s",
      overrides=[{"matcher": {"id": "byName", "options": n},
                  "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]}
                 for n, c in (("p50", "#9dc8f7"), ("p90", "#338ced"), ("p99", "#1757ac"))])
y += 8

# ---------------------------------------------------------------- 4. Links
row("Links")
place({
    "type": "state-timeline", "title": "Health checks",
    "description": "Green = passing, red = failing. Amnezia is checked from Russia every 30 s; while it fails, traffic "
                   "moves to the backup automatically. The backup is checked hourly (each check is billed). Phone entries are checked from home on ports 443 "
                   "(encrypted link) and 2053 (old link). Tunnel keys fail if Amnezia has not re-keyed for 3 minutes.",
    "datasource": DS,
    "targets": targets(('max(xray_route_alive{route="awg"})', "Amnezia route"),
                       ('max(xray_route_alive{route="gcs"})', "Backup route"),
                       ('max(awg_last_handshake_age_seconds) < bool 180', "Amnezia tunnel keys"),
                       ('max(probe_success{job="entry-port",instance="176.113.82.126:443"})', "Phone entry :443"),
                       ('max(probe_success{job="entry-port",instance="176.113.82.126:2053"})', "Phone entry :2053")),
    "fieldConfig": {"defaults": {"color": {"mode": "thresholds"}, "custom": {"fillOpacity": 85, "lineWidth": 0},
                                 "mappings": UPDOWN}, "overrides": []},
    "options": {"showValue": "never", "mergeValues": True, "rowHeight": 0.8, "legend": {"showLegend": False}},
}, 0, 12, 7)
chart("Route latency",
      "Time to fetch a test page through each route, measured from Russia: Amnezia every 30 s, the backup "
      "hourly. The backup is always slower: it relays through Google Cloud Storage.",
      per_route('max(xray_route_probe_ms{{route="{route}"}})', UK), 12, 12, 7, "ms", overrides=named(ROUTES))
y += 7
chart("Ping home → Russia",
      "Round-trip time from home to the Russian server, through the tunnel and over the public internet. Normal: ~50 ms.",
      [(f'max(probe_icmp_duration_seconds{{job="ping",path="{k}",phase="rtt"}} '
        f'and on (instance) probe_success{{job="ping",path="{k}"}} == 1)', k) for k in PATHS],
      0, 8, 8, "s", overrides=named(PATHS))
chart("Ping loss",
      "Share of pings with no reply. The tunnel should stay near 0%. Public-internet loss into Russia is common "
      "and is what slows unprotected TCP.",
      [(f'1 - avg(avg_over_time(probe_success{{job="ping",path="{k}"}}[$__interval]))', k) for k in PATHS],
      8, 8, 8, "percentunit", overrides=named(PATHS), minv=0)
for t in panels[-1]["targets"]:
    t["interval"] = "1m"
chart("TCP retransmissions",
      "Share of TCP segments each machine had to resend. 1–5% is normal on a link into Russia.",
      [('sum(rate(node_netstat_Tcp_RetransSegs{host="home-vm"}[$__rate_interval])) / '
        'clamp_min(sum(rate(node_netstat_Tcp_OutSegs{host="home-vm"}[$__rate_interval])), 1)', "home-vm"),
       ('sum(rate(node_netstat_Tcp_RetransSegs{host="russia"}[$__rate_interval])) / '
        'clamp_min(sum(rate(node_netstat_Tcp_OutSegs{host="russia"}[$__rate_interval])), 1)', "russia")],
      16, 8, 8, "percentunit", overrides=named(HOSTS), minv=0)
y += 8

# ---------------------------------------------------------------- 5. Russian server
row("Russian server")
stat("CPU",
     "CPU use on the Russian server (one core). It handles all encryption, so it rises with download speed. "
     "Sustained use near 100% limits throughput.",
     '1 - avg(rate(node_cpu_seconds_total{host="russia",mode="idle"}[$__rate_interval]))', unit="percentunit", decimals=0,
     x=0, steps=[(GOOD, None), (WARN, 0.75), (CRIT, 0.95)], spark=(0, 2.5))
stat("Memory available",
     "Available memory on the Russian server (366 MB total). Below ~40 MB services start failing.",
     'node_memory_MemAvailable_bytes{host="russia"}', unit="bytes", decimals=0, x=6,
     steps=[(CRIT, None), (WARN, 40e6), (GOOD, 80e6)], spark=(0, 384e6 * 2.5))
stat("Disk free",
     "Free space on the Russian server's root disk (10 GB).",
     'node_filesystem_avail_bytes{host="russia",mountpoint="/"}', unit="bytes", decimals=1, x=12,
     steps=[(CRIT, None), (WARN, 1e9), (GOOD, 2e9)], spark=(0, 10e9))
stat("Rejected probes",
     "Connections to the phone entry rejected for lacking a valid key in the selected range. Internet scanners; "
     "harmless.",
     'sum(increase(xray_rejected_total[$__interval]))', unit="short", decimals=0, x=18, colour=NEUTRAL, calc="sum",
     trend=False)
y += 5
chart("Network traffic",
      "All traffic on the Russian server's network interface: in above zero, out below zero (dashed).",
      [('rate(node_network_receive_bytes_total{host="russia",device="eth0"}[$__rate_interval]) * 8', "In"),
       ('rate(node_network_transmit_bytes_total{host="russia",device="eth0"}[$__rate_interval]) * -8', "Out")],
      0, 24, 7, "bps", fill=15,
      overrides=[{"matcher": {"id": "byName", "options": "In"},
                  "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": MAGENTA}}]},
                 {"matcher": {"id": "byName", "options": "Out"},
                  "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": MAGENTA}},
                                 {"id": "custom.fillOpacity", "value": 0},
                                 {"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [6, 4]}}]}])
y += 7

for i, p in enumerate(panels, 1):
    p["id"] = i

dash = {
    "uid": "russia-vpn", "title": "Russia VPN", "editable": False,
    "timezone": "Europe/London", "weekStart": "monday",
    "time": {"from": "now-6h", "to": "now"}, "refresh": "10s",
    "timepicker": {"refresh_intervals": ["5s", "10s", "30s", "1m", "5m"]},
    "graphTooltip": 1,  # shared crosshair across charts
    # Red bands on every chart while traffic was on the paid backup.
    "annotations": {"list": [{
        "name": "Backup periods", "datasource": DS, "enable": True, "iconColor": CRIT,
        "expr": '(max(xray_route_alive{route="awg"}) == 0) + 1', "step": "30s",
        "titleFormat": "Traffic on backup route", "useValueForTime": False}]},
    "schemaVersion": 39, "tags": ["vpn"], "panels": panels,
    "links": [{"title": "Machine details", "type": "link", "url": "/d/rYdddlPWk", "icon": "dashboard"}],
}
json.dump(dash, open("grafana/dashboards/russia-vpn.json", "w"), indent=1)
print(len(panels), "panels")
