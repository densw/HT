import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import hosthatch_collect as collector
import hosthatch_migrate as migration


class OptionalBillingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.credential = self.root/'hosthatch'
        self.usage = self.root/'usage.json'
        self.target = dict(project='project', id='123', billing_ip='192.0.2.5', key='example')
        self.reading = dict(source='test', success_at=1, billing_id='123',
                            billing_project='project', billing_ip='192.0.2.5')
        for mock in (patch.object(migration,'CRED',self.credential),
                     patch.object(migration,'USAGE',self.usage),
                     patch.dict(os.environ,STATE_DIRECTORY=str(self.root),CREDENTIALS_DIRECTORY=str(self.root)),
                     patch.object(collector,'__file__',str(self.root/'hosthatch_collect.py')),
                     patch('builtins.print')):
            mock.start()
            self.addCleanup(mock.stop)
        (self.root/'site.json').write_text(json.dumps(dict(public4=self.target['billing_ip'])))

    def command(self,args,**kwargs):
        if args[0] == 'systemd-creds':
            args[-1].write_bytes(b'encrypted')
        else:
            self.assertEqual(args,['systemctl','restart','hosthatch-meter.service'])
            self.assertEqual(self.credential.read_bytes(),b'encrypted')
            self.assertFalse(self.usage.exists())
            self.usage.write_text(json.dumps(self.reading))

    def test_skip_until_configured(self):
        with patch.object(collector,'read') as read:
            self.assertEqual(collector.main(),0)
            read.assert_not_called()
        self.assertFalse(self.usage.exists())

    def test_first_bind(self):
        self.usage.write_text('stale')
        with patch.object(migration.subprocess,'run',side_effect=self.command):
            migration.activate(self.target,dict(source='test'))
        self.assertEqual(self.credential.read_bytes(),b'encrypted')
        self.assertEqual(json.loads(self.usage.read_text()),self.reading)

    def test_first_bind_rejects_wrong_ip(self):
        self.reading.update(billing_ip='192.0.2.8')
        with patch.object(migration.subprocess,'run',side_effect=self.command):
            with self.assertRaises(ValueError):
                migration.activate(self.target,dict(source='test'))
        self.assertFalse(self.credential.exists())
        self.assertFalse(self.usage.exists())

    def test_first_bind_failed_collector(self):
        def fail(args,**kwargs):
            self.command(args,**kwargs)
            if args[0]=='systemctl':
                raise subprocess.CalledProcessError(1,args)
        with patch.object(migration.subprocess,'run',side_effect=fail):
            with self.assertRaises(subprocess.CalledProcessError):
                migration.activate(self.target,dict(source='test'))
        self.assertFalse(self.credential.exists())
        self.assertFalse(self.usage.exists())

    def test_last_good_usage_only_for_matching_target(self):
        self.usage.write_text(json.dumps(self.reading))
        with patch.object(collector,'read',side_effect=OSError):
            self.credential.write_text(json.dumps(self.target))
            self.assertEqual(collector.main(),1)
            self.assertIn('success_at',json.loads(self.usage.read_text()))
            self.credential.write_text(json.dumps(dict(self.target,id='456')))
            self.assertEqual(collector.main(),1)
            self.assertNotIn('success_at',json.loads(self.usage.read_text()))
