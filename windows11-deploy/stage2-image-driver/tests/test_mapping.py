import tempfile,unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mapping import load_rows,match
class T(unittest.TestCase):
 def test_optional_columns(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'m.csv';p.write_text('案件,メーカー,機種名,FOG Image名,ServerA Image ID,ServerB Image ID,Image Path,版,ドライバーフォルダー,有効/無効\n標準,HP,G9,IMG,1,2,win11/g9,v2,HP/G9,有効\n',encoding='utf-8-sig')
   r=load_rows(p)[0];self.assertEqual(r.image_path,'win11/g9');self.assertEqual(r.version,'v2');self.assertEqual(len(match([r],'標準','hp','g9')),1)
if __name__=='__main__':unittest.main()
