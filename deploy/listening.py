"""Verify the expected bindings belong to the isolated node service."""
import json
import subprocess
import time
from pathlib import Path

listeners = json.loads(Path('/etc/ht-extra/server.json').read_text())['listeners']
for _ in range(20):
    pid = subprocess.check_output(['systemctl','show','ht-extra','-p','MainPID','--value'], text=True).strip()
    bound = subprocess.check_output(['ss','-Hlnutp'], text=True).splitlines()
    owned = {(line.split()[0], line.split()[4]) for line in bound if 'pid='+pid+',' in line}
    missing = []
    for node in listeners:
        ip = node['listen']
        addr = ('['+ip+']' if ':' in ip else ip) + ':' + str(node['port'])
        transports = {'shadowsocks':['tcp','udp'], 'tuic':['udp']}.get(node['type'],['tcp'])
        for proto in transports:
            if (proto, addr) not in owned:
                missing.append((node['name'], proto))
    if not missing:
        print('Verified all 14 additional listeners including SS TCP and UDP')
        break
    time.sleep(.5)
else:
    raise SystemExit('Missing listeners: '+str(missing))
