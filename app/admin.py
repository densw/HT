"""Password-authorized management, independent of the temporary installer."""
from collections import deque
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socketserver
import subprocess
import time

import admin_auth
import web_session
import subscription_links
from hosthatch_migrate import CRED, SITE, activate
from hosthatch_api import read
from wizard import Handler, Invalid, servers, tail_status, tail_view


def saved():
    raw = subprocess.check_output(['systemd-creds','decrypt',CRED,'-'],
                                  timeout=8, stderr=subprocess.DEVNULL).strip()
    return json.loads(raw) if raw.startswith(b'{') else {}


class Admin:
    def __init__(self, site):
        self.site = site
        self.sessions = {}
        self.attempts = deque()
        self.proc = None

    def expire(self):
        now = time.monotonic()
        self.sessions = {k:v for k,v in self.sessions.items() if v['until'] > now}
        while self.attempts and self.attempts[0][0] <= now-600:
            self.attempts.popleft()
        if self.proc:
            self.proc.poll()

    def authenticate(self, client, password):
        self.expire()
        if sum(ip == client for _,ip in self.attempts) >= 5 or len(self.attempts) >= 20:
            return 429, dict(error='密码尝试过多，请在 10 分钟后重试。')
        if not admin_auth.verify(password):
            self.attempts.append((time.monotonic(), client))
            return 401, dict(error='管理员密码错误或尚未设置。')
        return 200, {}

    def status(self, session):
        cred = saved()
        return dict(ip=self.site['public4'], subscription=subscription_links.describe(self.site['public4']),
                    project=cred.get('project',''),
                    id=cred.get('id', self.site['server_id']),
                    billing_ip=cred.get('billing_ip', self.site['public4']),
                    remaining=int(session['until']-time.monotonic()))

    def tail(self, action, body):
        view, _ = tail_view(tail_status())
        view.pop('peers')
        pending = self.proc is not None and self.proc.poll() is None
        if action == 'reauth':
            if body.get('confirm') is not True:
                raise Invalid('请确认重新授权可能中断 Tailscale 连接。')
            if not pending:
                self.proc = subprocess.Popen(['tailscale','up','--force-reauth','--timeout=15m'],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
                pending = True
        if self.proc and not pending and self.proc.returncode:
            view['error'] = '授权未完成，请重新登录并检查设备审批状态。'
        view['pending'] = pending
        view['mismatch'] = view['state'] == 'Running' and any(
            view.get(k) != self.site[k] for k in ('tail4','tail6'))
        return view

    def dispatch(self, action, body, token, client):
        self.expire()
        if action == 'login':
            code, message = self.authenticate(client, body.get('password'))
            if code != 200:
                return code, message
            token = secrets.token_urlsafe(32)
            session = dict(until=time.monotonic()+1200)
            result = self.status(session)
            self.sessions[token] = session
            return 200, dict(result, token=token)
        if token not in self.sessions:
            return 401, dict(error='请重新登录。')
        session = self.sessions[token]
        if action == 'logout':
            del self.sessions[token]
            return 200, {}
        if action == 'password':
            code, message = self.authenticate(client, body.get('current'))
            if code != 200:
                return code, message
            try:
                admin_auth.change(body.get('password'))
            except ValueError:
                raise Invalid('新密码需为 12 至 128 个字符。')
            self.sessions.clear()
            return 200, {}
        if action == 'rotate':
            if body.get('confirm') is not True:
                raise Invalid('请确认重置订阅 Token。')
            result = subscription_links.rotate(self.site['public4'],body.get('version'))
            if result is None:
                return 409, dict(error='订阅地址已变化，请刷新后复制最新地址。')
            return 200, result
        if action == 'status':
            return 200, self.status(session)
        if action in ('tail','reauth'):
            return 200, self.tail(action, body)
        if action == 'discover':
            session.pop('preview', None)
            session.pop('choices', None)
            cred = saved()
            key = body.get('key','').strip() or cred.get('key')
            if not key:
                raise Invalid('请先粘贴 HostHatch API Key。')
            items = servers(key, cred.get('billing_ip', self.site['public4']), cred.get('id'))
            for item in items:
                if cred.get('project') and item['project'] != cred['project']:
                    item['match'] = False
            session.update(key=key, choices=items)
            return 200, dict(servers=items)
        if action in ('select','save'):
            target = next((s for s in session.get('choices',[]) if s['ip'] and
                           (s['project'],s['id']) == (body['project'],body['id'])), None)
            if not target:
                raise Invalid('请重新获取服务器列表。')
            ip = str(ipaddress.IPv4Address(target['ip']))
            cred = dict(project=target['project'], id=target['id'], key=session['key'],
                        scope='server', billing_ip=ip)
            preview = session.pop('preview', None)
            if action == 'save' and preview != cred:
                raise Invalid('请先预览并确认目标服务器。')
            values = read(cred, ip)
            if action == 'select':
                session['preview'] = cred
                return 200, {k:values[k] for k in ('used','total','due_date')}
            if time.monotonic() >= session['until']:
                return 401, dict(error='请重新登录。')
            activate(cred, values)
            for other in self.sessions.values():
                for k in ('key','preview','choices'):
                    other.pop(k,None)
            return 200, self.status(session)
        raise Invalid('未知操作。')


class AdminHandler(Handler):
    def authorize(self, session):
        return self.headers.get('Origin') == 'https://'+session.site['public4']+':8443'

    def execute(self, session, body):
        action = self.path.removeprefix('/setup/admin/')
        token = web_session.cookie_value(self.headers)
        code, data = session.dispatch(action, body, token, self.headers.get('X-Real-IP',''))
        if code == 200 and action in ('login','logout','password'):
            session.sessions.pop(token, None)
            web_session.publish(session.sessions)
            value = data.pop('token', '')
            age = 1200 if value else 0
            self.cookie = (f'{web_session.COOKIE}={value}; Path=/; Secure; HttpOnly; '
                           f'SameSite=Strict; Max-Age={age}')
        return code, data

    def end_headers(self):
        if hasattr(self,'cookie'):
            self.send_header('Set-Cookie',self.cookie)
        super().end_headers()


if __name__ == '__main__':
    import grp
    os.umask(0o077)
    path = Path('/run/ht-admin/admin.sock')
    path.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(path), AdminHandler) as server:
        os.chown(path,0,grp.getgrnam('www-data').gr_gid)
        path.chmod(0o660)
        server.session = Admin(json.loads(SITE.read_text()))
        web_session.publish({})
        server.timeout = 2
        while True:
            server.handle_request()
            server.session.expire()
