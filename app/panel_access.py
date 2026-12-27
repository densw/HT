"""Provision one independent capability per server. Never log its value."""
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import subscription_links

KEY = Path('/var/lib/ht-admin/panel.key')
SITE = Path('/opt/clash-sub-api/site.json')


def provision():
    KEY.parent.mkdir(exist_ok=True, mode=0o700)
    if not KEY.exists():
        with KEY.open('x') as stream:
            stream.write(secrets.token_urlsafe(36))
    KEY.chmod(0o600)
    if len(KEY.read_text().strip()) != 48:
        raise ValueError('Invalid panel key')


def accepts(value):
    return (isinstance(value,str) and len(value)==48 and
            hmac.compare_digest(value.encode(),KEY.read_bytes().strip()))


def links():
    site = json.loads(SITE.read_text())
    return subscription_links.describe(site)['url'], subscription_links.origin(site)+'/panel/#token='+KEY.read_text().strip()


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:] == ['init']:
        provision()
    elif sys.argv[1:] == ['links']:
        print(*links(),sep='\n')
    else:
        sys.exit('Expected init or links')
