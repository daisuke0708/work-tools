from __future__ import annotations
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError,URLError
from urllib.parse import quote
from urllib.request import Request,urlopen
import json
class FogApiError(RuntimeError): pass

def _lst(p,keys):
    if isinstance(p,list): return [x for x in p if isinstance(x,dict)]
    if isinstance(p,dict):
        for k in keys:
            if isinstance(p.get(k),list): return [x for x in p[k] if isinstance(x,dict)]
        vals=[v for v in p.values() if isinstance(v,list)]
        if len(vals)==1:return [x for x in vals[0] if isinstance(x,dict)]
    return []
@dataclass
class FogClient:
    name:str;base_url:str;api_token:str;user_token:str;timeout:float=5.0
    def __post_init__(self): self.base_url=self.base_url.rstrip('/')
    def _request(self,method,path,body=None):
        data=None if body is None else json.dumps(body).encode(); req=Request(self.base_url+'/'+path.lstrip('/'),data=data,method=method,headers={'Accept':'application/json','Content-Type':'application/json','fog-api-token':self.api_token,'fog-user-token':self.user_token})
        try:
            with urlopen(req,timeout=self.timeout) as r: raw=r.read().decode('utf-8','replace')
        except HTTPError as e: raise FogApiError(f'{self.name}: {method} {path} -> HTTP {e.code}: '+e.read().decode('utf-8','replace')[:500]) from e
        except URLError as e: raise FogApiError(f'{self.name}: API接続失敗: {e.reason}') from e
        if not raw.strip(): return None
        try:return json.loads(raw)
        except Exception as e: raise FogApiError(f'{self.name}: JSON以外の応答: {raw[:300]}') from e
    def get_hosts(self): return _lst(self._request('GET','/host'),('hosts','host'))
    def get_active_tasks(self): return _lst(self._request('GET','/task/active'),('tasks','task'))
    def get_tasks(self): return _lst(self._request('GET','/task'),('tasks','task'))
    def search_images(self,term): return _lst(self._request('GET','/image/search/'+quote(term,safe='')),('images','image'))
    def create_image(self,name,path,image_type_id,os_id): return self._request('POST','/image/create',{'name':name,'path':path,'imageTypeID':str(image_type_id),'osID':str(os_id)})
    def assign_image(self,host_id,image_id): return self._request('PUT',f'/host/{host_id}/edit',{'imageID':str(image_id)})
    def create_capture_task(self,host_id): return self._request('POST',f'/host/{host_id}/task',{'taskTypeID':'2'})
