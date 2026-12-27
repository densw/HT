"""The snapshot is the authority for every subscription request."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile
from urllib.parse import quote

SNAPSHOT = Path('/var/lib/clash-sub-api/snapshot.json')


def version(token):
    return hashlib.sha256(token.encode()).hexdigest()


def describe(ip, token=None):
    if token is None:
        token = json.loads(SNAPSHOT.read_text())['token']
    return dict(version=version(token), url=f'https://{ip}:8443/subscription?token='+quote(token,safe=''))


def rotate(ip, expected):
    # The admin UnixStreamServer serializes all writes. Reject stale tabs and retries.
    previous = SNAPSHOT.stat()
    data = json.loads(SNAPSHOT.read_text())
    if expected != version(data['token']):
        return None
    data['token'] = secrets.token_urlsafe(36)
    result = describe(ip, data['token'])
    links = SNAPSHOT.with_name('links.txt')
    with tempfile.TemporaryDirectory(dir=SNAPSHOT.parent) as folder:
        tmp = Path(folder)/'snapshot'
        with tmp.open('w',encoding='utf8') as stream:
            json.dump(data, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == 'posix':
            os.chown(tmp, previous.st_uid, previous.st_gid)
        tmp.chmod(0o640)
        backup = Path(folder)/'old-links'
        if links.exists():
            os.link(links, backup)
            new = Path(folder)/'links'
            url = result['url']
            new.write_text('\n'.join([f'https://{ip}:8443/',url+'&client=public',
                                      url+'&client=tail',url,'']))
            new.chmod(0o600)
            new.replace(links)
        try:
            tmp.replace(SNAPSHOT)
        except OSError:
            if backup.exists():
                backup.replace(links)
            raise
    return result
