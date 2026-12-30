"""Standalone subscription snapshots and server network telemetry."""
import ipaddress
import hmac
import speed_probe
import web_session
import subscription_links
import diagnostics
from functools import lru_cache
from profiles import expand, public_only
import json
import os
import re
import yaml
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, quote

DATA = Path(os.environ.get('CLASH_DATA', '/var/lib/clash-sub-api/snapshot.json'))
BASE = Path(__file__).resolve().parent
SITE = json.loads((BASE / 'site.json').read_text()) if (BASE / 'site.json').is_file() else {}
PUBLIC4 = str(ipaddress.IPv4Address(SITE.get('public4','192.0.2.1')))
PUBLIC6 = str(ipaddress.IPv6Address(SITE.get('public6','2001:db8::1')))
TAIL4 = str(ipaddress.IPv4Address(SITE.get('tail4','100.64.0.1')))
TAIL6 = str(ipaddress.IPv6Address(SITE.get('tail6','fd7a:115c:a1e0::1')))
TAIL_PENDING = SITE.get('tail_pending', False)
ORIGIN = subscription_links.origin(dict(SITE,public4=PUBLIC4))
HELPERS = {'/desktop/windows':'Hosthatch-Tailscale.ps1','/desktop/mac':'Hosthatch-Tailscale.command'}
TRAFFIC = {'available': False}
LOCK = threading.Lock()
METER = Path('/var/lib/hosthatch-meter/usage.json')
TAIL_RULES = (
    'IP-CIDR,100.64.0.0/10,TAILSCALE,no-resolve',
    'IP-CIDR6,fd7a:115c:a1e0::/48,TAILSCALE,no-resolve',
)


def client_type(query, user_agent):
    override = query.get('client', [''])[0].lower()
    if override in ('clash', 'shadowrocket', 'ipv4', 'public', 'tail', 'legacy'):
        return override
    return 'shadowrocket' if re.search(r'\bshadowrocket\b', user_agent, re.I) else 'clash'


def subscription_body(source, client):
    from profiles import render
    return render(source, client, (PUBLIC4, PUBLIC6), (TAIL4, TAIL6))


@lru_cache(maxsize=1)
def combined(base, extra):
    # Cache only immutable content. Each request receives its own billing fields.
    data = expand(json.loads(base), json.loads(extra))
    if TAIL_PENDING:
        public_only(data, (PUBLIC4, PUBLIC6))
    return json.dumps(data, ensure_ascii=False)


def apply_meter(data):
    profile = data['subscriptions'][data['inventory']['current']]
    summary = profile['summary']
    assert summary['title'] == 'Hosthatch'
    meter = json.loads(METER.read_text()) if METER.exists() else {}
    if not meter.get('success_at'):
        summary['usage'] = {'quota_known': False}
        data['inventory']['subscriptions'][0]['usage'] = summary['usage']
        profile['headers'].pop('subscription-userinfo', None)
        return
    used, total = meter['used_bytes'], meter['total_bytes']
    stamp = meter['success_at']
    if total <= 0 or used < 0:
        raise ValueError('Invalid bandwidth data')
    expiry = meter['expire']
    usage = dict(upload=0, download=used, total=total, expire=expiry,
                 used_bytes=used, remaining_bytes=max(0, total-used), quota_known=True,
                 upload_download_split_known=False, source=meter.get('source','HostHatch console'),
                 billing_ip=meter.get('billing_ip'),
                 updated_at=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(stamp)),
                 due_date=meter['due_date'], expiry_source='HostHatch nextduedate',
                 attempt_at=meter['attempt_at'], reported_used=meter['used'], reported_total=meter['total'],
                 stale=bool(meter.get('error')) or time.time()-stamp > 4500)
    summary.update(usage=usage, usage_source=usage['source'], metadata_updated_at=stamp,
                   usage_note='Rounded provider values. Download represents combined usage.',
                   cached_expiry_passed=time.time() >= expiry)
    data['inventory']['subscriptions'][0].update(usage=usage, usage_source=usage['source'], updated=stamp)
    profile['headers']['subscription-userinfo'] = (
        f'upload=0; download={used}; total={total}; expire={expiry}')
    body = profile['yaml'].splitlines(keepends=True)
    while body and body[0].startswith('#'):
        body.pop(0)
    profile['yaml'] = ('# Hosthatch\n# Bandwidth from HostHatch console, rounded aggregate.\n'
                       + ''.join(body))


