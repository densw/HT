import json,sys,time,urllib.request as u,urllib.error,subprocess,yaml
from pathlib import Path
app=Path('/opt/clash-sub-api')
d=json.loads(Path('/var/lib/clash-sub-api/snapshot.json').read_text())
site=json.loads((app/'site.json').read_text())
origin='https://'+site['public4']+':8443'
def get(path,auth=True,ua='Clash-Verge'):
    headers={'User-Agent':ua}
    if auth:headers['Authorization']='Bearer '+d['token']
    return u.urlopen(u.Request(origin+path,headers=headers),timeout=7)
for attempt in range(8):
    try:
        page=get('/').read()
        break
    except OSError:
        if attempt==7:raise
        time.sleep(1)
assert b'tailPanel' in page and site['tail4'].encode() in page
if (app/'setup.html').exists():
    with get('/setup/',False) as setup:
        assert setup.headers.get_content_type() == 'text/html'
        assert b'https://console.hosthatch.com/users/profile/' in setup.read()
if (app/'admin.py').exists():
    req=u.Request(origin+'/setup/admin/status',data=b'{}',headers={'Content-Type':'application/json','Origin':origin})
    try:
        u.urlopen(req,timeout=7)
        raise AssertionError('Admin authentication missing')
    except urllib.error.HTTPError as exc:
        assert exc.code == 401
cfg=get('/subscription').read()
assert cfg==get('/subscription',ua='Shadowrocket/2').read()
c=yaml.safe_load(cfg)
assert len(c['proxies'])==24 and len(c['rules'])==695 and len(c['proxy-groups'])==14
public = yaml.safe_load(get('/subscription?client=public').read())
tail = yaml.safe_load(get('/subscription?client=tail').read())
assert len(public['proxies']) == 12 and public['rules'] == c['rules']
assert tail['proxies'][-1]['type'] == 'tailscale'
assert sum(n.get('dialer-proxy') == 'Tailscale' for n in tail['proxies']) == 8
base=yaml.safe_load(d['subscriptions'][d['inventory']['current']]['yaml'])
assert base == yaml.safe_load(get('/subscription?client=legacy').read())
assert all(n in c['proxies'] for n in base['proxies']) and base['rules']==c['rules']
assert len(json.load(get('/api/diagnostics'))['listeners'])==7
subprocess.run(['python3','deploy/listening.py'],check=True)
for path in ['/desktop/windows','/desktop/mac']:
    assert site['tail4'].encode() in get(path).read()
    try:get(path,False)
    except urllib.error.HTTPError as e:assert e.code==401
    else:raise AssertionError('Missing authentication')
assert len(json.load(get('/api/inventory'))['nodes'])==24
assert json.load(get('/api/subscription'))['usage']['total']>0
subprocess.run(['systemctl','is-active','clash-sub-api','hosthatch-meter.path','hosthatch-meter.timer','nginx'],check=True)
if Path('/etc/hosthatch-nodes/sshd_config').exists():
    subprocess.run(['systemctl','is-active','hh-reality.service','hh-hy@4.service','hh-hy@6.service','hh-forward.service','hh-cert.timer','tailscaled'],check=True)
print(origin,'OK: 24 nodes, 14 groups, 695 rules, billing, desktop downloads, authentication')
