import json,sys,time,urllib.request as u,urllib.error,subprocess,yaml
from pathlib import Path
app=Path('/opt/clash-sub-api')
d=json.loads(Path('/var/lib/clash-sub-api/snapshot.json').read_text())
site=json.loads((app/'site.json').read_text())
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import subscription_links
origin=subscription_links.origin(site)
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
assert b'/setup/admin/open' in page and b'tailPanel' not in page and d['token'].encode() not in page
with get('/?token='+d['token'],False) as old:
    assert old.url == origin+'/' and b'/setup/admin/open' in old.read()
if (app/'setup.html').exists():
    with get('/setup/',False) as setup:
        assert setup.headers.get_content_type() == 'text/html'
        assert b'https://console.hosthatch.com/users/profile/' in setup.read()
if (app/'admin.py').exists():
    # Use a disposable value inside the same read-only filesystem view as ht-admin.
    pid = subprocess.check_output(['systemctl','show','ht-admin','-p','MainPID','--value'],text=True).strip()
    assert pid.isdigit() and int(pid)>1, 'Management service is not running'
    cmd = ['nsenter','--target',pid,'--mount','--','systemd-creds']
    probe = b'ht-billing-preflight'
    encrypted = subprocess.check_output(cmd+['encrypt','--name=hosthatch','-','-'],input=probe,timeout=15)
    assert subprocess.check_output(cmd+['decrypt','--name=hosthatch','-','-'],input=encrypted,timeout=15)==probe
    print('Verified billing credential encryption in ht-admin mount namespace')
    req=u.Request(origin+'/setup/admin/status',data=b'{}',headers={'Content-Type':'application/json','Origin':origin})
    try:
        u.urlopen(req,timeout=7)
        raise AssertionError('Admin authentication missing')
    except urllib.error.HTTPError as exc:
        assert exc.code == 401
with get('/subscription') as sub:
    assert sub.headers['profile-web-page-url']==origin+'/'
    cfg=sub.read()
assert cfg==get('/subscription',ua='Shadowrocket/2').read()
c=yaml.safe_load(cfg)
pending=site.get('tail_pending',False)
assert len(c['proxies'])==(12 if pending else 24) and len(c['rules'])==695
assert len(c['proxy-groups'])==(13 if pending else 14)
public = yaml.safe_load(get('/subscription?client=public').read())
tail = yaml.safe_load(get('/subscription?client=tail').read())
assert len(public['proxies']) == 12 and public['rules'] == c['rules']
legacy=yaml.safe_load(get('/subscription?client=legacy').read())
if pending:
    assert len(tail['proxies'])==12 and len(legacy['proxies'])==4
    assert all('Tailscale' not in str(x) for x in c['proxies'])
else:
    assert tail['proxies'][-1]['type'] == 'tailscale'
    assert sum(n.get('dialer-proxy') == 'Tailscale' for n in tail['proxies']) == 8
    base=yaml.safe_load(d['subscriptions'][d['inventory']['current']]['yaml'])
    assert base == legacy
    assert all(n in c['proxies'] for n in base['proxies']) and base['rules']==c['rules']
subprocess.run(['python3','deploy/listening.py'],check=True)
for path in ['/desktop/windows','/desktop/mac','/api/inventory','/api/subscription','/api/traffic','/api/diagnostics']:
    for auth in (True, False):
        try:get(path if auth else path+'?token='+d['token'],auth)
        except urllib.error.HTTPError as e:assert e.code==401
        else:raise AssertionError('Unexpected panel access')
try:get('/subscription',False)
except urllib.error.HTTPError as e:assert e.code==401
else:raise AssertionError('Missing subscription authentication')
if Path('/etc/credstore.encrypted/hosthatch').exists():
    assert 'total=' in sub.headers['subscription-userinfo']
else:
    assert not sub.headers.get('subscription-userinfo')
subprocess.run(['systemctl','is-active','clash-sub-api','hosthatch-meter.path','hosthatch-meter.timer','nginx'],check=True)
if Path('/etc/hosthatch-nodes/sshd_config').exists():
    subprocess.run(['systemctl','is-active','hh-reality.service','hh-hy@4.service','hh-hy@6.service',*([] if pending else ['hh-forward.service']),'hh-cert.timer','tailscaled'],check=True)
print(origin,'OK',len(c['proxies']),'nodes, 695 rules, billing state, access isolation')
