import os, tempfile, unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

class StateLookupTests(unittest.TestCase):
    def test_mac_normalization(self):
        vals=['00-11-22-aa-BB-cc','00:11:22:AA:bb:CC','0011.22aa.bbcc','001122AABBCC']
        self.assertTrue(all(app.normalize_mac(v)=='001122AABBCC' for v in vals))
    def test_old_result_not_reused_for_new_deployment(self):
        state=app.empty_state()
        d1=app.register_deployment(state,{'deployment_id':'D1','server':'A','host_name':'PC01','serial':'S1','mac':'00-11-22-33-44-55','image_name':'I1'})
        app.append_check(state,d1,{'pnp':'OK','result':'SUCCESS','pnp_checked_at':'2026-09-14T10:00:00+09:00'},'windows')
        d2=app.register_deployment(state,{'deployment_id':'D2','server':'A','host_name':'PC01','serial':'S1','mac':'00:11:22:33:44:55','image_name':'I2'})
        latest=app.deployment_for_identity(state,'A','','PC01','S1','0011.2233.4455')
        self.assertEqual(latest['deployment_id'],'D2')
        self.assertEqual(app.check_for_deployment(latest),{})
    def test_newer_result_wins_and_windows_wins_tie(self):
        state=app.empty_state(); d=app.register_deployment(state,{'deployment_id':'D1','server':'A','host_name':'PC01'})
        app.append_check(state,d,{'check_id':'m','pnp':'NG','result':'FAIL','pnp_checked_at':'2026-09-14T10:00:00+09:00'},'manual','op')
        app.append_check(state,d,{'check_id':'w','pnp':'OK','result':'SUCCESS','pnp_checked_at':'2026-09-14T10:00:00+09:00'},'windows')
        self.assertEqual(app.check_for_deployment(d)['source'],'windows')
if __name__=='__main__': unittest.main()
