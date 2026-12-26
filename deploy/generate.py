"""Build fresh server and client configurations from the same non-secret template."""
from pathlib import Path
import collections, datetime, hashlib, ipaddress, json, os, re, secrets, ssl, subprocess, sys, tempfile, uuid
import yaml

ROOT = Path(__file__).resolve().parents[1]
def output(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.PIPE).strip()

def generate(out, core, addresses, peers):
    out, core = Path(out).resolve(), Path(core).resolve()
    tpl=(ROOT/'templates/network.json').read_text(encoding='utf-8-sig')
    for key in ('public4','public6','tail4','tail6'):
        value=addresses[key]
        ip=ipaddress.ip_address(value)
        if ip.version!=int(key[-1]):raise ValueError('IP family mismatch')
        tpl=tpl.replace('@'+key.upper()+'@',str(ip))
    if re.search(r'@(TAIL|PUBLIC)[46]@',tpl):raise ValueError('Address missing')
    if any(not (ipaddress.ip_address(x) in ipaddress.ip_network('100.64.0.0/10') or
                             ipaddress.ip_address(x) in ipaddress.ip_network('fd7a:115c:a1e0::/48')) for x in peers):
        raise ValueError('Use exact Tailscale client addresses')
    out.mkdir(mode=0o700)
    template=json.loads(tpl)
    client,server=template['client'],template['server']
    for listener in server['listeners']:
        node,=[n for n in client['proxies'] if n['type']=='vless' and n['server']==listener['listen']]
        keys=output(str(core),'generate','reality-keypair')
        priv,pub=re.findall(r'(?im)^(?:private|public)key:\s*([a-zA-Z0-9_-]+)',keys)
        sid=secrets.token_hex(8)
        node.update(uuid=str(uuid.uuid4()),**{'reality-opts':{'public-key':pub,'short-id':sid}})
        listener['users']=[dict(username='hosthatch',uuid=node['uuid'],flow=node['flow'])]
        listener['reality-config'].update({'private-key':priv,'short-id':[sid]})
    (out/'reality.json').write_text(json.dumps(server))
    output('openssl','req','-x509','-newkey','rsa:3072','-nodes','-days','825',
           '-subj','/CN=tokyo-relay-01','-addext','subjectAltName=DNS:tokyo-relay-01',
           '-keyout',out/'server.key','-out',out/'server.crt')
    pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert((out/'server.crt').read_text())).hexdigest()
    pw=secrets.token_urlsafe(32)
    for version,addr in [('4','0.0.0.0:8443'),('6','[::]:8444')]:
        hy=dict(listen=addr,tls=dict(cert='/etc/hosthatch-nodes/server.crt',key='/etc/hosthatch-nodes/server.key'),
                auth=dict(type='password',password=pw))
        (out/('hy'+version+'.yaml')).write_text(yaml.safe_dump(hy))
    for name in ['host','client']:
        output('ssh-keygen','-q','-t','ed25519','-N','','-C','hosthatch','-f',out/name)
    (out/'authorized_keys').write_text(('' if peers else '# Disabled: ')+'from="'+','.join(peers)+'",restrict,port-forwarding '+(out/'client.pub').read_text())
    for x in client['proxies']:
        if x['type']=='hysteria2':x.update(password=pw,fingerprint=pin)
        if x['type']=='ssh':
            x.update(username='hh-forward',port=2222,**{'private-key':(out/'client').read_text(),
                     'host-key':[' '.join((out/'host.pub').read_text().split()[:2])]})
    (out/'client').unlink()
    (out/'sshd_config').write_text(f"""Port 2222
ListenAddress {addresses['tail4']}
ListenAddress {addresses['tail6']}
PidFile none
HostKey /etc/hosthatch-nodes/host
AuthorizedKeysFile /etc/hosthatch-nodes/authorized_keys
AllowUsers hh-forward
PermitRootLogin no
UsePAM yes
AuthenticationMethods publickey
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AllowTcpForwarding local
AllowStreamLocalForwarding no
AllowAgentForwarding no
PermitTTY no
X11Forwarding no
PermitUserRC no
MaxSessions 0
""")
    stamp=datetime.datetime.now(datetime.timezone.utc)
    uid='hosthatch'
    rules=client['rules']
    nodes=[dict(name=x['name'],type=x['type']) for x in client['proxies']]
    summary=dict(title='Hosthatch',proxy_node_count=len(nodes),config_entry_count=len(nodes),
                 group_count=len(client['proxy-groups']),rule_count=len(rules),snapshot_at=stamp.isoformat(),
                 protocol_counts=collections.Counter(x['type'] for x in nodes),expiry_timezone='Asia/Shanghai')
    profile=dict(yaml=yaml.safe_dump(client,allow_unicode=True,width=4096,sort_keys=False),summary=summary,
                 headers={'profile-title':'base64:SG9zdGhhdGNo','content-disposition':'attachment; filename="Hosthatch.yaml"',
                          'profile-update-interval':'1'})
    inventory=dict(mode='rule',current=uid,nodes=nodes,groups=client['proxy-groups'],rules=rules,
                   rule_types=collections.Counter(r.split(',')[0] for r in rules),
                   subscriptions=[dict(id=uid,name='Hosthatch',current=True,display_name='Hosthatch')],
                   presentation_updated_at=stamp.isoformat(),node_name_legend={})
    data=dict(snapshot_at=stamp.isoformat(),token=secrets.token_urlsafe(36),inventory=inventory,subscriptions={uid:profile})
    (out/'snapshot.json').write_text(json.dumps(data,ensure_ascii=False))
    for x in out.iterdir():x.chmod(0o600)

if __name__=='__main__':
    os.umask(0o077)
    generate(sys.argv[1],sys.argv[2],json.loads(Path('app/site.json').read_text()),sys.argv[3].split(','))
