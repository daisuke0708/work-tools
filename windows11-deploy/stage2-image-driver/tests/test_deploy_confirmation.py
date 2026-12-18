import os,tempfile,unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
class T(unittest.TestCase):
 def test_mapping_change_invalidates_hash(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'m.csv';p.write_text('案件,メーカー,機種名,FOG Image名,ServerA Image ID,ServerB Image ID,有効/無効\n標準,HP,G9,IMG,1,2,有効\n',encoding='utf-8-sig');os.environ['MAPPING_CSV']=str(p);h1=app.mapping_hash();p.write_text(p.read_text(encoding='utf-8-sig')+'\n',encoding='utf-8-sig');h2=app.mapping_hash();self.assertNotEqual(h1,h2)
if __name__=='__main__':unittest.main()
