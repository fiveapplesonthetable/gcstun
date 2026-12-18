# Live path: REALITY entry, AmneziaWG link, GCS backup

```
phone (Shadowrocket)
  |  VLESS-REALITY, TCP 443, looks like a TLS visit to ya.ru
  v
Moscow xray (entry.json)
  |-- Russian site name -----> ru-fallback.py 127.0.0.1:11081
  |                              direct from Moscow; if that hangs, via the UK
  |-- private address -------> blocked
  |-- everything else -------> balancer "exit"
        |-- awg: AmneziaWG --> direct-socks-awg.py 10.68.0.2:11080 (UK)
        |-- gcs (fallback) --> gcstun muxclient 127.0.0.1:10921 -> GCS -> muxrelay (UK)
```

Sites see the home address for the UK exit and `176.113.82.126` for a Russian site
that answered directly.

## Entry

Two inbounds share the same routing:

| Tag | Port | Security |
|---|---|---|
| `vless-reality` | 443/tcp | REALITY, flow `xtls-rprx-vision`, dest and SNI `ya.ru` |
| `vless-plain` | 2053/tcp | none; kept until the last device moves off it, then removed |

REALITY: the client signs a hidden field in its TLS ClientHello with a key derived
from the server's public key. Moscow checks it. A connection without that field,
such as a censor's probe, is passed to the real `ya.ru` and gets Yandex's real
certificate. With the field, xray completes TLS 1.3 itself and reads the VLESS
request inside it. The client UUID, REALITY private key and short ID are not in this
repo (`<UUID>`, `<REALITY_PRIVATE_KEY>`, `<SHORT_ID>` in `entry.json`).

## Link to the UK

AmneziaWG (`amneziawg-go`, userspace) replaces plain WireGuard, whose handshake TSPU
blocks since 2026-12-07. Moscow is `10.68.0.1`, UDP 51822. The UK is `10.68.0.2`
and dials out, so the home router needs no open port. Both ends route
`10.68.0.0/24` with `congctl bbr`. The path into Russia drops 3-6% of packets at
random, and cubic collapses to ~0.1 MB/s on that; BBR gives 2-9 MB/s.

`direct-socks-awg.py` is SOCKS5 with TCP CONNECT and UDP ASSOCIATE. It refuses
loopback, private, CGNAT and link-local destinations after DNS. UDP relay sockets
bind in 52000-52999 so the firewall can name them.

`vpn-tunnel-guard.nft` on the UK machine lets the tunnel reach only TCP 11080, UDP
52000-52999 and ping. Nothing else on that machine is reachable from Moscow.

## Failover

xray's observatory checks `awg` every 30 s against `gstatic.com/generate_204`. If it
fails, the balancer uses its `fallbackTag`, `gcs`, and returns to `awg` when the
check passes again. `gcs` is not probed by xray, because every check through the
bucket is billed. The exporter checks it once an hour instead.

`vpn-watch.sh` runs every 2 minutes on the UK machine. After 3 failed pings over
AmneziaWG it emails that traffic is on the backup. If Moscow's port 443 is also
closed, it says the server is unreachable. It emails again on recovery.

## Files

| File | Where it runs |
|---|---|
| `entry.json`, `xray-entry.service` | Moscow, `/root/entry.json` |
| `ru-fallback.py`, `ru-fallback.service` | Moscow, `/root/ru-fallback.py` |
| `awg-exit.moscow.conf.example`, `awg-exit-up.moscow` | Moscow, `/etc/amnezia/awg-exit.conf`, `/usr/local/sbin/awg-exit-up` |
| `awg-exit.uk.conf.example`, `awg-exit-up.uk` | UK, same paths |
| `awg-exit.service` | both ends |
| `direct-socks-awg.py`, `gcstun-awg-socks.service` | UK, `/home/zim/gcstun/` |
| `vpn-tunnel-guard.nft`, `vpn-tunnel-guard.service` | UK, `/etc/nftables.d/` |
| `vpn-watch.sh`, `vpn-watch.service`, `vpn-watch.timer` | UK, `/home/zim/vpn-watch/` |

Private and preshared keys are not here. The AmneziaWG obfuscation values (Jc, S1,
H1 and so on) must match on both ends.

Moscow's firewall allows 22/tcp, 443/tcp, 2053/tcp (until removed), 51822/udp, and
9100-9101/tcp on `awg-exit` only for metrics.
