"""Short-lived, SSH-authorized setup over a private nginx Unix socket."""
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socketserver
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT/'app'))
import admin_auth
import subscription_links
from hosthatch_api import component, fetch, read
from hosthatch_migrate import activate


class Invalid(ValueError):
    pass


def servers(key, ip, expected=None):
    found = []
    for project in fetch('me/', key)['projects']:
        slug = component(project['slug'])
        page = 1
        while True:
            data = fetch(f'projects/{slug}/servers/?page_size=100&page={page}', key)
            for server in data['results']:
                sid = component(str(server['id']))
                address = server.get('ipv4_primary')
                found.append(dict(project=slug, id=sid, ip=address or '',
                                  name=server.get('hostname') or sid,
                                  match=ip == address and (not expected or sid == expected)))
            if not data['next']:
                break
            page += 1
    if sum(s['match'] for s in found) > 1:
        raise Invalid('多个项目匹配到同一公网地址，请核对控制台中的主 IP 和服务器 ID。')
    return found


def tail_status():
    return json.loads(subprocess.check_output(['tailscale', 'status', '--json'],
                                            timeout=6, stderr=subprocess.DEVNULL))


def tail_view(status):
    info = status.get('Self') or {}
    result = dict(state=status['BackendState'], hostname=info.get('HostName',''), peers=[])
    url = status.get('AuthURL') or ''
    if re.fullmatch(r'https://login\.tailscale\.com/a/[A-Za-z0-9_-]+', url):
        result['url'] = url
    if result['state'] != 'Running':
        return result, {}
    for ip in status.get('TailscaleIPs') or info.get('TailscaleIPs') or []:
        result['tail'+str(ipaddress.ip_address(ip).version)] = ip
    peers = {}
    for peer in (status.get('Peer') or {}).values():
        if info.get('UserID') and info['UserID'] == peer.get('UserID'):
            addresses = [str(ipaddress.ip_address(ip)) for ip in peer.get('TailscaleIPs') or []]
            for addr in addresses:
                if ':' not in addr:
                    peers[addr] = addresses
                    result['peers'].append(dict(ip=addr, name=peer.get('HostName') or addr))
    return result, peers


