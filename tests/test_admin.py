import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deploy'))
import admin
import panel_access
import remote_server


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.site = dict(public4='192.0.2.1',server_id='1',tail4='100.64.0.1',tail6='fd00::1')
        self.api = admin.Admin(self.site)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.snapshot = Path(folder.name)/'snapshot.json'
        self.snapshot.write_text(json.dumps(dict(token='old-test-token',subscriptions={})))
        snapshot = patch.object(admin.subscription_links,'SNAPSHOT',self.snapshot)
        snapshot.start()
        self.addCleanup(snapshot.stop)
        self.token = 'test'
        self.api.sessions[self.token] = dict(until=10**10)
        saved = patch.object(admin,'saved',return_value=dict(project='a',id='1',key='existing'))
        saved.start()
        self.addCleanup(saved.stop)

    def call(self, action, **body):
        return self.api.dispatch(action,body,self.token,'client')

    def test_rotate(self):
        old = self.call('status')[1]['subscription']
        links = self.snapshot.with_name('links.txt')
        links.write_text(old['url'])
        with self.assertRaises(admin.Invalid):
            self.call('rotate',version=old['version'])
        self.assertEqual(self.api.dispatch('rotate',{'confirm':True},'','client')[0],401)
        data = dict(inventory=dict(current='one'),token='old-test-token',
                    subscriptions=dict(one=dict(headers={},yaml='test')))
        self.snapshot.write_text(json.dumps(data))
        code, new = self.call('rotate',confirm=True,version=old['version'])
        self.assertEqual(code,200)
        self.assertNotEqual(new,old)
        self.assertEqual(self.call('rotate',confirm=True,version=old['version'])[0],409)
        self.assertEqual(self.call('status')[1]['subscription'],new)
        result = json.loads(self.snapshot.read_text())
        token = result.pop('token')
        data.pop('token')
        self.assertEqual(result,data)
        self.assertIn(token,links.read_text())
        self.assertNotIn('old-test-token',links.read_text())
        with (patch.object(remote_server,'DATA',self.snapshot),
              patch.object(remote_server,'TAIL_PENDING',False),
              patch.object(remote_server,'apply_meter'),
              patch.object(remote_server,'subscription_body',return_value='test')):
            handler = object.__new__(remote_server.Handler)
            handler.respond = lambda code,*args,**kwargs: code
            for mode in ('','&client=public','&client=tail','&client=legacy','&client=ipv4'):
                handler.headers = {}
                for link, expected in [(old,401),(new,200)]:
                    handler.path = link['url']+mode
                    self.assertEqual(handler.do_GET(),expected)
            handler.path = '/subscription'
            for value, expected in [('old-test-token',401),(token,200)]:
                handler.headers = {'Authorization':'Bearer '+value}
                self.assertEqual(handler.do_GET(),expected)

    def test_rotate_write_failure(self):
        original = self.call('status')[1]['subscription']
        links = self.snapshot.with_name('links.txt')
        links.write_text('original')
        replace = Path.replace

        def fail_snapshot(path, target):
            if target == self.snapshot:
                raise OSError('unavailable')
            return replace(path,target)

        with patch.object(Path,'replace',fail_snapshot), self.assertRaises(OSError):
            self.call('rotate',confirm=True,version=original['version'])
        self.assertEqual(links.read_text(),'original')
        self.assertEqual(self.call('status')[1]['subscription'],original)

    def test_direct_panel_link(self):
        key=self.snapshot.parent/'panel.key'
        site=self.snapshot.parent/'site.json'
        site.write_text(json.dumps(self.site))
        with patch.object(panel_access,'KEY',key), patch.object(panel_access,'SITE',site):
            panel_access.provision()
            subscription,panel=panel_access.links()
            self.assertIn('/panel/#token=',panel)
            self.assertNotIn(key.read_text(),subscription)
            self.assertEqual(self.call('open',key='old-test-token')[0],401)
            self.assertEqual(self.call('open',key='x'*48)[0],401)
            self.assertEqual(self.call('open')[0],401)
            panel_access.provision()
            self.assertEqual(panel_access.links(),(subscription,panel))
            self.token = self.call('open',key=panel.split('#token=')[1])[1]['token']
            self.assertEqual(self.call('status')[0],200)
            self.call('rotate',version=self.call('status')[1]['subscription']['version'],confirm=True)
            self.assertEqual(panel_access.links()[1],panel)
            self.assertNotEqual(panel_access.links()[0],subscription)
            self.call('logout')
            self.assertEqual(self.call('status')[0],401)
            self.assertEqual(self.call('login',password='test')[0],401)

    def test_expiry(self):
        self.api.sessions[self.token]['until']=0
        self.assertEqual(self.call('status')[0],401)

    def test_no_billing_or_tail_required(self):
        self.site.update(tail_pending=True,server_id='unconfigured')
        with patch.object(admin,'CRED',self.snapshot.parent/'missing'), patch.object(admin,'saved',return_value={}):
            info=self.call('status')[1]
            self.assertFalse(info['billing_configured'])
            self.assertEqual(info['id'],'')
            self.assertTrue(info['tail_pending'])
            self.assertIn('/subscription?',info['subscription']['url'])

    def test_preview_before_activation(self):
        target = dict(project='b',id='2')
        ip = '192.0.2.2'
        values = dict(used='1 GB',total='1 TB',due_date='2027-01-01')
        with patch.object(admin,'servers',return_value=[dict(target,ip=ip,match=False)]) as discover, \
             patch.object(admin,'read',return_value=values) as read, patch.object(admin,'activate') as activate:
            self.call('discover')
            discover.assert_called_with('existing',self.site['public4'],'1')
            self.call('discover',key='replacement')
            with self.assertRaises(admin.Invalid):
                self.call('save',**target)
            self.assertEqual(self.call('select',**target)[1],values)
            with self.assertRaises(admin.Invalid):
                self.call('save',project='c',id='2')
            activate.assert_not_called()
            self.call('save',**target)
            cred = dict(target,key='replacement',scope='server',billing_ip=ip)
            read.assert_called_with(cred,ip)
            activate.assert_called_once_with(cred,values)
            self.assertNotIn('replacement',json.dumps(self.api.sessions))
            self.assertEqual(self.site['public4'],'192.0.2.1')

    def test_tail_confirmation(self):
        state = dict(BackendState='Running',TailscaleIPs=['100.64.0.1','fd00::1'])
        with patch.object(admin,'tail_status',return_value=state),patch.object(admin.subprocess,'Popen') as up:
            self.assertFalse(self.call('tail')[1]['mismatch'])
            with self.assertRaises(admin.Invalid):
                self.call('reauth')
            up.assert_not_called()
            up.return_value.poll.return_value = None
            self.call('reauth',confirm=True)
            state.update(AuthURL='https://login.tailscale.com/a/test')
            self.assertEqual(self.call('reauth',confirm=True)[1]['url'],state['AuthURL'])
            up.assert_called_once()
            self.assertIn('--force-reauth',up.call_args.args[0])
            self.call('logout')
            self.assertEqual(self.call('tail')[0],401)

    def test_wrong_collector_target_restores_credentials(self):
        import hosthatch_migrate as migration

        def command(args, **kwargs):
            if args[0] == 'systemd-creds':
                args[-1].write_bytes(b'candidate')

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'credential'
            path.write_bytes(b'original')
            cred = dict(id='2',project='b',billing_ip='192.0.2.2')
            current = dict(source='api',billing_id='2',billing_project='b',billing_ip='192.0.2.1')
            with patch.object(migration,'CRED',path), patch.object(Path,'read_text',return_value=json.dumps(current)), \
                 patch.object(migration.subprocess,'run',side_effect=command) as run:
                with self.assertRaisesRegex(ValueError,'Activation failed'):
                    migration.activate(cred,dict(source='api'))
                self.assertEqual(path.read_bytes(),b'original')
                self.assertEqual(run.call_count,3)
