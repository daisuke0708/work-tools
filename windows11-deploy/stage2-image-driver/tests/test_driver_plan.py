import os,tempfile,unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
class T(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();p=Path(self.t.name)/'map.csv';p.write_text('案件,メーカー,機種名,FOG Image名,ServerA Image ID,ServerB Image ID,ドライバーフォルダー,有効/無効\n標準,HP,G9,IMG,1,2,HP/G9,有効\n',encoding='utf-8-sig');os.environ['MAPPING_CSV']=str(p);os.environ['DRY_RUN']='true'
 def tearDown(self):self.t.cleanup()
 def test_plan_has_folder_and_hash(self):
  p=app.driver_plan('標準','HP','G9');self.assertEqual(p['driver_folder'],'HP/G9');self.assertTrue(p['mapping_hash'])
 def test_confirmation_signature(self):
  payload={'case':'標準','mapping_hash':'x','operator':'u','issued_at':'2026-09-14T00:00:00+00:00','expires_at':'2099-01-01T00:00:00+00:00','items':[]};t=app.sign_payload(payload);self.assertEqual(app.verify_token(t)['case'],'標準')
if __name__=='__main__':unittest.main()
