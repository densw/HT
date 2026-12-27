"""Share only session hashes and monotonic deadlines with the read-only panel."""
from hashlib import sha256
from http.cookies import SimpleCookie, CookieError
import json
import os
from pathlib import Path
import time

COOKIE = '__Host-ht_session'
INDEX = Path('/run/ht-admin/sessions.json')


def cookie_value(headers):
    try:
        return SimpleCookie(headers.get('Cookie', ''))[COOKIE].value
    except (CookieError, KeyError):
        return ''


def fingerprint(token):
    return sha256(token.encode()).hexdigest()


def publish(sessions):
    import grp
    tmp = INDEX.with_suffix('.new')
    tmp.write_text(json.dumps({fingerprint(k):v['until'] for k,v in sessions.items()}))
    os.chown(tmp, 0, grp.getgrnam('clashsub').gr_gid)
    tmp.chmod(0o640)
    tmp.replace(INDEX)


def valid(headers):
    token = cookie_value(headers)
    if not token:
        return False
    try:
        return json.loads(INDEX.read_text())[fingerprint(token)] > time.monotonic()
    except (OSError, KeyError, ValueError, TypeError):
        return False
