# Monitoring

Prometheus, Grafana, node-exporter and blackbox run on the UK machine with
`docker compose`, all on 127.0.0.1. Grafana is reached over the tailnet with
`tailscale serve`. Set `GRAFANA_ADMIN_PASSWORD` before `docker compose up -d`.

| Part | What it reports |
|---|---|
| `ru/vpn-exporter.py` (Moscow, `10.68.0.1:9101`) | connections and bytes per route from xray, route health, rejected probes, client addresses seen in the last 5 min per entry; checks the GCS backup hourly |
| `ru/node-exporter.service` (Moscow, `10.68.0.1:9100`) | CPU, memory, disk, network, TCP retransmissions |
| `direct-socks-awg.py` (UK, `127.0.0.1:9102`) | exit-side connections, failures by reason, connect time |
| blackbox | ping to Moscow over AmneziaWG and the public internet, TCP checks of the entry ports |

`make-dashboard.py` writes `grafana/dashboards/russia-vpn.json`. Edit the script,
not the JSON, and re-run it. Grafana reloads the file within about 10 s.
