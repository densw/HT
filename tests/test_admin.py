import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deploy'))
import admin
import admin_auth


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.site = dict(public4='192.0.2.1',server_id='1',tail4='100.64.0.1',tail6='fd00::1')
        self.api = admin.Admin(self.site)
        self.token = 'test'
        self.api.sessions[self.token] = dict(until=10**10)
        saved = patch.object(admin,'saved',return_value=dict(project='a',id='1',key='existing'))
        saved.start()
        self.addCleanup(saved.stop)

    def call(self, action, **body):
        return self.api.dispatch(action,body,self.token,'client')

    def test_password(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(admin_auth,'PASSWORD',Path(tmp)/'hash'):
            value = 'private-test-value'
            self.assertFalse(admin_auth.verify(value))
            admin_auth.change(value)
            self.assertNotIn(value,admin_auth.PASSWORD.read_text())
            self.assertEqual(self.call('login',password='incorrect')[0],401)
            self.token = self.call('login',password=value)[1]['token']
            self.assertEqual(self.call('status')[0],200)
            self.assertEqual(self.call('password',current=value,password=value+'x')[0],200)
            self.assertFalse(self.api.sessions)
            self.assertEqual(self.call('tail')[0],401)
            self.assertTrue(admin_auth.verify(value+'x'))

    def test_limits(self):
        with patch.object(admin_auth,'verify',return_value=False):
            for _ in range(5):
                self.assertEqual(self.call('login')[0],401)
            self.assertEqual(self.call('login')[0],429)
        self.api.sessions[self.token]['until']=0
        self.assertEqual(self.call('status')[0],401)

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
