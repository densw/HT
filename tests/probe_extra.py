"""Optional one-off real HTTPS tests on the installed VPS, with private loopback control."""
import concurrent.futures
import json
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
from urllib.parse import quote
import urllib.request as request


def main():
    nodes = json.loads(Path('/var/lib/clash-sub-api/extra.json').read_text())
    with tempfile.TemporaryDirectory() as work, socket.socket() as s:
        s.bind(('127.0.0.1',0))
        addr = '127.0.0.1:'+str(s.getsockname()[1])
        s.close()
        secret = secrets.token_urlsafe(32)
        cfg = Path(work)/'probe.json'
        cfg.write_text(json.dumps({'external-controller':addr,'secret':secret,'proxies':nodes,
                                   'rules':['MATCH,REJECT'],'ipv6':True,'log-level':'error'},ensure_ascii=False))
        def test(node):
            path = '/proxies/'+quote(node['name'],safe='')+'/delay?timeout=7000&url='
            for url in ['https://www.gstatic.com/generate_204','https://cp.cloudflare.com/generate_204']:
                req=request.Request('http://'+addr+path+quote(url,safe=''),headers={'Authorization':'Bearer '+secret})
                try:
                    with request.urlopen(req,timeout=9) as resp:
                        if json.load(resp)['delay'] >= 0:
                            return True
                except (OSError,ValueError,KeyError):
                    continue
            return False

        proc = subprocess.Popen(['/opt/ht-extra/mihomo','-d',work,'-f',cfg],stdout=subprocess.DEVNULL)
        try:
            time.sleep(1)
            if proc.poll() is not None:
                raise SystemExit('Probe configuration failed')
            with concurrent.futures.ThreadPoolExecutor(5) as pool:
                results = list(pool.map(test,nodes))
            for node,ok in zip(nodes,results):
                print(node['name'], 'OK' if ok else 'FAILED')
            if not all(results):
                raise SystemExit(1)
        finally:
            proc.terminate()
            proc.wait(timeout=8)


if __name__ == '__main__':
    main()
