from __future__ import annotations
import csv
from dataclasses import dataclass
from pathlib import Path
REQUIRED=['案件','メーカー','機種名','FOG Image名','ServerA Image ID','ServerB Image ID','有効/無効']
def norm(value:str)->str:return ' '.join((value or '').strip().casefold().split())
def is_enabled(value:str)->bool:return norm(value) in {'有効','true','1','yes','on','enabled'}
@dataclass(frozen=True)
class MappingRow:
    case:str;manufacturer:str;model:str;image_name:str;server_a_id:str;server_b_id:str;driver_folder:str;enabled:bool;note:str;image_path:str='';version:str='';updated_at:str='';approver:str='';previous_image:str=''
    def image_id(self,server:str)->str:return self.server_a_id if server.upper()=='A' else self.server_b_id
class MappingError(RuntimeError):pass
def load_rows(path):
    p=Path(path)
    if not p.exists():raise MappingError(f'対応表がありません: {p}')
    with p.open('r',encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f);headers=reader.fieldnames or [];missing=[x for x in REQUIRED if x not in headers]
        if missing:raise MappingError('CSV列不足: '+', '.join(missing))
        rows=[]
        for r in reader:
            rows.append(MappingRow((r.get('案件')or'').strip(),(r.get('メーカー')or'').strip(),(r.get('機種名')or'').strip(),(r.get('FOG Image名')or'').strip(),(r.get('ServerA Image ID')or'').strip(),(r.get('ServerB Image ID')or'').strip(),(r.get('ドライバーフォルダー')or'').strip(),is_enabled(r.get('有効/無効')or''),(r.get('備考')or'').strip(),(r.get('Image Path')or'').strip(),(r.get('版')or'').strip(),(r.get('更新日')or'').strip(),(r.get('承認者')or'').strip(),(r.get('旧版情報')or'').strip()))
        return rows
def match(rows,case,manufacturer,model):
    k=(norm(case),norm(manufacturer),norm(model));return [r for r in rows if r.enabled and (norm(r.case),norm(r.manufacturer),norm(r.model))==k]