def collect():
    previous = None
    while True:
        try:
            routes = Path('/proc/net/route').read_text().splitlines()[1:]
            interface = next(row.split()[0] for row in routes if row.split()[1] == '00000000')
            counters = Path('/sys/class/net') / interface / 'statistics'
            up = int((counters / 'tx_bytes').read_text())
            down = int((counters / 'rx_bytes').read_text())
            now = time.time()
            rates = (0, 0)
            if previous and previous[3] == interface and up >= previous[1] and down >= previous[2]:
                elapsed = max(now - previous[0], .001)
                rates = ((up - previous[1]) / elapsed, (down - previous[2]) / elapsed)
            previous = (now, up, down, interface)
            value = {'available': True, 'sampled_at': now, 'source': 'Japan server network interface',
                     'scope': 'Server interface counters since interface initialization; all applications, not provider billing',
                     'interface': interface, 'upload_bytes': up, 'download_bytes': down,
                     'upload_bytes_per_second': round(rates[0]), 'download_bytes_per_second': round(rates[1]),
                     'connections': [], 'connection_details_available': False}
        except Exception:
            previous = None
            value = {'available': False, 'error': 'Server network statistics unavailable'}
        with LOCK:
            TRAFFIC.clear()
            TRAFFIC.update(value)
        time.sleep(2)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, code, body, mime='application/json; charset=utf-8', headers=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in {'Content-Type': mime, 'Content-Length': str(len(body)),
                     'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
                     'X-Content-Type-Options': 'nosniff', **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != '/api/refresh' and not self.path.startswith('/api/speed/'):
            return self.respond(404, {'error': 'Not found'})
        try:
            if not web_session.valid(self.headers):
                return self.respond(401, {'error': 'Login required'})
            if self.headers.get('Origin') != ORIGIN:
                return self.respond(403, {'error': 'Invalid origin'})
            if self.path.startswith('/api/speed/'):
                return speed_probe.handle(self)
            with LOCK:
                trigger = Path('/run/clash-sub-api/refresh')
                if not METER.exists():
                    return self.respond(200, {'configured': False})
                previous = json.loads(METER.read_text())['attempt_at']
                if not trigger.exists() or time.time()-trigger.stat().st_mtime >= 5:
                    trigger.write_text(str(previous))
                else:
                    previous = int(trigger.read_text())
            return self.respond(202, {'previous': previous})
        except (KeyError, ValueError, OSError):
            return self.respond(503, {'error': 'Refresh unavailable'})

    def do_GET(self):
        try:
            data = json.loads(DATA.read_text(encoding='utf-8'))
        except Exception:
            return self.respond(503, {'error': 'Snapshot unavailable'})
        url = urlsplit(self.path)
        if url.path == '/Hosthatch-Tailscale.sgmodule':
            # Generic routing rules only. Never embed account or subscription data.
            module = '#!name=Hosthatch Tailscale\n[Rule]\n' + '\n'.join(TAIL_RULES) + '\n'
            return self.respond(200, module.encode(), 'text/plain; charset=utf-8')
        if url.path == '/apple-touch-icon.png':
            icon = Path(__file__).with_name('apple-touch-icon.png')
            return self.respond(200, icon.read_bytes(), 'image/png')
        query = parse_qs(url.query)
        if url.path == '/subscription':
            token = self.headers.get('Authorization', '').removeprefix('Bearer ') or query.get('token', [''])[0]
            if not hmac.compare_digest(token.encode(), data['token'].encode()):
                return self.respond(401, {'error': 'Subscription token required'})
        elif url.path == '/' and url.query:
            return self.respond(303, b'', headers={'Location':'/'})
        elif not web_session.valid(self.headers):
            if url.path == '/':
                return self.respond(200, (BASE/'entry.html').read_bytes(), 'text/html; charset=utf-8',
                                    {'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})
            return self.respond(401, {'error': 'Login required'})
        if url.path == '/api/diagnostics':
            report = diagnostics.report()
            if TAIL_PENDING and 'listeners' in report:
                report = dict(report, listeners=[x for x in report['listeners'] if x['name'] != 'SSH'])
            return self.respond(200, report)
        if url.path in HELPERS:
            if TAIL_PENDING:
                return self.respond(409, {'error': 'Connect Tailscale first'})
            filename = HELPERS[url.path]
            content = (BASE / 'desktop' / filename).read_bytes().replace(b'__TAIL4__', TAIL4.encode('ascii'))
            return self.respond(200, content, 'application/octet-stream',
                                {'Content-Disposition': 'attachment; filename="' + filename + '"'})
        if url.path in ('/subscription', '/api/subscription', '/api/inventory'):
            try:
                extra = DATA.with_name('extra.json')
                if extra.exists() and not (url.path == '/subscription' and query.get('client') == ['legacy']):
                    data = json.loads(combined(json.dumps(data,ensure_ascii=False),extra.read_bytes()))
                elif TAIL_PENDING:
                    public_only(data, (PUBLIC4, PUBLIC6))
                apply_meter(data)
            except (OSError, ValueError, KeyError, AssertionError):
                return self.respond(503, {'error': 'HostHatch usage unavailable'})
        if url.path == '/api/inventory':
            inventory = data['inventory']
            inventory['server_snapshot_at'] = data['snapshot_at']
            return self.respond(200, inventory)
        if url.path == '/api/traffic':
            with LOCK:
                payload = dict(TRAFFIC, subscription_version=subscription_links.version(data['token']))
            return self.respond(200 if payload['available'] else 503, payload)
        if url.path == '/api/subscription':
            uid = query.get('id', [data['inventory']['current']])[0]
            profile = data['subscriptions'].get(uid)
            if profile is None:
                return self.respond(404, {'error': 'Unknown subscription'})
            return self.respond(200, profile.get('summary', {}))
        if url.path == '/subscription':
            uid = query.get('id', [data['inventory']['current']])[0]
            profile = data['subscriptions'].get(uid)
            if profile is None:
                return self.respond(404, {'error': 'Unknown or unsupported subscription'})
            headers = dict(profile['headers'])
            headers['profile-web-page-url'] = ORIGIN + '/'
            client = client_type(query, self.headers.get('User-Agent', ''))
            if TAIL_PENDING and client != 'ipv4':
                client = 'public'
            headers.update({'Vary': 'User-Agent', 'X-Subscription-Client': client})
            if client == 'ipv4':
                headers['profile-title'] = 'Hosthatch IPv4'
                headers['content-disposition'] = 'attachment; filename="Hosthatch-IPv4.yaml"'
            try:
                body = subscription_body(profile['yaml'], client)
            except (ValueError, KeyError, yaml.YAMLError):
                return self.respond(503, {'error': 'Profile unavailable'})
            return self.respond(200, body.encode(), 'text/yaml; charset=utf-8', headers)
        if url.path == '/':
            html = (BASE / 'dashboard.html').read_text(encoding='utf8')
            html = html.replace('__TAIL_PENDING__', json.dumps(TAIL_PENDING))
            for tag, value in [('TAIL4', '' if TAIL_PENDING else TAIL4), ('TAIL6', '' if TAIL_PENDING else TAIL6),
                               ('PUBLIC4', PUBLIC4), ('PUBLIC6', PUBLIC6)]:
                html = html.replace('__'+tag+'__', value)
            html = html.replace('__SUB_VERSION__', subscription_links.version(data['token']))
            html = html.replace('__SUB_TOKEN__', quote(data['token'], safe=''))
            return self.respond(200, html.encode(), 'text/html; charset=utf-8',
                                {'X-Frame-Options':'DENY'})
        return self.respond(404, {'error': 'Not found'})


if __name__ == '__main__':
    threading.Thread(target=collect, daemon=True).start()
    ThreadingHTTPServer((os.environ.get('CLASH_BIND', '127.0.0.1'), 18797), Handler).serve_forever()
