import gzip, hashlib, json, os, subprocess, sys, ipaddress, getpass
from pathlib import Path
from generate import generate, output, ROOT
sys.path.insert(0,str(ROOT/'app'))
from hosthatch_traffic import get_traffic
from hosthatch_collect import amount

BIN = {
    'mihomo': (
        'https://github.com/MetaCubeX/mihomo/releases/download/v1.19.33/mihomo-linux-amd64-compatible-v1.19.33.gz',
        '386508bfb1c72c43b6a0eda73708ecdce82546581b0ebcb16366c53757c622b6'),
    'hysteria': (
        'https://github.com/HyNetworks/hysteria/releases/download/app/v2.13.0/hysteria-linux-amd64',
        '907ba8c9693edb104b20582681fb7dc15639d5b64a9cbb616a7b539190a86691'),
}


def binaries(dest):
    for name, (url, digest) in BIN.items():
        print("Downloading", name, flush=True)
        blob = subprocess.check_output(['curl', '-fsSL', '--proto', '=https', '--retry', '3',
                                        '--connect-timeout', '15', '--max-time', '180', url])
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError('Runtime checksum mismatch: ' + name)
        path = dest / name
        path.write_bytes(gzip.decompress(blob) if url.endswith('.gz') else blob)
        path.chmod(0o755)


def site():
    ips={}
    for v,target in [('4','1.1.1.1'),('6','2606:4700:4700::1111')]:
        ip=ipaddress.ip_address(json.loads(output('ip','-j','-'+v,'route','get',target))[0]['prefsrc'])
        if not ip.is_global:raise ValueError('A directly attached public IPv'+v+' address is required')
        ips['public'+v]=str(ip)
        ips['tail'+v]=output('tailscale','ip','-'+v)
    return ips

def prepare(sid):
    addresses=site()
    print('Server addresses:',addresses)
    status=json.loads(output('tailscale','status','--json'))
    same=[n for n in (status.get('Peer') or {}).values() if n.get('UserID')==status['Self'].get('UserID')]
    for n in same:print(n['HostName'],*n['TailscaleIPs'])
    choices = {ip: n['TailscaleIPs'] for n in same for ip in n['TailscaleIPs'] if ':' not in ip}
    peers = []
    while choices:
        ids = input('SSH 转发白名单，填本账户设备的 Tailscale IPv4，逗号分隔，回车跳过授权：').strip()
        if not ids:
            break
        selected = [i.strip() for i in ids.split(',')]
        if all(i in choices for i in selected):
            peers = [ip for i in selected for ip in choices[i]]
            break
        print('请输入上方列出的 IPv4。')
    if not peers:
        print('未授权 SSH 转发。公网节点可直接使用。')
    cookie=getpass.getpass('HostHatch console Cookie (input hidden): ').strip()
    if not cookie:raise ValueError('Cookie required')
    try:
        info=get_traffic(sid,cookie=cookie,timeout=20)
        if amount(info['total'])<=0:raise ValueError()
        amount(info['used'])
    except Exception:
        raise SystemExit('Failed to verify HostHatch session or server ID. No session stored.')
    print('HostHatch:',info['used'],info['total'],info['due_date'])
    subprocess.run(['systemd-creds','encrypt','--name=hosthatch','-','meter.cred'],input=cookie.encode(),check=True)
    addresses['server_id']=sid
    Path('app/site.json').write_text(json.dumps(addresses))
    Path('binaries').mkdir()
    binaries(Path('binaries'))
    generate('generated',Path('binaries/mihomo'),addresses,peers)
    output('binaries/mihomo','-t','-d',str(ROOT/'generated'),'-f',str(ROOT/'generated/reality.json'))
    Path('nginx.conf').write_text((ROOT/'templates/clash-sub-public.conf').read_text().replace('@PUBLIC4@',addresses['public4']))
    Path('public4').write_text(addresses['public4'])

if __name__=='__main__':
    os.umask(0o077)
    prepare(sys.argv[1])
