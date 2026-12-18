import os,tempfile,unittest
from pathlib import Path
import sys
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

class CP:
    def __init__(self,code=0,out='',err=''):self.returncode=code;self.stdout=out;self.stderr=err

class ReplicationSecurityTests(unittest.TestCase):
    def test_ssh_requires_key_and_known_hosts(self):
        old=dict(os.environ)
        try:
            os.environ.pop('RSYNC_SSH_KEY',None);os.environ.pop('RSYNC_KNOWN_HOSTS',None)
            with self.assertRaises(RuntimeError):app._ssh_base()
        finally:
            os.environ.clear();os.environ.update(old)
    def test_rsync_uses_strict_ssh_and_checksum_verification(self):
        old=dict(os.environ)
        try:
            with tempfile.TemporaryDirectory() as td:
                d=Path(td);key=d/'key';kh=d/'known_hosts';src=d/'img';key.write_text('x');kh.write_text('host key');src.mkdir();(src/'partclone.img').write_bytes(b'abc')
                os.environ['RSYNC_SSH_KEY']=str(key);os.environ['RSYNC_KNOWN_HOSTS']=str(kh);os.environ['RSYNC_TIMEOUT_SECONDS']='10'
                calls=[]
                def fake(cmd,**kw):calls.append(cmd);return CP()
                with patch.object(app.subprocess,'run',side_effect=fake):
                    result=app.rsync_run({'source':str(src),'destination':'deploy@server-b:/images/IMG/'})
                self.assertTrue(result['verification']['verified'])
                self.assertEqual(result['verification']['local_files'],1)
                joined=' '.join(str(x) for x in calls[0]);self.assertIn('StrictHostKeyChecking=yes',joined);self.assertIn(str(key),joined);self.assertIn(str(kh),joined)
                verify=' '.join(str(x) for x in calls[1]);self.assertIn('--checksum',verify);self.assertIn('--dry-run',verify)
        finally:
            os.environ.clear();os.environ.update(old)
    def test_support_sync_preserves_relative_paths(self):
        old=dict(os.environ)
        try:
            with tempfile.TemporaryDirectory() as td:
                d=Path(td);root=d/'deploy';(root/'04_Config').mkdir(parents=True);(root/'03_Drivers/HP').mkdir(parents=True);(root/'04_Config/machine_image_map.csv').write_text('x');(root/'03_Drivers/HP/a.inf').write_text('x');key=d/'key';kh=d/'known';key.write_text('x');kh.write_text('x')
                os.environ.update({'DEPLOY_ROOT':str(root),'SUPPORT_SYNC_TARGET':'deploy@b:/srv/deploy','RSYNC_SSH_KEY':str(key),'RSYNC_KNOWN_HOSTS':str(kh)})
                calls=[]
                def fake(cmd,**kw):calls.append(cmd);return CP()
                with patch.object(app.subprocess,'run',side_effect=fake):out=app.sync_supporting_files()
                dests=[' '.join(map(str,c)) for c in calls]
                self.assertTrue(any('/srv/deploy/04_Config/' in x for x in dests))
                self.assertTrue(any('/srv/deploy/03_Drivers/' in x for x in dests))
                self.assertEqual(len(out['synced']),2)
        finally:
            os.environ.clear();os.environ.update(old)
if __name__=='__main__':unittest.main()
