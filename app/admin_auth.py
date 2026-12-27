"""Local password verifier. Never install a shared default password."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile

PASSWORD = Path('/var/lib/ht-admin/password.json')


def digest(value, salt):
    return hashlib.scrypt(value.encode(), salt=bytes.fromhex(salt), n=32768,
                          r=8, p=1, maxmem=67108864).hex()


def verify(value):
    if not PASSWORD.exists() or not isinstance(value, str) or len(value) > 128:
        return False
    record = json.loads(PASSWORD.read_text())
    return hmac.compare_digest(record['hash'], digest(value, record['salt']))


def change(value, minimum=12):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= 128 or len(value) > 128:
        raise ValueError('Password length')
    salt = secrets.token_hex(16)
    record = dict(salt=salt, hash=digest(value, salt))
    PASSWORD.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=PASSWORD.parent) as tmp:
        target = Path(tmp)/'new'
        target.write_text(json.dumps(record))
        target.chmod(0o600)
        target.replace(PASSWORD)


if __name__ == '__main__':
    os.umask(0o077)
    if PASSWORD.exists():
        sys.exit('Already initialized')
    change(sys.stdin.readline().rstrip('\r\n'), minimum=6)
