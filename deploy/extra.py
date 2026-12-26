"""Generate paired server and subscription entries once, on the target only."""
import base64
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import sys
import uuid

from generate import ROOT, output


def build(dest, core, site):
    dest = Path(dest).resolve()
    dest.mkdir(mode=0o700)
    cert, key = dest/'node.crt', dest/'node.key'
    host = 'ht-relay.invalid'
    output('openssl', 'req', '-x509', '-newkey', 'rsa:3072', '-nodes', '-days', '825',
           '-subj', '/CN='+host, '-addext', 'subjectAltName=DNS:'+host,
           '-keyout', key, '-out', cert)
    pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    secure = {'certificate': cert.read_text(), 'private-key': key.read_text()}
    peer = dict(sni=host, fingerprint=pin, **{'skip-cert-verify': False})
    cert.unlink()
    key.unlink()
    pair = output(core, 'generate', 'vless-mlkem768')
    dec, enc = re.findall(r'(?:decryption|encryption): "([^"]+)"', pair)
    dec = dec.replace('.600s.', '.0s.')
    enc = enc.replace('.0rtt.', '.1rtt.')
    assert '.0s.' in dec and '.1rtt.' in enc
    pw, tuicpw = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    tuicid, pqid = str(uuid.uuid4()), str(uuid.uuid4())
    ss = dict(password=base64.b64encode(secrets.token_bytes(32)).decode(),
              cipher='2022-blake3-aes-256-gcm')
    specs = [
        ('🛡️', 'AnyTLS', 10443, dict(type='anytls', users={'ht':pw}, **secure),
         dict(type='anytls', password=pw, **peer)),
        ('🚀', 'TUIC v5', 10444, dict(type='tuic', users={tuicid:tuicpw}, alpn=['h3'], **secure),
         dict(type='tuic', uuid=tuicid, password=tuicpw, alpn=['h3'], **peer,
              **{'congestion-controller':'bbr','udp-relay-mode':'native','reduce-rtt':False})),
        ('🧬', 'VLESS PQ', 10445, dict(type='vless', users=[dict(username='ht',uuid=pqid)], decryption=dec),
         dict(type='vless', uuid=pqid, network='tcp', tls=False, encryption=enc)),
        ('🌊', 'SS2022', 10446, dict(type='shadowsocks', udp=True, **ss), dict(type='ss', **ss)),
    ]
    nodes, listeners = [], []
    for icon, title, port, inbound, outbound in specs:
        for k in ['public4','public6','tail4','tail6']:
            if k.startswith('tail') and title == 'SS2022':
                continue
            addr = str(ipaddress.ip_address(site[k]))
            net = '公网' if k.startswith('public') else 'Tailscale'
            name = f'🇯🇵 {icon} 东京 · {title} · {net} IPv{k[-1]}'
            nodes.append(dict(name=name, server=addr, port=port, udp=True, **outbound))
            listeners.append(dict(name=f'ht-{port}-{k}', listen=addr, port=port, **inbound))
    rules = json.loads((ROOT/'templates/network.json').read_text(encoding='utf-8-sig'))['server']['rules']
    rules[:0] = ['IP-CIDR,' + site['public4'] + '/32,REJECT',
                 'IP-CIDR6,' + site['public6'] + '/128,REJECT']
    server = {'ipv6':True, 'log-level':'error', 'listeners':listeners, 'rules':rules}
    (dest/'server.json').write_text(json.dumps(server))
    (dest/'extra.json').write_text(json.dumps(nodes, ensure_ascii=False))
    for f in ('server.json','extra.json'):
        (dest/f).chmod(0o600)
    output(core, '-t', '-d', dest, '-f', dest/'server.json')
    return nodes


if __name__ == '__main__':
    os.umask(0o077)
    build('extra', sys.argv[1], json.loads((ROOT/'app/site.json').read_text()))
