#!/usr/bin/env python3
"""SOCKS5 exit for the Moscow tunnel. TCP CONNECT and UDP ASSOCIATE. DNS happens here."""
import errno
import http.server
import ipaddress
import select
import socket
import threading
import time

LISTEN = ("10.68.0.2", 11080)
IDLE = 180
METRICS = ("127.0.0.1", 9102)

# Prometheus counters, exported as text on METRICS.
_lock = threading.Lock()
_connects = {}  # result -> count
_bytes = {"down": 0, "up": 0}  # down = towards Russia, up = from Russia
_active = {"tcp": 0, "udp": 0}
_udp_sessions = 0
_BUCKETS = (0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20)
_lat_counts = [0] * len(_BUCKETS)
_lat_sum = 0.0
_lat_n = 0


def _count_connect(result, seconds=None):
    global _lat_sum, _lat_n
    with _lock:
        _connects[result] = _connects.get(result, 0) + 1
        if seconds is not None:
            _lat_sum += seconds
            _lat_n += 1
            for i, b in enumerate(_BUCKETS):
                if seconds <= b:
                    _lat_counts[i] += 1


def _add(table, key, n):
    with _lock:
        table[key] += n


_CGNAT = ipaddress.ip_network("100.64.0.0/10")  # Tailscale and carrier NAT


def public_ip(ip):
    """False for loopback, private, link-local, CGNAT, multicast and other
    non-internet addresses. The exit dials whatever the client names, so
    without this anyone with the client credentials could reach this
    machine's own services, the home LAN and the tailnet."""
    a = ipaddress.ip_address(ip.split("%")[0])
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    if (a.is_loopback or a.is_private or a.is_link_local or a.is_multicast
            or a.is_unspecified or a.is_reserved):
        return False
    return not (a.version == 4 and a in _CGNAT)


class Blocked(OSError):
    pass


def connect_public(host, port, timeout):
    """Resolve, drop non-public addresses, connect to the first that works.
    Checks the resolved address, so names pointing at private IPs fail too."""
    infos = socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
    allowed = [i for i in infos if public_ip(i[4][0])]
    if not allowed:
        raise Blocked(f"refusing non-public destination {host}")
    err = None
    for fam, typ, proto, _, addr in allowed:
        s = socket.socket(fam, typ, proto)
        s.settimeout(timeout)
        try:
            s.connect(addr)
            return s
        except OSError as e:
            s.close()
            err = e
    raise err


def _classify(exc):
    if isinstance(exc, Blocked):
        return "blocked"
    if isinstance(exc, socket.gaierror):
        return "dns_failed"
    if isinstance(exc, ConnectionRefusedError):
        return "refused"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "timeout"
    if isinstance(exc, OSError) and exc.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
        return "unreachable"
    return "other_error"


def _render():
    with _lock:
        out = ["# TYPE vpnexit_tcp_connects_total counter"]
        for r in ("ok", "dns_failed", "refused", "timeout", "unreachable", "blocked", "other_error"):
            out.append(f'vpnexit_tcp_connects_total{{result="{r}"}} {_connects.get(r, 0)}')
        out.append("# TYPE vpnexit_bytes_total counter")
        for d, n in _bytes.items():
            out.append(f'vpnexit_bytes_total{{direction="{d}"}} {n}')
        out.append("# TYPE vpnexit_active_connections gauge")
        for k, n in _active.items():
            out.append(f'vpnexit_active_connections{{kind="{k}"}} {n}')
        out.append("# TYPE vpnexit_udp_sessions_total counter")
        out.append(f"vpnexit_udp_sessions_total {_udp_sessions}")
        out.append("# TYPE vpnexit_connect_seconds histogram")
        for b, c in zip(_BUCKETS, _lat_counts):
            out.append(f'vpnexit_connect_seconds_bucket{{le="{b}"}} {c}')
        out.append(f'vpnexit_connect_seconds_bucket{{le="+Inf"}} {_lat_n}')
        out.append(f"vpnexit_connect_seconds_sum {_lat_sum}")
        out.append(f"vpnexit_connect_seconds_count {_lat_n}")
    return ("\n".join(out) + "\n").encode()


class _MetricsHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = _render()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def recvall(conn, n):
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("short read")
        buf += chunk
    return buf


def read_addr(conn, atyp):
    if atyp == 1:
        host = socket.inet_ntoa(recvall(conn, 4))
    elif atyp == 3:
        host = recvall(conn, recvall(conn, 1)[0]).decode()
    elif atyp == 4:
        host = socket.inet_ntop(socket.AF_INET6, recvall(conn, 16))
    else:
        return None
    port = int.from_bytes(recvall(conn, 2), "big")
    return host, port


def fail(client, code):
    try:
        client.sendall(b"\x05" + bytes([code]) + b"\x00\x01" + b"\x00" * 6)
    except Exception:
        pass


def tcp_connect(client, host, port):
    remote = None
    started = time.monotonic()
    try:
        try:
            remote = connect_public(host, port, 20)
        except OSError as exc:
            _count_connect(_classify(exc))
            raise
        _count_connect("ok", time.monotonic() - started)
        _add(_active, "tcp", 1)
        remote.settimeout(None)
        client.sendall(b"\x05\x00\x00\x01" + b"\x00" * 6)
        pair = [client, remote]
        while True:
            ready, _, _ = select.select(pair, [], [], IDLE)
            if not ready:
                return
            for sock in ready:
                data = sock.recv(65536)
                if not data:
                    return
                if sock is client:
                    remote.sendall(data)
                    _add(_bytes, "up", len(data))
                else:
                    client.sendall(data)
                    _add(_bytes, "down", len(data))
    finally:
        if remote is not None:
            _add(_active, "tcp", -1)
        client.close()
        if remote is not None:
            remote.close()


