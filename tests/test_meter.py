import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO
from urllib.error import HTTPError

from hosthatch_api import parse, verify, read, discover
import hosthatch_collect as meter


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.ip = '192.0.2.1'
        self.cred = dict(key='fixture-secret',project='default-test',id='kvm123',scope='server')
        self.server = dict(id='kvm123', network=dict(ipv4=[dict(address=self.ip)]),
                           billing=dict(next_due_date='2027-01-08'),
                           bandwidth=dict(allocated_gb=1000,extra_gb=0,used_gb=452,pooled=True,
                                          pool=dict(allocated_gb=5000,extra_gb=10,used_gb=1200)))

    def test_units_and_pool(self):
        row = parse(self.server)
        self.assertEqual((row['total'],row['used_bytes'],row['expire']), ('1 TB',452000000000,1799423999))
        self.assertEqual(parse(self.server,'pool')['total_bytes'],5010*10**9)
        self.server['bandwidth']['extra_gb'] = 10
        self.assertEqual(parse(self.server)['total_bytes'],1010*10**9)

    def test_null(self):
        for k in ('allocated_gb','extra_gb','used_gb'):
            with self.subTest(k=k), patch.dict(self.server['bandwidth'],{k:None}),self.assertRaises(ValueError):
                parse(self.server)
        self.server['billing'] = None
        with self.assertRaises(TypeError):
            parse(self.server)

    @patch('hosthatch_api.fetch')
    def test_comparison(self, fetch):
        fetch.return_value = self.server
        verify(self.cred, self.ip, parse(self.server))
        fetch.assert_called_once_with('projects/default-test/servers/kvm123/',self.cred['key'])
        for field in ('used_bytes','total_bytes','due_date','expire'):
            with self.assertRaises(ValueError):
                verify(self.cred,self.ip,{**parse(self.server), field:0})
        with self.assertRaises(ValueError):
            read(self.cred, '192.0.2.2')

    @patch('hosthatch_api.fetch')
    def test_discover(self, fetch):
        fetch.side_effect = [dict(projects=[dict(slug=self.cred['project'])]),
                             dict(results=[],next='ignored'),
                             dict(results=[dict(id='kvm123',ipv4_primary=self.ip)],next=None)]
        self.assertEqual(discover(self.cred['key'],self.ip),self.cred)

    def test_expired_retains_cache(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, STATE_DIRECTORY=td,CREDENTIALS_DIRECTORY=td):
            root = Path(td)
            (root/'hosthatch').write_text(json.dumps(self.cred))
            (root/'site.json').write_text(json.dumps(dict(public4=self.ip)))
            cache = root/'usage.json'
            cache.write_text(json.dumps(dict(parse(self.server),success_at=1)))
            log = StringIO()
            with patch.object(meter,'__file__',str(root/'collector.py')), redirect_stdout(log), \
                 patch.object(meter,'read',side_effect=HTTPError('',401,self.cred['key'],{},None)):
                self.assertEqual(meter.main(),1)
            self.assertNotIn(self.cred['key'],log.getvalue()+cache.read_text())
            self.assertEqual(json.loads(cache.read_text())['success_at'],1)
            self.assertEqual(json.loads(cache.read_text())['error'],'HTTP 401')
