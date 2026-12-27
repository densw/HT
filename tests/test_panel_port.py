import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'deploy'))
import prepare
import panel_access
import subscription_links


class PanelPortTests(unittest.TestCase):
    def test_busy_port_is_skipped(self):
        with patch.object(prepare.secrets.SystemRandom,'shuffle'), patch.object(prepare.socket,'socket') as sock:
            probe = sock.return_value.__enter__.return_value
            probe.bind.side_effect = [OSError('busy'),None]
            self.assertEqual(prepare.panel_port(),20001)

    def test_new_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path.cwd()
            try:
                os.chdir(tmp)
                with patch.object(prepare,'site',return_value={'public4':'192.0.2.1'}), \
                     patch.object(prepare,'binaries'), patch('builtins.print'):
                    prepare.preflight()
                site = json.loads(Path('public.json').read_text())
                port = site['panel_port']
                self.assertIn(port,range(20000,30000))
                self.assertIn(f'listen 192.0.2.1:{port} ssl;',Path('nginx.conf').read_text())
                root = f'https://192.0.2.1:{port}'
                with patch.object(panel_access,'SITE',Path('public.json')), \
                     patch.object(panel_access,'KEY',Path('admin/key')), \
                     patch.object(subscription_links,'SNAPSHOT',Path('snapshot.json')):
                    panel_access.provision()
                    Path('snapshot.json').write_text(json.dumps(dict(token='test')))
                    sub,panel = panel_access.links()
                    self.assertEqual(sub,root+'/subscription?token=test')
                    self.assertTrue(panel.startswith(root+'/panel/#token='))
                    rotated = subscription_links.rotate(site,subscription_links.version('test'))
                    self.assertTrue(rotated['url'].startswith(root+'/subscription?token='))
                    self.assertEqual(panel_access.links(),(rotated['url'],panel))
            finally:
                os.chdir(cwd)

    def test_existing_site(self):
        self.assertEqual(subscription_links.origin(dict(public4='192.0.2.1')),'https://192.0.2.1:8443')
