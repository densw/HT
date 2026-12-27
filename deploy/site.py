from pathlib import Path
import json,re,sys,yaml,ipaddress

snap=json.loads(Path('/var/lib/clash-sub-api/snapshot.json').read_text())
current=Path('/opt/clash-sub-api/site.json')
previous=json.loads(current.read_text()) if current.exists() else {}
sid=sys.argv[1] or previous.get('server_id','')
assert re.fullmatch('[a-zA-Z0-9_-]+',sid), 'Supply --server-id'
nodes=yaml.safe_load(snap['subscriptions'][snap['inventory']['current']]['yaml'])['proxies']
site=dict(server_id=sid)
for node in nodes:
    if node['type']=='vless':
        addr=ipaddress.ip_address(node['server'])
        site[('tail' if 'Tailscale' in node['name'] else 'public')+str(addr.version)]=str(addr)
assert len(site)==5
if 'panel_port' in previous:
    site['panel_port']=previous['panel_port']
if previous.get('tail_pending'):
    site['tail_pending']=True
Path('app/site.json').write_text(json.dumps(site))
