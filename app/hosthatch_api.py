"""HostHatch v1. Only fetch one server during regular collection."""
import json
import re
from datetime import date, datetime, time, timedelta, timezone
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(path, key):
    if not key or not key.isascii() or not key.isprintable() or ' ' in key:
        raise ValueError('Invalid credential')
    req = Request('https://console.hosthatch.com/api/v1/' + path, headers={
        'Authorization': 'Bearer ' + key, 'Accept': 'application/json',
        'User-Agent': 'HT-Meter/1.0'})
    with build_opener(NoRedirect).open(req, timeout=20) as response:
        return json.load(response)


def component(value):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise ValueError('Invalid project or server identifier')
    return value


def parse(server, scope='server'):
    if scope not in ('server', 'pool'):
        raise ValueError('Unknown bandwidth scope')
    bandwidth = server['bandwidth']
    if scope == 'pool':
        if bandwidth['pooled'] is not True:
            raise ValueError('Pool unavailable')
        bandwidth = bandwidth['pool']
    used, base, extra = (bandwidth[k] for k in ('used_gb','allocated_gb','extra_gb'))
    if any(type(n) is not int or n < 0 for n in (used, base, extra)) or base + extra == 0:
        raise ValueError('Missing or invalid bandwidth')
    due = date.fromisoformat(server['billing']['next_due_date'])
    end = datetime.combine(due, time(23,59,59), timezone(timedelta(hours=8)))
    total = base + extra
    return dict(used=f'{used} GB', total=f'{total//1000} TB' if total % 1000 == 0 else f'{total} GB',
                used_bytes=used*10**9, total_bytes=total*10**9, due_date=due.isoformat(),
                expire=int(end.timestamp()), source='HostHatch API v1', scope=scope)


def read(credential, ip):
    slug, sid = (component(credential[k]) for k in ('project','id'))
    server = fetch(f'projects/{slug}/servers/{sid}/', credential['key'])
    if str(server['id']) != sid or not any(item['address'] == ip for item in server['network']['ipv4']):
        raise ValueError('Wrong server')
    return parse(server, credential['scope'])


def discover(key, ip, project=None):
    # The console URL can contain a different identifier. Run only during setup.
    projects = [project] if project else [p['slug'] for p in fetch('me/',key)['projects']]
    for slug in projects:
        page = 1
        while True:
            result = fetch(f'projects/{component(slug)}/servers/?page_size=100&page={page}', key)
            for server in result['results']:
                if server['ipv4_primary'] == ip:
                    return dict(project=slug, id=component(str(server['id'])), key=key, scope='server')
            if not result['next']:
                break
            page += 1
    raise ValueError('No matching primary IPv4')


def verify(credential, ip, baseline):
    values = read(credential, ip)
    for field in ('used_bytes', 'total_bytes', 'due_date', 'expire'):
        if values[field] != baseline[field]:
            raise ValueError('Console mismatch on ' + field)
    return values
