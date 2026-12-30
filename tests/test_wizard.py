import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'deploy'))
import wizard
import subprocess


class WizardTests(unittest.TestCase):
    def setUp(self):
        self.site = dict(public4='192.0.2.5',server_id='srv2',tail4='100.64.0.1',tail6='fd7a:115c:a1e0::1')
        self.session = wizard.Session(self.site.copy(),True)
        self.status = dict(BackendState='Running',Self=dict(HostName='ht',UserID=123),
                           TailscaleIPs=[self.site['tail4'],self.site['tail6']],
                           Peer={'a':dict(UserID=123,TailscaleIPs=['100.64.0.2']),
                                 'b':dict(UserID=234,TailscaleIPs=['100.64.0.3'])})
        self.values = dict(used='11 GB',total='1 TB',due_date='2027-01-01')
        self.right = dict(project='b',id='srv2')
        self.api = [dict(projects=[dict(slug='a'),dict(slug='b')]),
                    dict(results=[dict(id='srv1',ipv4_primary='192.0.2.1')],next=None),
                    dict(results=[dict(id='srv3',ipv4_primary=None)],next='not-followed'),
                    dict(results=[dict(id='srv2',ipv4_primary=self.site['public4'])],next=None)]

    def discover(self):
        with patch.object(wizard,'fetch',side_effect=self.api):
            return self.session.dispatch('discover',dict(key='fake-secret'))

    def test_billing_error_guidance(self):
        error = subprocess.CalledProcessError(1,['systemd-creds','encrypt','private-value'])
        message = wizard.service_error('/setup/admin/save',error)
        self.assertIn('systemd',message)
        self.assertNotIn('private-value',message)
        for action in ('discover','select','save','status'):
            self.assertNotIn('Tailscale',wizard.service_error('/setup/admin/'+action,OSError()))
        self.assertIn('Tailscale',wizard.service_error('/setup/admin/reauth',OSError()))

    def test_projects_and_page(self):
        choices = self.discover()
        self.assertNotIn('fake-secret',json.dumps(choices))
        self.assertEqual([v['match'] for v in choices['servers']],[False,False,True])
        for pick in [dict(project='a',id='srv1'),dict(project='a',id='srv2')]:
            with self.assertRaises(wizard.Invalid):
                self.session.dispatch('select',pick)
        with patch.object(wizard,'read',return_value=self.values):
            self.assertEqual(self.session.dispatch('select',self.right),self.values)

    def test_wrong_existing_id(self):
        self.session.site['server_id']='different'
        self.assertFalse(any(item['match'] for item in self.discover()['servers']))

    def test_ambiguous(self):
        self.api[1]['results'][0]['ipv4_primary']=self.site['public4']
        self.session = wizard.Session(dict(public4=self.site['public4']),False)
        with self.assertRaises(wizard.Invalid):
            self.discover()

    def test_tail_status(self):
        view,peers=wizard.tail_view(self.status)
        self.assertEqual(list(peers),['100.64.0.2'])
        self.assertEqual(view['tail4'],self.site['tail4'])
        for domain in ('login.tailscale.com','login.tailscale.com.invalid'):
            state=dict(BackendState='NeedsLogin',AuthURL='https://'+domain+'/a/abc')
            self.assertEqual('url' in wizard.tail_view(state)[0],domain=='login.tailscale.com')

    def test_one_time_activation(self):
        self.discover()
        with patch.object(wizard,'read',return_value=self.values) as read, \
             patch.object(wizard,'tail_status',return_value=self.status), \
             patch.object(wizard,'activate') as save:
            self.session.dispatch('select',self.right)
            with self.assertRaises(wizard.Invalid):
                self.session.dispatch('finish',{'peers':['100.64.0.3']})
            with patch.dict(self.status,BackendState='NeedsLogin'), self.assertRaises(wizard.Invalid):
                self.session.dispatch('finish',{})
            with patch.dict(self.session.site,tail4='100.64.0.7'), self.assertRaises(wizard.Invalid):
                self.session.dispatch('finish',{})
            save.assert_not_called()
            self.assertEqual(self.session.dispatch('finish',{}),{'ok':True})
            self.assertEqual(read.call_count,2)
            with self.assertRaises(wizard.Invalid):
                self.session.dispatch('finish',{})
            save.assert_called_once()

    def test_expired(self):
        self.session.deadline=0
        with self.assertRaises(wizard.Invalid):
            self.session.dispatch('status',{})

    def test_start_login_and_poll(self):
        session = wizard.Session({'public4':self.site['public4']},False)
        session.credential = {'id':'srv2'}
        state = dict(BackendState='NeedsLogin')
        with patch.object(wizard,'tail_status',return_value=state), patch.object(wizard.subprocess,'Popen') as up:
            self.assertEqual(session.dispatch('tail',{})['state'],'NeedsLogin')
            up.assert_not_called()
            up.return_value.poll.return_value=None
            self.assertEqual(session.dispatch('start',{})['state'],'Starting')
            state['AuthURL']='https://login.tailscale.com/a/test'
            self.assertEqual(session.dispatch('tail',{})['url'],state['AuthURL'])
            up.assert_called_once()
            state.update(BackendState='NeedsMachineAuth')
            with self.assertRaises(wizard.Invalid):
                session.dispatch('finish',{})
