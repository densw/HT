from pathlib import Path
import json,re,sys,yaml,ipaddress

snap=json.loads(Path('/var/lib/clash-sub-api/snapshot.json').read_text())
current=Path('/opt/clash-sub-api/site.json')
sid=sys.argv[1] or (json.loads(current.read_text())['server_id'] if current.exists() else '')
assert re.fullmatch('[a-zA-Z0-9_-]+',sid), 'Supply --server-id'
nodes=yaml.safe_load(snap['subscriptions'][snap['inventory']['current']]['yaml'])['proxies']
site=dict(server_id=sid)
for node in nodes:
    if node['type']=='vless':
        addr=ipaddress.ip_address(node['server'])
        site[('tail' if 'Tailscale' in node['name'] else 'public')+str(addr.version)]=str(addr)
assert len(site)==5
if current.exists() and json.loads(current.read_text()).get('tail_pending'):
    site['tail_pending']=True
Path('app/site.json').write_text(json.dumps(site))