def parse_udp(pkt):
    # SOCKS5 UDP request: RSV RSV FRAG ATYP ADDR PORT DATA. Fragments are not accepted.
    if len(pkt) < 7 or pkt[2] != 0:
        return None
    atyp = pkt[3]
    i = 4
    try:
        if atyp == 1:
            host = socket.inet_ntoa(pkt[i:i + 4])
            i += 4
        elif atyp == 3:
            n = pkt[i]
            i += 1
            host = pkt[i:i + n].decode()
            i += n
        elif atyp == 4:
            host = socket.inet_ntop(socket.AF_INET6, pkt[i:i + 16])
            i += 16
        else:
            return None
        port = int.from_bytes(pkt[i:i + 2], "big")
        i += 2
    except (IndexError, OSError, UnicodeError, ValueError):
        return None
    if port == 0:
        return None
    return host, port, pkt[i:]


def pack_udp(ip, port, data):
    try:
        addr = b"\x01" + socket.inet_aton(ip)
    except OSError:
        addr = b"\x04" + socket.inet_pton(socket.AF_INET6, ip)
    return b"\x00\x00\x00" + addr + port.to_bytes(2, "big") + data


def resolve(host, cache):
    if host in cache:
        return cache[host]
    infos = socket.getaddrinfo(host, 0, socket.AF_UNSPEC, socket.SOCK_DGRAM)
    if not infos:
        return None
    infos = [i for i in infos if public_ip(i[4][0])]
    if not infos:
        return None
    fam, _, _, _, sockaddr = infos[0]
    chosen = (fam, sockaddr[0])
    cache[host] = chosen
    return chosen


def forward_from_client(relay, v4, v6, cache, client_ep):
    while True:
        try:
            pkt, ep = relay.recvfrom(65535)
        except BlockingIOError:
            return client_ep
        if client_ep is None:
            client_ep = ep
        if ep != client_ep:
            continue
        parsed = parse_udp(pkt)
        if not parsed:
            continue
        host, port, payload = parsed
        try:
            fam, ip = resolve(host, cache)
        except (socket.gaierror, TypeError):
            continue
        out = v4 if fam == socket.AF_INET else v6
        if out is None:
            continue
        try:
            out.sendto(payload, (ip, port))
            _add(_bytes, "up", len(payload))
        except OSError:
            continue


def forward_replies(sock, relay, client_ep):
    while True:
        try:
            data, (ip, port) = sock.recvfrom(65535)
        except BlockingIOError:
            return
        if client_ep is None:
            continue
        try:
            relay.sendto(pack_udp(ip, port, data), client_ep)
            _add(_bytes, "down", len(data))
        except OSError:
            return


# UDP relay ports come from a fixed range so the tunnel firewall
# (vpn-tunnel-guard) can allow exactly these and nothing else on the VM.
RELAY_PORTS = range(52000, 53000)


def bind_relay(sock):
    for p in RELAY_PORTS:
        try:
            sock.bind((LISTEN[0], p))
            return
        except OSError as e:
            if e.errno != errno.EADDRINUSE:
                raise
    raise OSError(errno.EADDRINUSE, "no free UDP relay port")


def udp_associate(client):
    global _udp_sessions
    relay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    v4 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    v6 = None
    with _lock:
        _udp_sessions += 1
        _active["udp"] += 1
    try:
        bind_relay(relay)
        port = relay.getsockname()[1]
        client.sendall(
            b"\x05\x00\x00\x01"
            + socket.inet_aton(LISTEN[0])
            + port.to_bytes(2, "big")
        )
        try:
            v6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
            v6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        except OSError:
            v6 = None
        outs = [v4] + ([v6] if v6 is not None else [])
        for sock in [relay] + outs:
            sock.setblocking(False)
        client.setblocking(False)
        client_ep = None
        cache = {}
        last = time.monotonic()
        while True:
            timeout = IDLE - (time.monotonic() - last)
            if timeout <= 0:
                return
            ready, _, _ = select.select([client, relay] + outs, [], [], timeout)
            if not ready:
                return
            if client in ready:
                try:
                    if client.recv(65536) == b"":
                        return
                except BlockingIOError:
                    pass
            if relay in ready:
                client_ep = forward_from_client(relay, v4, v6, cache, client_ep)
            for sock in outs:
                if sock in ready:
                    forward_replies(sock, relay, client_ep)
            last = time.monotonic()
    finally:
        _add(_active, "udp", -1)
        client.close()
        relay.close()
        v4.close()
        if v6 is not None:
            v6.close()


def handle(client):
    try:
        ver, nmethods = recvall(client, 2)
        recvall(client, nmethods)
        client.sendall(b"\x05\x00")
        ver, cmd, _rsv, atyp = recvall(client, 4)
        if ver != 5:
            fail(client, 1)
            client.close()
            return
        target = read_addr(client, atyp)
        if target is None:
            fail(client, 8)
            client.close()
            return
        host, port = target
        if cmd == 1:
            tcp_connect(client, host, port)
            return
        if cmd == 3:
            udp_associate(client)
            return
        fail(client, 7)
        client.close()
    except Exception:
        fail(client, 5)
        try:
            client.close()
        except Exception:
            pass


def main():
    metrics = http.server.ThreadingHTTPServer(METRICS, _MetricsHandler)
    threading.Thread(target=metrics.serve_forever, daemon=True).start()
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(LISTEN)
    server.listen(256)
    while True:
        client, _ = server.accept()
        threading.Thread(target=handle, args=(client,), daemon=True).start()


if __name__ == "__main__":
    main()
