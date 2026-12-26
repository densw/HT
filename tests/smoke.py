"""Bootstrap verification. Creates throwaway credentials, starts no services."""
import json,os,sys,tempfile,subprocess
from pathlib import Path
import yaml
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deploy'))
from prepare import binaries,generate
os.umask(0o077)
with tempfile.TemporaryDirectory() as tmp:
    tmp=Path(tmp)
    binaries(tmp)
    out=tmp/'generated'
    addresses=dict(server_id='example',public4='192.0.2.15',public6='2001:db8::1',tail4='100.64.0.2',tail6='fd7a:115c:a1e0::2')
    generate(out,tmp/'mihomo',addresses,['100.65.1.2','fd7a:115c:a1e0::3'])
    d=json.loads((out/'snapshot.json').read_text())
    profile=d['subscriptions']['hosthatch']
    c=yaml.safe_load(profile['yaml'])
    assert len(c['proxies'])==10 and len(c['rules'])==695
    assert all(x['server'] in addresses.values() for x in c['proxies'])
    assert all(x.get('dialer-proxy') in [p['name'] for p in c['proxies']] for x in c['proxies'] if x.get('dialer-proxy'))
    for x in c['proxies']:
        if x['type']=='hysteria2':
            assert x['password']==yaml.safe_load((out/'hy4.yaml').read_text())['auth']['password']
        if x['type']=='ssh':
            assert x['private-key'].startswith('-----BEGIN OPENSSH') and x['port']==2222
    subprocess.run([tmp/'mihomo','-t','-d',out,'-f',out/'reality.json'],check=True)
    (out/'client.yml').write_text(yaml.safe_dump({'proxies':c['proxies'],'proxy-groups':c['proxy-groups'],'rules':['MATCH,Proxy']}))
    subprocess.run([tmp/'mihomo','-t','-d',out,'-f',out/'client.yml'],check=True)
    import remote_server as api
    api.PUBLIC4, api.PUBLIC6 = addresses['public4'], addresses['public6']
    assert api.client_type({'client':['public']},'Clash-Verge') == 'public'
    public = yaml.safe_load(api.subscription_body(profile['yaml'],'public'))
    assert len(public['proxies']) == 4 and public['rules'] == c['rules']
    assert all('Tailscale' not in str(g) for g in public['proxy-groups'])
    assert 'PRIVATE KEY' not in str(public)
    api.TAIL4, api.TAIL6 = addresses['tail4'], addresses['tail6']
    assert api.client_type({'client':['tail']},'Clash-Verge') == 'tail'
    tail = yaml.safe_load(api.subscription_body(profile['yaml'],'tail'))
    assert tail['proxies'][-1]['type'] == 'tailscale' and 'auth-key' not in tail['proxies'][-1]
    assert sum(p.get('dialer-proxy') == 'Tailscale' for p in tail['proxies']) == 4
    tail['rules'] = ['MATCH,Proxy']
    (out/'tail.yml').write_text(yaml.safe_dump(tail))
    subprocess.run([tmp/'mihomo','-t','-d',out,'-f',out/'tail.yml'],check=True)
    from extra import build
    from profiles import expand
    extra = build(tmp/'extra', tmp/'mihomo', addresses)
    full = expand(d, extra)['subscriptions']['hosthatch']['yaml']
    for variant, count in [('public',12),('tail',25),('clash',24),('shadowrocket',24),('legacy',10)]:
        view = yaml.safe_load(api.subscription_body(full,variant))
        assert len(view['proxies']) == count and view['rules'] == c['rules']
        view['rules'] = ['MATCH,Proxy']  # Standalone test has no GeoIP database.
        file = out/(variant+'.yaml')
        file.write_text(yaml.safe_dump(view,allow_unicode=True))
        subprocess.run([tmp/'mihomo','-t','-d',out,'-f',file],check=True,stdout=subprocess.DEVNULL)
        print(variant, count, 'OK')
    generate(tmp/'empty',tmp/'mihomo',addresses,[])
    assert (tmp/'empty/authorized_keys').read_text().startswith('# Disabled: ')
    subprocess.run([tmp/'hysteria','version'],check=True,stdout=subprocess.DEVNULL)
    print('Verified Linux runtime hashes, fresh server and client configuration')
