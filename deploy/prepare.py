import gzip, hashlib, json, os, subprocess, sys, ipaddress
from pathlib import Path
from generate import generate, output, ROOT
sys.path.insert(0,str(ROOT/'app'))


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
    return ips


def prepare():
    # Keep private listener keys ready, bound only to loopback until authorized.
    addresses = json.loads(Path('public.json').read_text())
    addresses.update(server_id='unconfigured',tail_pending=True,tail4='127.0.0.1',tail6='::1')
    Path('app/site.json').write_text(json.dumps(addresses))
    generate('generated',Path('binaries/mihomo'),addresses,[])
    output('binaries/mihomo','-t','-d',str(ROOT/'generated'),'-f',str(ROOT/'generated/reality.json'))


def preflight():
    ips = site()
    Path('public.json').write_text(json.dumps(ips))
    Path('public4').write_text(ips['public4'])
    Path('nginx.conf').write_text((ROOT/'templates/clash-sub-public.conf').read_text().replace('@PUBLIC4@',ips['public4']))
    Path('binaries').mkdir()
    binaries(Path('binaries'))


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1] == 'preflight':
        preflight()
    else:
        prepare()