class Session:
    def __init__(self, site, existing):
        self.site = site
        self.ip = site['public4']
        self.existing = existing
        self.token = secrets.token_urlsafe(32)
        self.deadline = time.monotonic()+1200
        self.proc = self.key = self.credential = None
        self.servers = []
        self.done = False
        self.allowed = 12

    def dispatch(self, action, body):
        if self.done or time.monotonic() >= self.deadline:
            raise Invalid('会话已结束，请重新从 SSH 启动。')
        if action == 'status':
            return dict(ip=self.ip, id=self.site.get('server_id'), existing=self.existing,
                        remaining=int(self.deadline-time.monotonic()))
        if action == 'discover':
            self.credential = self.key = None
            self.servers = []
            if self.allowed <= 0:
                raise Invalid('尝试次数过多，请稍后重启引导。')
            self.allowed -= 1
            key = body['key'].strip()
            self.servers = servers(key, self.ip, self.site.get('server_id'))
            self.key = key
            return dict(servers=self.servers)
        if action == 'select':
            self.credential = None
            if not any(s['match'] and (s['project'], s['id']) == (body['project'], body['id'])
                       for s in self.servers):
                raise Invalid('项目、服务器 ID 或公网 IPv4 与本机不匹配。')
            cred = dict(project=body['project'], id=body['id'], key=self.key, scope='server')
            values = read(cred, self.ip)
            self.credential = cred
            return {k:values[k] for k in ('used','total','due_date')}
        if not self.credential or action not in ('tail','start','finish'):
            raise Invalid('请先确认 VPS。')
        view, peers = tail_view(tail_status())
        if action == 'start' and view['state'] in ('Stopped','NeedsLogin','NoState'):
            if self.existing and view['state'] in ('NeedsLogin','NoState'):
                raise Invalid('已有 VPS 的登录已失效。请先在 SSH 中恢复原 Tailscale 账户，避免改变节点地址。')
            if self.proc is None or self.proc.poll() is not None:
                self.proc = subprocess.Popen(['tailscale','up','--timeout=15m'], stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if (view['state'] in ('Stopped','NeedsLogin','NoState') and 'url' not in view
                and self.proc is not None and self.proc.poll() is None):
            view['state'] = 'Starting'
        if action != 'finish':
            if self.existing:
                view.pop('url', None)
                view['peers'] = []
            return view
        if view['state'] != 'Running' or not all(view.get('tail'+v) for v in '46'):
            raise Invalid('请完成 Tailscale 授权并确认 VPS 已获得双栈地址。')
        selected = body.get('peers', [])
        if not isinstance(selected, list) or (self.existing and selected) or any(p not in peers for p in selected):
            raise Invalid('设备不再匹配，请刷新设备列表。')
        if self.existing and any(view[k] != self.site[k] for k in ('tail4','tail6')):
            raise Invalid('Tailscale 地址与当前订阅不同，已停止保存。请检查 VPS 登录的网络。')
        values = read(self.credential, self.ip)
        if time.monotonic() >= self.deadline:
            raise Invalid('会话过期，请重新启动引导。')
        password = body.get('password','')
        if not self.existing or password:
            if not isinstance(password,str) or not 12 <= len(password.strip()) <= len(password) <= 128:
                raise Invalid('管理员密码需为 12 至 128 个字符。')
        if self.existing:
            activate(self.credential, values)
        else:
            subprocess.run(['systemd-creds','encrypt','--name=hosthatch','-','meter.cred'],
                           input=json.dumps(self.credential).encode(), check=True)
            self.site.update(server_id=self.credential['id'],tail4=view['tail4'],tail6=view['tail6'])
            Path('app/site.json').write_text(json.dumps(self.site))
            Path('peers.json').write_text(json.dumps([ip for p in set(selected) for ip in peers[p]]))
        if password:
            admin_auth.change(password)
            if self.existing:
                subprocess.run(['systemctl','try-restart','ht-admin.service'],check=False)
        self.done = True
        return dict(ok=True)


def service_error(path, exc):
    action = path.rsplit('/', 1)[-1]
    if action in ('tail','reauth','start'):
        return '无法连接 Tailscale，请检查 tailscaled 服务状态。'
    if isinstance(exc, subprocess.CalledProcessError) and exc.cmd:
        if exc.cmd[0] == 'systemd-creds':
            return '账单密钥加密或解密失败，请检查服务器的 systemd 凭据存储。'
        if exc.cmd[0] == 'systemctl' and 'hosthatch-meter.service' in exc.cmd:
            return '账单采集服务启动失败，请检查 HostHatch 密钥权限和采集日志。'
    if action in ('discover','select','save','status','finish'):
        return '账单操作失败，请检查服务器到 HostHatch 的连接及本机凭据存储。'
    return '服务器暂时无法完成操作，请稍后重试。'


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self, code, data):
        raw = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def authorize(self, session):
        return (self.headers.get('Origin') == subscription_links.origin(session.site)
                and hmac.compare_digest(self.headers.get('Authorization','').encode(),
                                        ('Bearer '+session.token).encode()))

    def execute(self, session, body):
        return 200, session.dispatch(self.path.removeprefix('/setup/'),body)

    def do_POST(self):
        session = self.server.session
        if not self.authorize(session):
            return self.reply(403,dict(error='链接无效，请从 SSH 终端打开本次初始化链接。'))
        try:
            size = int(self.headers.get('Content-Length','0'))
            if self.headers.get_content_type() != 'application/json' or not 0 < size <= 8192:
                raise Invalid('请求格式错误。')
            body = json.loads(self.rfile.read(size))
            if not isinstance(body,dict):
                raise Invalid('请求格式错误。')
            code, data = self.execute(session,body)
        except Invalid as e:
            return self.reply(400,dict(error=str(e)))
        except HTTPError as e:
            reason = {401:'密钥无效或已到期。',403:'无权读取此项目。',429:'请求过多，请稍后重试。'}
            return self.reply(400,dict(error=reason.get(e.code,'HostHatch 请求失败。')))
        except (OSError,subprocess.SubprocessError) as exc:
            return self.reply(503,dict(error=service_error(self.path,exc)))
        except (KeyError,ValueError,TypeError,AttributeError):
            return self.reply(400,dict(error='请检查密钥、主 IP 和账单字段是否完整。'))
        self.reply(code,data)


def run(existing):
    import grp
    os.umask(0o077)
    site = json.loads(Path('/opt/clash-sub-api/site.json' if existing else 'public.json').read_text())
    session = Session(site,existing)
    path = Path('/run/ht-setup/wizard.sock')
    path.parent.mkdir(mode=0o755,exist_ok=True)
    path.parent.chmod(0o711)
    path.unlink(missing_ok=True)
    try:
        with socketserver.UnixStreamServer(str(path), Handler) as server:
            os.chown(path,0,grp.getgrnam('www-data').gr_gid)
            path.chmod(0o660)
            server.session,server.timeout = session,1
            with open('/dev/tty','w') as terminal:
                print('请保持 SSH 连接，在浏览器打开以下私密链接，20 分钟有效',file=terminal)
                print(subscription_links.origin(session.site)+'/setup/#'+session.token,file=terminal)
            while time.monotonic() < session.deadline and not session.done:
                server.handle_request()
            if not session.done:
                sys.exit('引导已过期。请重新运行安装命令。')
    finally:
        path.unlink(missing_ok=True)
        if session.proc and session.proc.poll() is None:
            session.proc.terminate()
            session.proc.wait(timeout=5)


if __name__ == '__main__':
    run(sys.argv[1] == 'existing')
