import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

import remote_server as api
import tail_enroll as enroll


class DeferredTailTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.path = folder/'snapshot.json'
        patches = [
            patch.multiple(enroll, SITE=folder/'site.json', NODES=folder,
                           STATE=folder, EXTRA=folder/'server.json'),
            patch.multiple(api, DATA=self.path, METER=folder/'usage.json', TAIL_PENDING=True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.site = dict(public4=api.PUBLIC4,public6=api.PUBLIC6,tail4='127.0.0.1',tail6='::1',
                         tail_pending=True,server_id='unconfigured')
        self.view = dict(state='Running',tail4='100.70.1.2',tail6='fd7a:115c:a1e0::123')
        enroll.SITE.write_text(json.dumps(self.site))
        template = Path(__file__).resolve().parents[1]/'templates/network.json'
        source = template.read_text(encoding='utf-8-sig')
        for label in ('public4','public6','tail4','tail6'):
            source = source.replace('@'+label.upper()+'@',self.site[label])
        config = json.loads(source)
        (folder/'reality.json').write_text(json.dumps(config['server']))
        (folder/'sshd_config').write_text('ListenAddress 127.0.0.1\nListenAddress ::1\n')
        profile = dict(yaml=yaml.safe_dump(config['client']),headers={},summary=dict(title='Hosthatch'))
        snapshot = dict(snapshot_at='test',inventory=dict(current='one',subscriptions=[{}]),
                        subscriptions=dict(one=profile),token='test')
        self.path.write_text(json.dumps(snapshot))
        nodes = []
        for kind in ('anytls','tuic','vless','ss'):
            for key in ('public4','public6','tail4','tail6'):
                if kind=='ss' and key.startswith('tail'):
                    continue
                name = kind+' '+key+(' Tailscale' if key.startswith('tail') else '')
                nodes.append(dict(name=name,type=kind,server=self.site[key],encryption='fixture'))
        (folder/'extra.json').write_text(json.dumps(nodes))
        enroll.EXTRA.write_text(json.dumps(dict(listeners=[dict(listen=n['server']) for n in nodes])))

    def test_public_only(self):
        handler = object.__new__(api.Handler)
        handler.respond = lambda code,body,mime=None,headers=None:(code,body,headers)
        handler.headers = {'Authorization':'Bearer test'}
        for client,nodes in [('clash',12),('shadowrocket',12),('tail',12),('public',12),
                             ('legacy',4),('ipv4',2)]:
            handler.path = '/subscription?client='+client
            code,body,headers = handler.do_GET()
            self.assertEqual(code,200)
            self.assertNotIn('subscription-userinfo',headers)
            parsed = yaml.safe_load(body)
            self.assertEqual(len(parsed['proxies']),nodes)
            self.assertTrue(all(p['server'] in (api.PUBLIC4,api.PUBLIC6) for p in parsed['proxies']))
            self.assertNotIn('Tailscale',body.decode())
        with patch.object(api.web_session,'valid',return_value=True):
            handler.path = '/api/diagnostics'
            report = dict(listeners=[dict(name='REALITY'),dict(name='SSH')])
            with patch.object(api.diagnostics,'report',return_value=report):
                self.assertEqual(handler.do_GET()[1]['listeners'],[dict(name='REALITY')])
                self.assertEqual(len(report['listeners']),2)
            handler.path = '/api/inventory'
            _,data,_ = handler.do_GET()
            self.assertEqual(len(data['nodes']),12)
            self.assertEqual(len(data['groups']),13)
            self.assertFalse(data['subscriptions'][0]['usage']['quota_known'])

    def test_enroll_once(self):
        with patch.object(enroll,'_systemctl') as ctl:
            self.assertFalse(enroll.enroll(self.site,{'state':'NeedsLogin'}))
            self.assertFalse(enroll.enroll(self.site,dict(state='Running',tail4='100.70.1.2')))
            with self.assertRaises(ValueError):
                enroll.enroll(self.site,dict(self.view,tail4='0.0.0.0'))
            ctl.assert_not_called()
            self.assertTrue(enroll.enroll(self.site,self.view))
            self.assertFalse(enroll.enroll(self.site,self.view))
            ctl.assert_any_call('start','hh-forward.service')
            self.assertEqual(ctl.call_count,3)
        self.assertEqual(json.loads(enroll.SITE.read_text()),self.site)
        self.assertFalse(self.site['tail_pending'])
        self.assertEqual(json.loads(self.path.read_text())['token'],'test')
        self.assertIn('ListenAddress 100.70.1.2',(enroll.NODES/'sshd_config').read_text())
        for path in (enroll.EXTRA,enroll.NODES/'reality.json'):
            addresses = [n['listen'] for n in json.loads(path.read_text())['listeners']]
            self.assertIn(self.view['tail6'],addresses)
            self.assertNotIn('::1',addresses)
        with patch.object(api,'TAIL_PENDING',False):
            data = json.loads(api.combined(self.path.read_text(),(enroll.STATE/'extra.json').read_bytes()))
            nodes = yaml.safe_load(data['subscriptions']['one']['yaml'])['proxies']
            self.assertEqual(len(nodes),24)
            self.assertIn('100.70.1.2',[n['server'] for n in nodes])

    def test_rollback(self):
        originals = {f:f.read_bytes() for f in enroll.STATE.iterdir()}
        with patch.object(enroll,'_systemctl',side_effect=[subprocess.CalledProcessError(1,'systemctl'),None,None]):
            with self.assertRaises(subprocess.CalledProcessError):
                enroll.enroll(self.site,self.view)
        self.assertTrue(self.site['tail_pending'])
        for path, content in originals.items():
            self.assertEqual(content,path.read_bytes())
