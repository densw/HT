"""Attach the first approved tailnet to a public-only install; never rotate node keys."""
from ipaddress import ip_address, ip_network
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

import yaml

SITE = Path('/opt/clash-sub-api/site.json')
STATE = Path('/var/lib/clash-sub-api')
NODES = Path('/etc/hosthatch-nodes')
EXTRA = Path('/etc/ht-extra/server.json')


def _addresses(view):
    bound = {}
    for key, block in [('tail4','100.64.0.0/10'), ('tail6','fd7a:115c:a1e0::/48')]:
        address = ip_address(view[key])
        if address not in ip_network(block) or '%' in str(address):
            raise ValueError('Invalid Tailscale address')
        bound[key] = str(address)
    return bound


def _updates(site, bound):
    # Only substitute address fields. Names, public endpoints, keys and tokens stay intact.
    mapping = {site[k]:bound[k] for k in bound}
    snapshot = STATE/'snapshot.json'
    state = json.loads(snapshot.read_text())
    profile = state['subscriptions'][state['inventory']['current']]
    config = yaml.safe_load(profile['yaml'])
    extra = STATE/'extra.json'
    nodes = json.loads(extra.read_text())
    for node in config['proxies'] + nodes:
        if node['server'] in mapping:
            node['server'] = mapping[node['server']]
    profile['yaml'] = yaml.safe_dump(config,allow_unicode=True,width=4096,sort_keys=False)
    changes = {}
    for path in (NODES/'reality.json', EXTRA):
        server = json.loads(path.read_text())
        for listener in server['listeners']:
            if listener['listen'] in mapping:
                listener['listen'] = mapping[listener['listen']]
        changes[path] = json.dumps(server).encode()
    ssh = NODES/'sshd_config'
    text = ssh.read_text()
    for old, new in mapping.items():
        text = text.replace('ListenAddress '+old+'\n', 'ListenAddress '+new+'\n')
    changes[ssh] = text.encode()
    changes[extra] = json.dumps(nodes).encode()
    changes[snapshot] = json.dumps(state).encode()
    changes[SITE] = json.dumps(dict(site,**bound,tail_pending=False)).encode()
    return changes


def _write(path, content):
    attrs = path.stat()
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        candidate = Path(folder)/'new'
        candidate.write_bytes(content)
        if os.name == 'posix':
            os.chown(candidate, attrs.st_uid, attrs.st_gid)
        candidate.chmod(stat.S_IMODE(attrs.st_mode))
        candidate.replace(path)


def _systemctl(*args, check=True):
    subprocess.run(['systemctl',*args],check=check,timeout=40,
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


def enroll(site, view):
    if not site.get('tail_pending') or view.get('state') != 'Running':
        return False
    if not (view.get('tail4') and view.get('tail6')):
        return False
    bound = _addresses(view)
    if (site['tail4'],site['tail6']) != ('127.0.0.1','::1') or json.loads(SITE.read_text()) != site:
        raise ValueError('Site changed during enrollment')
    changes = _updates(site,bound)
    original = {path:path.read_bytes() for path in changes}
    services = ('hh-reality.service','ht-extra.service','clash-sub-api.service')
    try:
        for path, content in changes.items():
            _write(path,content)
        _systemctl('start','hh-forward.service')
        _systemctl('restart',*services)
        _systemctl('is-active','hh-forward.service',*services)
    except (OSError,subprocess.SubprocessError):
        for path, content in original.items():
            _write(path,content)
        _systemctl('stop','hh-forward.service',check=False)
        _systemctl('restart',*services,check=False)
        raise
    site.update(bound,tail_pending=False)
    return True
