import json,tempfile,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from workflow import make_job,transition,validate_precheck,normalize_mac
class T(unittest.TestCase):
 def good(self,j):
  return {'generated_at':datetime.now(timezone.utc).isoformat(),'job_id':j['id'],'host_name':'MASTER-PC','host_id':'7','serial':'ABC','mac':'AA-BB-CC-DD-EE-FF','pnp_problem_count':0,'windows_update_complete':True,'office_checked':True,'common_settings_checked':True,'secure_boot':'OFF','driver_task_present':True,'sysprep_generalized':False}
 def test_state_transitions(self):
  j=make_job('STD_MASTER_202609','op');transition(j,'PRECHECK_OK');transition(j,'CAPTURE_QUEUED');transition(j,'CAPTURE_COMPLETE');transition(j,'APPROVED');transition(j,'REPLICATED');transition(j,'B_VERIFIED');transition(j,'PUBLISHED');transition(j,'COMPLETE');self.assertEqual(j['status'],'COMPLETE')
 def test_illegal_capture(self):
  j=make_job('STD_MASTER_202609','op');
  with self.assertRaises(ValueError):transition(j,'CAPTURE_QUEUED')
 def test_precheck_identity_age_sysprep(self):
  j=make_job('STD_MASTER_202609','op');d=self.good(j);ok,e=validate_precheck(d,j,{'host_name':'MASTER-PC','host_id':'7','serial':'ABC','mac':'aa:bb:cc:dd:ee:ff'},sysprep_policy='required');self.assertTrue(ok,e)
  d['generated_at']=(datetime.now(timezone.utc)-timedelta(hours=3)).isoformat();ok,e=validate_precheck(d,j,{'host_name':'MASTER-PC','host_id':'7','serial':'ABC','mac':'AABBCCDDEEFF'},max_age_minutes=120);self.assertFalse(ok)
 def test_unknown_secureboot_rejected(self):
  j=make_job('STD_MASTER_202609','op');d=self.good(j);d['secure_boot']='UNKNOWN';self.assertFalse(validate_precheck(d,j,{'host_name':'MASTER-PC','host_id':'7','serial':'ABC','mac':'AABBCCDDEEFF'})[0])
 def test_wrong_job_rejected(self):
  j=make_job('STD_MASTER_202609','op');d=self.good(j);d['job_id']='old';self.assertFalse(validate_precheck(d,j,{'host_name':'MASTER-PC','host_id':'7','serial':'ABC','mac':'AABBCCDDEEFF'})[0])
 def test_mac_normalization(self):self.assertEqual(normalize_mac('aa.bb-cc:dd ee ff'),'AABBCCDDEEFF')

 def test_required_precheck_does_not_self_attest_sysprep(self):
  j=make_job('VALID_MASTER_202609','op');d=self.good(j);d['sysprep_generalized']=False
  exp={'host_name':'MASTER-PC','host_id':'7','serial':'ABC','mac':'AABBCCDDEEFF'}
  ok,e=validate_precheck(d,j,exp,sysprep_policy='required');self.assertTrue(ok,e)
if __name__=='__main__':unittest.main()
