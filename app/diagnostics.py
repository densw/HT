"""Read-only Linux diagnostics with fixed targets and a short shared cache."""
import os
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

# The panel's systemd sandbox allows IPv4 only. IPv6 socket tables are readable.
_PORTS = {
    'REALITY': [('tcp', 443)],
    'Hysteria2': [('udp', 8443), ('udp6', 8444)],
    'AnyTLS': [('tcp', 10443)],
    'TUIC v5': [('udp', 10444)],
    'VLESS PQ': [('tcp', 10445)],
    'SS2022': [('tcp', 10446), ('udp', 10446)],
    'SSH': [('tcp', 2222 if Path('/etc/hosthatch-nodes/sshd_config').exists() else 22)],
}
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix='diagnostics')
_LOCK = threading.Lock()
_CACHE = {}
_PENDING = {}


def _listeners():
    tables = {}
    for proto in ('tcp', 'tcp6', 'udp', 'udp6'):
        try:
            lines = Path('/proc/net', proto).read_text().splitlines()[1:]
            expected = '0A' if proto.startswith('tcp') else '07'
            tables[proto] = {int(parts[1].split(':')[-1], 16)
                             for parts in map(str.split, lines) if parts[3] == expected}
        except (OSError, ValueError, IndexError):
            tables[proto] = None
    result = []
    for name, ports in _PORTS.items():
        checks = []
        for proto, port in ports:
            # A single dual-stack listener can appear only in the IPv6 table.
            families = [proto] if proto.endswith('6') else [proto, proto + '6']
            if any(port in (tables[f] or ()) for f in families):
                checks.append(True)
            else:
                checks.append(None if any(tables[f] is None for f in families) else False)
        result.append(dict(name=name, ports=' / '.join(dict.fromkeys(str(p) for _, p in ports)),
                           listening=False if False in checks else None if None in checks else True))
    return result


def _memory():
    try:
        stats = {line.split(':')[0]: int(line.split()[1])
                 for line in Path('/proc/meminfo').read_text().splitlines()
                 if line.startswith(('MemTotal:', 'MemAvailable:'))}
        return round(100 * (1 - stats['MemAvailable'] / stats['MemTotal']))
    except (OSError, KeyError, ValueError, IndexError, ZeroDivisionError):
        return None


def _probe(kind):
    start = time.monotonic()
    try:
        if kind == 'dns_ms':
            socket.getaddrinfo('speed.cloudflare.com', 443, socket.AF_INET, socket.SOCK_STREAM)
        else:
            context = ssl.create_default_context()
            with socket.create_connection(('1.1.1.1', 443), timeout=1.3) as conn:
                with context.wrap_socket(conn, server_hostname='1.1.1.1'):
                    pass
        return max(1, round((time.monotonic() - start) * 1000))
    except OSError:
        return None


def report():
    """Share concurrent checks and keep slow system DNS off the request thread."""
    if not _LOCK.acquire(timeout=3.2):
        return {'busy': True}
    try:
        if time.monotonic() < _CACHE.get('until', 0):
            return _CACHE['result']
        for key in ('dns_ms', 'tls_ms'):
            if key not in _PENDING or _PENDING[key].done():
                _PENDING[key] = _POOL.submit(_probe, key)
        wait(_PENDING.values(), timeout=2.8)
        result = {k: f.result() if f.done() else None for k, f in _PENDING.items()}
        result.update(sampled_at=int(time.time()), load=round(os.getloadavg()[0], 2),
                      cpus=os.cpu_count(), memory_pct=_memory(), listeners=_listeners())
        _CACHE.update(until=time.monotonic() + 8, result=result)
        return result
    finally:
        _LOCK.release()
