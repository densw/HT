"""Panel-link administration over a private Unix socket."""
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socketserver
import subprocess
import time

import panel_access
import web_session
import subscription_links
from hosthatch_migrate import CRED, SITE, activate
from hosthatch_api import read
from wizard import Handler, Invalid, servers, tail_status, tail_view


SESSION_SECONDS = 86400


def saved():
    if not CRED.exists():
        return {}
    raw = subprocess.check_output(['systemd-creds','decrypt',CRED,'-'],
                                  timeout=8, stderr=subprocess.DEVNULL).strip()
    return json.loads(raw) if raw.startswith(b'{') else {}


class Admin:
    def __init__(self, site):
        self.site = site
        self.sessions = {}
        self.proc = None

    def expire(self):
        now = time.monotonic()
        self.sessions = {k:v for k,v in self.sessions.items() if v['until'] > now}
        if self.proc:
            self.proc.poll()

    def status(self, session):
        cred = saved()
        return dict(ip=self.site['public4'], subscription=subscription_links.describe(self.site['public4']),
                    billing_configured=CRED.exists(),tail_pending=self.site.get('tail_pending',False),
                    project=cred.get('project',''),
                    id=cred.get('id', self.site['server_id'] if CRED.exists() else ''),
                    billing_ip=cred.get('billing_ip', self.site['public4'] if CRED.exists() else ''),
                    remaining=int(session['until']-time.monotonic()))

    def tail(self, action, body):
        view, _ = tail_view(tail_status())
        view.pop('peers')
        pending = self.proc is not None and self.proc.poll() is None
        if action == 'reauth':
            if body.get('confirm') is not True:
                raise Invalid('请确认重新授权可能中断 Tailscale 连接。')
            if not pending:
                args = ['tailscale','up','--timeout=15m']
                if not self.site.get('tail_pending'):
                    args.append('--force-reauth')
                self.proc = subprocess.Popen(args,
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
                pending = True
        if self.proc and not pending and self.proc.returncode:
            view['error'] = '授权未完成，请重新登录并检查设备审批状态。'
        if (not pending and self.site.get('tail_pending') and view['state']=='Running'
                and view.get('tail4') and view.get('tail6')):
            from tail_enroll import enroll
            enroll(self.site,view)
        view['pending'] = pending
        view['mismatch'] = view['state'] == 'Running' and any(
            view.get(k) != self.site[k] for k in ('tail4','tail6'))
        return view

    def dispatch(self, action, body, token, client):
        self.expire()
        if action == 'open':
            if not panel_access.accepts(body.get('key')):
                return 401, dict(error='面板链接无效。')
            token = secrets.token_urlsafe(32)
            self.sessions[token] = dict(until=time.monotonic()+SESSION_SECONDS)
            return 200, dict(token=token)
        if token not in self.sessions:
            return 401, dict(error='请重新打开面板专属链接。')
        session = self.sessions[token]
        if action == 'logout':
            del self.sessions[token]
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
                return 401, dict(error='请重新打开面板专属链接。')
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
        if code == 200 and action in ('open','logout'):
            session.sessions.pop(token, None)
            web_session.publish(session.sessions)
            value = data.pop('token', '')
            age = SESSION_SECONDS if value else 0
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
