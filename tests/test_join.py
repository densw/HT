import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deploy'))
import admin
import tail_enroll


class JoinTests(unittest.TestCase):
    key = 'tskey-auth-'+'x'*32

    def setUp(self):
        self.api = admin.Admin(dict(tail_pending=True,tail4='127.0.0.1',tail6='::1'))
        self.state = dict(BackendState='NeedsLogin',AuthURL='https://login.tailscale.com/a/test')
        status = patch.object(admin,'tail_status',return_value=self.state)
        status.start()
        self.addCleanup(status.stop)

    def join(self):
        return self.api.tail('reauth',dict(confirm=True,method='key',key=self.key))

    def test_key_private_and_single_job(self):
        def launch(args,stdin,**options):
            self.assertEqual(stdin.read(),self.key.encode())
            self.assertNotIn(self.key,str((args,options)))
            self.assertIn('--auth-key=file:/dev/stdin',args)
            self.assertNotIn('--force-reauth',args)
            return Mock(poll=Mock(return_value=None))
        with patch.object(subprocess,'Popen',side_effect=launch) as start:
            self.assertTrue(self.join()['pending'])
            result = self.join()
            start.assert_called_once()
            self.assertNotIn('url',result)
            self.assertNotIn(self.key,str((result,vars(self.api))))
            self.api.proc.poll.return_value = self.api.proc.returncode = 1
            self.assertIn('error',self.api.tail('tail',{}))
            self.assertTrue(self.join()['pending'])

    @unittest.skipUnless(sys.platform=='linux','Linux CLI pipe')
    def test_pipe_child(self):
        spawn = subprocess.Popen
        def child(args,**kwargs):
            return spawn([sys.executable,'-c',
                          "assert open('/dev/stdin','rb').read()==b'tskey-auth-'+b'x'*32"],**kwargs)
        with patch.object(subprocess,'Popen',side_effect=child):
            self.assertEqual(admin.start_tail('key',self.key,False).wait(timeout=5),0)

    def test_bad_input(self):
        with patch.object(subprocess,'Popen') as start:
            for method,key,confirm in [('key','bad',True),('web',self.key,True),
                                       ('wrong',None,True),('key',self.key,False)]:
                with self.assertRaises(admin.Invalid):
                    self.api.tail('reauth',dict(method=method,key=key,confirm=confirm))
            start.assert_not_called()

    def test_finish_without_browser(self):
        with patch.object(subprocess,'Popen') as start,patch.object(tail_enroll,'enroll') as enroll:
            self.join()
            start.return_value.poll.return_value = start.return_value.returncode = 0
            self.state.update(BackendState='Running',TailscaleIPs=['100.64.1.2','fd00::2'])
            self.api.next_check = 0
            enroll.side_effect = lambda site,view: site.update(tail_pending=False)
            self.api.finish_join()
            self.api.finish_join()
            enroll.assert_called_once()
            self.assertFalse(self.api.site['tail_pending'])

    def test_existing_binding_preserved(self):
        self.api.site.update(tail_pending=False)
        self.state.update(BackendState='Running',TailscaleIPs=['100.64.1.2','fd00::2'])
        with patch.object(subprocess,'Popen') as start,patch.object(tail_enroll,'enroll') as enroll:
            self.join()
            self.assertIn('--force-reauth',start.call_args.args[0])
            start.return_value.poll.return_value = start.return_value.returncode = 0
            self.assertTrue(self.api.tail('tail',{})['mismatch'])
            enroll.assert_not_called()
