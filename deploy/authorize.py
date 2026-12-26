"""Add explicitly selected same-owner devices to the dedicated forwarding account."""
from pathlib import Path
import json, ipaddress, os, re, subprocess, tempfile

def main():
    path = Path('/etc/hosthatch-nodes/authorized_keys')
    if not path.is_file() or path.is_symlink():
        raise SystemExit('仅适用于本项目新建的转发账户。')
    original = path.read_text().strip()
    match = re.fullmatch(r'(?:# Disabled: )?from="([^"]*)"(,restrict,port-forwarding ssh-ed25519 [^\n]+)', original)
    if not match:
        raise SystemExit('已有授权文件格式不同，未更改。')
    state = json.loads(subprocess.check_output(['tailscale','status','--json']))
    owner = state['Self']['UserID']
    peers = {}
    for peer in (state.get('Peer') or {}).values():
        if owner and owner == peer.get('UserID'):
            ips = [str(ipaddress.ip_address(ip)) for ip in peer['TailscaleIPs']]
            print(peer['HostName'], *ips)
            peers.update({ip: ips for ip in ips if ':' not in ip})
    selected = input('输入上方需要追加授权的设备 Tailscale IPv4：').strip()
    if selected not in peers:
        raise SystemExit('未找到同账户设备，未修改。')
    addresses = list(filter(None,match[1].split(','))) + peers[selected]
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as tmp:
        tmp.write('from="' + ','.join(dict.fromkeys(addresses)) + '"' + match[2] + '\n')
        os.fchown(tmp.fileno(),0,path.stat().st_gid)
        os.fchmod(tmp.fileno(),0o640)
    os.replace(tmp.name,path)
    print('已追加授权。仅允许 SSH 端口转发。')

if __name__ == '__main__':
    main()
