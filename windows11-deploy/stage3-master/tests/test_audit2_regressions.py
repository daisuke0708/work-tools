import importlib.util, pathlib, sys, tempfile, unittest, os
BASE=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
spec=importlib.util.spec_from_file_location('stage3_audit2',BASE/'app.py'); app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)

class FakeFog:
    def __init__(self,tasks=None,inventories=None):self.tasks=tasks or [];self.inventories=inventories or []
    def get_tasks(self):return self.tasks
    def get_inventories(self):return self.inventories
    def get_hosts(self):return [{'id':'1','name':'MASTER','primac':'00:11:22:33:44:55'}]

class Audit2Stage3(unittest.TestCase):
    def test_parse_fog_time_requires_real_time(self):
        self.assertIsNone(app._parse_fog_time(''));self.assertIsNotNone(app._parse_fog_time('2026-09-15T01:00:00+00:00'))
    def test_verify_capture_rejects_missing_image_id(self):
        old=app.client;app.client=lambda *a,**k:FakeFog([])
        try:
            with self.assertRaises(RuntimeError):app.verify_capture({'capture':{'host_id':'1','queued_at':'2026-09-15T01:00:00+00:00'}})
        finally:app.client=old
    def test_verify_capture_rejects_task_missing_type_or_time(self):
        old=app.client;app.client=lambda *a,**k:FakeFog([{'hostID':'1','imageID':'2','state':'complete'}])
        try:
            with self.assertRaises(RuntimeError):app.verify_capture({'capture':{'host_id':'1','image_id':'2','queued_at':'2026-09-15T01:00:00+00:00','image_path':'x'}})
        finally:app.client=old
    def test_ident_for_master_uses_inventory_serial(self):
        oldenv=dict(os.environ);os.environ['MASTER_HOST_NAME']='MASTER'
        try:
            ident=app.ident_for_master(FakeFog(inventories=[{'hostID':'1','sysserial':'SER1'}]));self.assertEqual('SER1',ident['serial']);self.assertEqual('001122334455',ident['mac'])
        finally:os.environ.clear();os.environ.update(oldenv)
    def test_replicate_complete_is_recapture_only_static_contract(self):
        text=(BASE/'app.py').read_text();self.assertIn("REPLICATION_MODE=recaptureの場合だけ",text)
    def test_support_sync_is_fail_closed_static_contract(self):
        text=(BASE/'app.py').read_text();self.assertIn('SUPPORT_SYNC_TARGETが必須',text);self.assertIn('同期必須資産がありません',text)
    def test_job_dir_permissions_contract(self):
        text=(BASE/'app.py').read_text();svc=(BASE/'osdeploy-master.service').read_text();inst=(BASE/'install.sh').read_text();self.assertIn('0o2770',text);self.assertIn('UMask=0007',svc);self.assertIn('umask 0007',inst)
if __name__=='__main__':unittest.main()
