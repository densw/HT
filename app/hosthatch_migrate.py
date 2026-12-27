"""Verify a read-only API credential against a fresh console reading before activation."""
import getpass
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.error import HTTPError

from hosthatch_api import discover, read, verify
from hosthatch_collect import amount
from hosthatch_traffic import get_traffic

CRED = Path('/etc/credstore.encrypted/hosthatch')
SITE = Path('/opt/clash-sub-api/site.json')
USAGE = Path('/var/lib/hosthatch-meter/usage.json')


def migrate(key):
    os.umask(0o077)
    site = json.loads(SITE.read_text())
    ip = site['public4']
    old = subprocess.check_output(['systemd-creds','decrypt',CRED,'-']).decode().strip() if CRED.exists() else None
    if old is None:
        cred = discover(key, ip)
        values = read(cred, ip)
    elif old.startswith('{'):
        cred = dict(json.loads(old), key=key)
        values = read(cred, cred.get('billing_ip',ip))
    else:
        cred = discover(key, ip)
        baseline = get_traffic(site['server_id'], cookie=old, timeout=20)
        print('Console', baseline['used'], baseline['total'], baseline['due_date'], flush=True)
        baseline.update(used_bytes=amount(baseline['used']), total_bytes=amount(baseline['total']))
        values = verify(cred, ip, baseline)
    print('API', values['used'], values['total'], values['due_date'], flush=True)
    activate(cred, values)


def activate(cred, values):
    with tempfile.TemporaryDirectory(dir=CRED.parent) as tmp:
        new = Path(tmp)/'candidate'
        subprocess.run(['systemd-creds','encrypt','--name=hosthatch','-',new],
                       input=json.dumps(cred).encode(),check=True)
        new.chmod(0o600)
        rollback = Path(tmp)/'previous'
        if CRED.exists():
            os.link(CRED, rollback)
        else:
            # A first binding must be verified against a fresh reading.
            USAGE.unlink(missing_ok=True)
        new.replace(CRED)
        try:
            subprocess.run(['systemctl','restart','hosthatch-meter.service'],check=True)
            current = json.loads(USAGE.read_text())
            if (not current.get('success_at') or current.get('error') or current.get('source') != values['source']
                    or current.get('billing_id') != cred['id']
                    or current.get('billing_project') != cred['project']
                    or ('billing_ip' in cred and current.get('billing_ip') != cred['billing_ip'])):
                raise ValueError('Activation failed')
        except BaseException:
            if rollback.exists():
                rollback.replace(CRED)
                subprocess.run(['systemctl','restart','hosthatch-meter.service'],check=False)
            else:
                CRED.unlink(missing_ok=True)
                USAGE.unlink(missing_ok=True)
            raise
    print('API collection active')


if __name__ == '__main__':
    try:
        secret = getpass.getpass('Expiring read-only HostHatch API key: ') if sys.stdin.isatty() else sys.stdin.readline()
        migrate(secret.strip())
    except Exception as exc:
        reason = f'HTTP {exc.code}' if isinstance(exc, HTTPError) else type(exc).__name__
        if isinstance(exc, ValueError) and str(exc).startswith('Console mismatch on '):
            reason = str(exc)
        sys.exit('Migration stopped: ' + reason)
