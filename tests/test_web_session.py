import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import remote_server
import web_session


class WebAccessTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.index = root/'sessions.json'
        snapshot = root/'snapshot.json'
        snapshot.write_text(json.dumps(dict(token='subscription-test')))
        for module, name, value in [(remote_server,'DATA',snapshot),(web_session,'INDEX',self.index)]:
            replacement = patch.object(module,name,value)
            replacement.start()
            self.addCleanup(replacement.stop)
        self.index.write_text(json.dumps({web_session.fingerprint('session-test'):time.monotonic()+10}))
        self.cookie = {'Cookie':web_session.COOKIE+'=session-test'}

    def request(self, path, headers, method='GET'):
        handler = object.__new__(remote_server.Handler)
        handler.path = path
        handler.headers = headers
        handler.respond = lambda code,*args,**kwargs: code
        return getattr(handler,'do_'+method)()

    def test_cookie_required_for_panel(self):
        for headers in ({}, {'Authorization':'Bearer subscription-test'},
                        {'Cookie':web_session.COOKIE+'=subscription-test'}):
            self.assertEqual(self.request('/?token=subscription-test',headers),303)
            self.assertEqual(self.request('/api/diagnostics?token=subscription-test',headers),401)
            self.assertEqual(self.request('/api/refresh',headers,'POST'),401)
            self.assertEqual(self.request('/api/speed/upload',headers,'POST'),401)
        self.assertEqual(self.request('/subscription',self.cookie),401)
        self.assertEqual(self.request('/api/refresh',self.cookie,'POST'),403)
        with patch.object(remote_server.diagnostics,'report',return_value={}):
            self.assertEqual(self.request('/api/diagnostics',self.cookie),200)

    def test_expiry_and_revocation(self):
        self.assertTrue(web_session.valid(self.cookie))
        self.index.write_text(json.dumps({web_session.fingerprint('session-test'):0}))
        self.assertFalse(web_session.valid(self.cookie))
        self.index.unlink()
        self.assertFalse(web_session.valid(self.cookie))
