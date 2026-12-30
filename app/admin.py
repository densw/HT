"""Panel-link administration over a private Unix socket."""
import ipaddress
import json
import os
from pathlib import Path
import re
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


def start_tail(method, key, reauthenticate):
    args = ['tailscale','up','--timeout=15m']
    if reauthenticate:
        args.append('--force-reauth')
    options = dict(stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if method == 'web' and not key:
        return subprocess.Popen(args,stdin=subprocess.DEVNULL,**options)
    if method != 'key' or not isinstance(key,str) or not re.fullmatch(r'tskey-auth-[A-Za-z0-9_-]{12,500}',key):
        raise Invalid('请粘贴完整的 Tailscale Auth Key，不能使用 HostHatch API Key。')
    # Tailscale supports file: auth keys. Pass a bounded value through an anonymous
    # pipe so that neither argv, environment variables nor files contain the key.
    reader, writer = os.pipe()
    with os.fdopen(reader,'rb') as source:
        with os.fdopen(writer,'wb') as target:
            target.write(key.encode('ascii'))
        return subprocess.Popen(args+['--auth-key=file:/dev/stdin'],stdin=source,**options)


class Admin:
    def __init__(self, site):
        self.site = site
        self.sessions = {}
        self.proc = None
        self.method = None
        self.deadline = 0
        self.next_check = None

    def expire(self):
        now = time.monotonic()
        self.sessions = {k:v for k,v in self.sessions.items() if v['until'] > now}
        if self.proc:
            self.proc.poll()

    def status(self, session):
        cred = saved()
        return dict(ip=self.site['public4'], subscription=subscription_links.describe(self.site),
                    billing_configured=CRED.exists(),tail_pending=self.site.get('tail_pending',False),
                    project=cred.get('project',''),
                    id=cred.get('id', self.site['server_id'] if CRED.exists() else ''),
                    billing_ip=cred.get('billing_ip', self.site['public4'] if CRED.exists() else ''),
                    remaining=int(session['until']-time.monotonic()))

    def finish_join(self):
        # Approval can finish after the browser is closed. Only follow an explicit
        # join request, and never change the binding of an already provisioned VPS.
        if self.next_check is None or time.monotonic() < self.next_check:
            return
        if self.proc.poll() is None:
            return
        self.next_check = None
        if time.monotonic() < self.deadline and self.proc.returncode == 0 and self.site.get('tail_pending'):
            try:
                result = self.tail('tail',{})
                if not result.get('error') and self.site.get('tail_pending'):
                    self.next_check = time.monotonic()+15
            except (OSError,ValueError,KeyError,subprocess.SubprocessError):
                self.next_check = time.monotonic()+15

    def tail(self, action, body):
        view, _ = tail_view(tail_status())
        view.pop('peers')
        pending = self.proc is not None and self.proc.poll() is None
        if action == 'reauth':
            if body.get('confirm') is not True:
                raise Invalid('请确认重新授权可能中断 Tailscale 连接。')
            if not pending:
                method = body.get('method','web')
                key = body.pop('key',None)
                self.proc = start_tail(method,key,not self.site.get('tail_pending'))
                self.method = method
                self.next_check = time.monotonic()+1
                self.deadline = self.next_check+1800
                pending = True
                view.pop('url',None)
        if self.method:
            view['method'] = self.method
        if self.method == 'key' or not pending:
            view.pop('url',None)
        if self.proc and not pending and self.proc.returncode:
            view['error'] = ('加入失败，请检查 Auth Key 是否有效、已过期或已使用，并检查设备审批。'
                             if self.method=='key' else '网页授权未完成，请重新登录并检查设备审批。')
        if (not pending and self.site.get('tail_pending') and view['state']=='Running'
                and view.get('tail4') and view.get('tail6') and not view.get('error')):
            from tail_enroll import enroll
            try:
                enroll(self.site,view)
                self.next_check = None
            except (OSError,ValueError,KeyError,subprocess.SubprocessError):
                self.next_check = None
                view['error'] = '已加入网络，但节点更新失败。请检查服务后点击检查连接重试。'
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
            result = subscription_links.rotate(self.site,body.get('version'))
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
        return self.headers.get('Origin') == subscription_links.origin(session.site)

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
            server.session.finish_join()
