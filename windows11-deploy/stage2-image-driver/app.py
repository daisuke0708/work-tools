from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

from fog_client import FogApiError, FogClient
from mapping import MappingError, load_rows, match

BASE=Path(__file__).resolve().parent
_AUDIT_LOCK=threading.Lock()
_EPHEMERAL_SECRET=secrets.token_bytes(32)
_DEPLOY_EXEC_LOCK=threading.Lock()

def env(name,default=''): return os.environ.get(name,default).strip()
def bool_env(name,default=False): return env(name,'true' if default else 'false').casefold() in {'1','true','yes','on'}
def s(v): return '' if v is None else str(v).strip()
def normalize_mac(v): return re.sub(r'[^0-9A-Fa-f]','',s(v)).upper()
def now_iso(): return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')
def first(d,*keys):
    for k in keys:
        if d.get(k) not in (None,''): return s(d[k])
    return ''

def build_clients():
    timeout=float(env('REQUEST_TIMEOUT','5')); out={}
    for k,label in [('A','Server A'),('B','Server B')]:
        url,api,user=env(f'FOG_{k}_URL'),env(f'FOG_{k}_API_TOKEN'),env(f'FOG_{k}_USER_TOKEN')
        if url and api and user: out[k]=FogClient(label,url,api,user,timeout)
    return out

def mapping_path() -> Path: return Path(env('MAPPING_CSV','/srv/deploy/04_Config/machine_image_map.csv'))
def mapping_hash() -> str:
    p=mapping_path()
    if not p.exists(): raise MappingError(f'対応表がありません: {p}')
    return hashlib.sha256(p.read_bytes()).hexdigest()

def host_info(host,inventory=None):
    inv=inventory if isinstance(inventory,dict) else (host.get('inventory') if isinstance(host.get('inventory'),dict) else {}); image=host.get('image') if isinstance(host.get('image'),dict) else {}
    return {'id':first(host,'id','hostID'),'name':first(host,'name','hostname','hostName'),'manufacturer':first(inv,'sysman') or first(host,'manufacturer'),'model':first(inv,'sysproduct') or first(host,'model'),'serial':first(inv,'sysserial') or first(host,'serial'),'mac':first(host,'primac','mac','macAddress'),'current_image':first(host,'imagename') or first(image,'name') or first(host,'imageID')}
def task_host_id(t):
    h=t.get('host') if isinstance(t.get('host'),dict) else {}; return first(t,'hostID','hostId','hostid') or first(h,'id','hostID')
def inventory_host_id(inv): return first(inv,'hostID','hostId','hostid','inventoryHostID')

def inventory_map(client):
    try: return {inventory_host_id(i):i for i in client.get_inventories() if inventory_host_id(i)},''
    except FogApiError as exc: return {},f'Inventory API fallback: {exc}'

def audit(event):
    path=Path(env('AUDIT_LOG','/var/log/osdeploy/deploy_audit.jsonl')); path.parent.mkdir(parents=True,exist_ok=True); rec={'time':now_iso(),**event}
    with _AUDIT_LOCK:
        with path.open('a',encoding='utf-8') as f: f.write(json.dumps(rec,ensure_ascii=False)+'\n')

def get_host(client,host_id):
    for h in client.get_hosts():
        if first(h,'id','hostID')==host_id: return h
    return None

def resolve_candidate(server,host,case,inventory=None):
    info=host_info(host,inventory)
    if not info['manufacturer'] or not info['model']: return {'state':'STOP','reason':'Inventoryのメーカー／型番を取得できません','host':info}
    try: rows=load_rows(mapping_path())
    except MappingError as exc: return {'state':'STOP','reason':str(exc),'host':info}
    found=match(rows,case,info['manufacturer'],info['model'])
    if len(found)==0: return {'state':'STOP','reason':'対応表に一致する有効行がありません','host':info}
    if len(found)>1: return {'state':'AMBIGUOUS','reason':f'対応表が{len(found)}件一致しました','host':info}
    row=found[0]
    return {'state':'MATCH','reason':'','host':info,'image_name':row.image_name,'csv_image_id':row.image_id(server),'image_path':row.image_path,'version':row.version,'driver_folder':row.driver_folder,'note':row.note}

def resolve_image_id(client,candidate):
    name=candidate['image_name']; csv_id=candidate.get('csv_image_id','')
    exact=[i for i in client.search_images(name) if first(i,'name')==name]
    if len(exact)!=1: raise FogApiError(f'FOG上でImage {name} の完全一致が{len(exact)}件です')
    api_id=first(exact[0],'id','imageID'); enabled=first(exact[0],'isEnabled','enabled')
    if enabled and enabled not in ('1','true','True'): raise FogApiError(f'Image {name} はFOG上で無効です')
    if csv_id and api_id and csv_id!=api_id: raise FogApiError(f'CSV Image ID({csv_id})とFOG検索結果({api_id})が不一致です')
    if not api_id: raise FogApiError(f'Image {name} のIDを取得できません')
    return api_id

def list_rows(case):
    clients=build_clients(); target=[x.strip() for x in env('MONITOR_HOSTS',','.join(f'PC{i:02d}' for i in range(1,21))).split(',') if x.strip()]; order={n:i for i,n in enumerate(target)}; rows=[]; errors=[]
    mh=''
    try: mh=mapping_hash()
    except Exception as exc: errors.append(str(exc))
    for server in ('A','B'):
        c=clients.get(server)
        if not c: continue
        try: hosts=c.get_hosts(); active={task_host_id(t) for t in c.get_active_tasks() if task_host_id(t)}
        except FogApiError as exc: errors.append(str(exc)); continue
        inv_by_host,warn=inventory_map(c)
        if warn: errors.append(f'Server {server}: {warn}')
        for raw in hosts:
            hid=first(raw,'id','hostID'); info=host_info(raw,inv_by_host.get(hid))
            if target and info['name'] not in target: continue
            cand=resolve_candidate(server,raw,case,inv_by_host.get(hid))
            row={'server':server,**info,'active':hid in active,'candidate_state':cand['state'],'candidate_reason':cand.get('reason',''),'candidate_image':cand.get('image_name',''),'candidate_id':cand.get('csv_image_id',''),'candidate_path':cand.get('image_path',''),'candidate_version':cand.get('version',''),'driver_folder':cand.get('driver_folder',''),'mapping_hash':mh}
            if cand['state']=='MATCH':
                try: row['resolved_image_id']=resolve_image_id(c,cand)
                except Exception as exc: row['candidate_state']='STOP'; row['candidate_reason']=str(exc); row['resolved_image_id']=''
            rows.append(row)
    rows.sort(key=lambda r:(order.get(r['name'],9999),r['server'],r['name'])); return rows,errors,mh

def driver_plan(case,manufacturer,model):
    try: rows=load_rows(mapping_path())
    except MappingError as exc: return {'state':'STOP','reason':str(exc)}
    found=match(rows,case,manufacturer,model)
    if len(found)==0:return {'state':'STOP','reason':'対応表に一致する有効行がありません'}
    if len(found)>1:return {'state':'AMBIGUOUS','reason':f'対応表が{len(found)}件一致しました'}
    row=found[0]
    return {'state':'MATCH','reason':'','case':row.case,'manufacturer':row.manufacturer,'model':row.model,'image_name':row.image_name,'driver_folder':row.driver_folder,'version':row.version,'mapping_hash':mapping_hash(),'note':row.note}

def approved_driver_dir(plan):
    folder=s(plan.get('driver_folder'))
    if not folder: raise RuntimeError('承認済みドライバーフォルダーが未登録です')
    root=Path(env('DRIVER_ROOT','/srv/deploy/03_Drivers')).resolve(); target=(root/folder).resolve()
    if target!=root and root not in target.parents: raise RuntimeError('ドライバーフォルダーがDRIVER_ROOTの外です')
    if not target.is_dir(): raise RuntimeError(f'承認済みドライバーフォルダーがありません: {target}')
    if not any(target.rglob('*.inf')): raise RuntimeError('承認済みドライバーフォルダーにINFがありません')
    total=sum(x.stat().st_size for x in target.rglob('*') if x.is_file()); max_bytes=int(float(env('DRIVER_PACKAGE_MAX_MB','2048'))*1024*1024)
    if total>max_bytes: raise RuntimeError(f'ドライバーパッケージが上限を超えています: {total} bytes')
    return target

def driver_package_hash(driver_dir: Path) -> str:
    h=hashlib.sha256()
    for f in sorted(x for x in driver_dir.rglob('*') if x.is_file()):
        h.update(str(f.relative_to(driver_dir)).encode('utf-8'))
        with f.open('rb') as q:
            for chunk in iter(lambda:q.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def make_driver_package_token(plan,driver_dir):
    issued=datetime.now(timezone.utc);ttl=int(env('DRIVER_PLAN_TTL_SECONDS','600'))
    payload={'kind':'driver-package','case':plan['case'],'manufacturer':plan['manufacturer'],'model':plan['model'],'image_name':plan['image_name'],'driver_folder':plan['driver_folder'],'mapping_hash':plan['mapping_hash'],'package_hash':driver_package_hash(driver_dir),'issued_at':issued.isoformat(),'expires_at':(issued+timedelta(seconds=ttl)).isoformat()}
    return sign_payload(payload)

def verify_driver_package_token(token,plan,driver_dir):
    payload=verify_token(token)
    if payload.get('kind')!='driver-package':raise RuntimeError('Driver package token種別が不正です')
    for k in ('case','manufacturer','model','image_name','driver_folder','mapping_hash'):
        if s(payload.get(k))!=s(plan.get(k)):raise RuntimeError('Driver planとpackage取得条件が一致しません。planを再取得してください')
    if s(payload.get('package_hash'))!=driver_package_hash(driver_dir):raise RuntimeError('承認済みDriver packageがplan確認後に変更されました')
    return payload

def ui_identity(headers):
    user=s(headers.get(env('REMOTE_USER_HEADER','X-Remote-User'),'')); raw=s(headers.get(env('REMOTE_GROUPS_HEADER','X-Remote-Groups'),''))
    groups={x.strip() for x in raw.split(',') if x.strip()}; dry=bool_env('DRY_RUN',True)
    if not user and dry and bool_env('ALLOW_UNAUTHENTICATED_UI_IN_DRY_RUN',True): user='poc-anonymous';groups.add(env('DEPLOY_GROUP','osdeploy-deployers'))
    if not user: raise PermissionError('認証済み利用者が必要です。リバースプロキシ認証または管理LAN制限を設定してください')
    return user,groups

def require_deploy_role(headers):
    user,groups=ui_identity(headers); required=env('DEPLOY_GROUP','osdeploy-deployers')
    if required and required not in groups: raise PermissionError('Deploy実行権限がありません')
    return user

def driver_token_ok(headers):
    required=env('DRIVER_API_TOKEN')
    if not required or required=='CHANGE_ME':
        return bool_env('DRY_RUN',True)
    return s(headers.get('X-Driver-Token'))==required

def confirmation_secret() -> bytes:
    raw=env('CONFIRMATION_SECRET')
    if raw and raw!='CHANGE_ME': return raw.encode('utf-8')
    if not bool_env('DRY_RUN',True): raise RuntimeError('LIVEではCONFIRMATION_SECRETを実値設定してください')
    return _EPHEMERAL_SECRET

def b64(data:bytes)->str:return base64.urlsafe_b64encode(data).decode().rstrip('=')
def unb64(text:str)->bytes:return base64.urlsafe_b64decode(text+'='*((4-len(text)%4)%4))
def sign_payload(payload:dict)->str:
    raw=json.dumps(payload,ensure_ascii=False,separators=(',',':'),sort_keys=True).encode('utf-8'); sig=hmac.new(confirmation_secret(),raw,hashlib.sha256).digest(); return b64(raw)+'.'+b64(sig)
def verify_token(token:str)->dict:
    try: a,b=token.split('.',1); raw=unb64(a); sig=unb64(b)
    except Exception as exc: raise RuntimeError('確認トークン形式が不正です') from exc
    expected=hmac.new(confirmation_secret(),raw,hashlib.sha256).digest()
    if not hmac.compare_digest(sig,expected): raise RuntimeError('確認トークンが不正です')
    payload=json.loads(raw.decode('utf-8')); exp=datetime.fromisoformat(payload['expires_at'])
    if exp.tzinfo is None: exp=exp.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc)>exp.astimezone(timezone.utc): raise RuntimeError('確認トークンの有効期限が切れました。再確認してください')
    return payload

def build_confirmed_items(case,items):
    clients=build_clients(); plans=[]; errors=[]; seen=set(); mh=mapping_hash()
    for item in items:
        server=s(item.get('server')).upper(); host_id=s(item.get('host_id')); key=(server,host_id)
        if key in seen: continue
        seen.add(key)
        try:
            if server not in clients or not host_id: raise RuntimeError('server/host_idが不正です')
            c=clients[server]; active={task_host_id(t) for t in c.get_active_tasks() if task_host_id(t)}
            if host_id in active: raise RuntimeError('すでにactive taskがあります')
            raw=get_host(c,host_id)
            if raw is None: raise RuntimeError('Hostが見つかりません')
            inv,_=inventory_map(c); cand=resolve_candidate(server,raw,case,inv.get(host_id))
            if cand['state']!='MATCH': raise RuntimeError(cand.get('reason') or cand['state'])
            image_id=resolve_image_id(c,cand)
            # Compare what the browser says the user saw. This detects stale DOM/state before issuing token.
            for fld,actual in [('image_name',cand['image_name']),('image_id',image_id)]:
                supplied=s(item.get(f'confirmed_{fld}'))
                if supplied and supplied!=s(actual): raise RuntimeError(f'表示中の{fld}が再判定結果と一致しません。再確認してください')
            plans.append({'server':server,'host_id':host_id,'host_name':cand['host']['name'],'serial':cand['host']['serial'],'mac':cand['host']['mac'],'manufacturer':cand['host']['manufacturer'],'model':cand['host']['model'],'image_name':cand['image_name'],'image_id':image_id,'driver_folder':cand.get('driver_folder','')})
        except Exception as exc: errors.append({'server':server,'host_id':host_id,'error':str(exc)})
    return plans,errors,mh

def make_confirmation(case,items,operator):
    plans,errors,mh=build_confirmed_items(case,items)
    if errors: raise RuntimeError(' / '.join(e['error'] for e in errors))
    issued=datetime.now(timezone.utc); ttl=int(env('CONFIRMATION_TTL_SECONDS','300')); expires=issued+timedelta(seconds=ttl)
    payload={'case':case,'mapping_hash':mh,'operator':operator,'issued_at':issued.isoformat(),'expires_at':expires.isoformat(),'nonce':uuid.uuid4().hex,'items':plans}
    return sign_payload(payload),payload

def monitor_url(server:str)->str: return env(f'MONITOR_{server}_URL') or env('MONITOR_URL')
def monitor_headers()->dict[str,str]:
    h={'Content-Type':'application/json'}; token=env('MONITOR_POSTCHECK_TOKEN')
    if token:h['X-Postcheck-Token']=token
    return h

def preflight_monitor(server):
    url=monitor_url(server)
    if not url:
        if bool_env('REQUIRE_MONITOR_REGISTRATION',True): raise RuntimeError(f'Server {server}: MONITOR_{server}_URL/MONITOR_URLが未設定です')
        return
    try:
        with urlopen(Request(url.rstrip('/')+'/health',method='GET'),timeout=float(env('REQUEST_TIMEOUT','5'))) as r: r.read()
    except Exception as exc:
        if bool_env('REQUIRE_MONITOR_REGISTRATION',True): raise RuntimeError(f'監視APIへ到達できません: {exc}') from exc

def notify_deploy_start(plan,case,deployment_id):
    url=monitor_url(plan['server'])
    if not url:return {'ok':False,'warning':'monitor URL未設定'}
    payload={**plan,'deployment_id':deployment_id,'case':case,'deploy_started_at':now_iso()}
    req=Request(url.rstrip('/')+'/api/deploy-start',data=json.dumps(payload,ensure_ascii=False).encode('utf-8'),method='POST',headers=monitor_headers())
    try:
        with urlopen(req,timeout=float(env('REQUEST_TIMEOUT','5'))) as r: return json.loads(r.read().decode('utf-8'))
    except Exception as exc: raise RuntimeError(f'展開回登録に失敗しました: {exc}') from exc

def cancel_deploy_start(plan,deployment_id,reason):
    url=monitor_url(plan['server'])
    if not url:return
    payload={'deployment_id':deployment_id,'reason':reason}
    req=Request(url.rstrip('/')+'/api/deploy-cancel',data=json.dumps(payload,ensure_ascii=False).encode('utf-8'),method='POST',headers=monitor_headers())
    try:
        with urlopen(req,timeout=float(env('REQUEST_TIMEOUT','5'))) as r:r.read()
    except Exception as exc:
        audit({'event':'DEPLOY_CANCEL_ERROR','deployment_id':deployment_id,'server':plan.get('server'),'error':str(exc)})

def deploy_request(data,operator):
    case=s(data.get('case'));confirm=s(data.get('confirm'));checked=bool(data.get('checked'));token=s(data.get('confirmation_token'));required=env('DEPLOY_CONFIRM_WORD','DEPLOY')
    if not checked or confirm!=required:return 400,{'ok':False,'error':f'確認チェックと確認文字 {required} が必要です'}
    if not token:return 409,{'ok':False,'error':'確認トークンがありません。候補を再確認してください'}
    payload=verify_token(token)
    if payload.get('operator')!=operator:return 403,{'ok':False,'error':'確認した利用者と実行利用者が一致しません'}
    if case!=payload.get('case'):return 409,{'ok':False,'error':'案件が確認時から変わりました。再確認してください'}
    if mapping_hash()!=payload.get('mapping_hash'):return 409,{'ok':False,'error':'対応表CSVが確認後に変更されました。再確認してください'}
    requested=data.get('items') if isinstance(data.get('items'),list) else []
    req_keys=sorted((s(x.get('server')).upper(),s(x.get('host_id'))) for x in requested);tok_keys=sorted((s(x.get('server')).upper(),s(x.get('host_id'))) for x in payload.get('items',[]))
    if req_keys!=tok_keys:return 409,{'ok':False,'error':'選択Hostが確認時から変わりました。再確認してください'}
    with _DEPLOY_EXEC_LOCK:
        current,errors,mh=build_confirmed_items(case,[{'server':x['server'],'host_id':x['host_id'],'confirmed_image_name':x['image_name'],'confirmed_image_id':x['image_id']} for x in payload['items']])
        if errors:return 409,{'ok':False,'error':'実行直前再判定NG','errors':errors}
        def norm(plans):
            return sorted([{**{k:s(x.get(k)) for k in ('server','host_id','host_name','serial','image_id','image_name')},'mac':normalize_mac(x.get('mac'))} for x in plans],key=lambda x:(x['server'],x['host_id']))
        if norm(current)!=norm(payload['items']):return 409,{'ok':False,'error':'確認内容と実行直前再判定が一致しません。再確認してください'}
        dry=bool_env('DRY_RUN',True)
        for item in current:preflight_monitor(item['server'])
        if dry:
            for item in current:audit({'event':'DEPLOY_PLAN','operator':operator,'case':case,'mapping_hash':mh,**item})
            return 200,{'ok':True,'dry_run':True,'results':[{**item,'ok':True} for item in current]}
        results=[];clients=build_clients()
        for item in current:
            r={**item,'ok':False,'dry_run':False};deployment_id=f'DEP-{datetime.now().strftime("%Y%m%d%H%M%S")}-{item["server"]}-{item["host_id"]}-{uuid.uuid4().hex[:6]}';registered=False
            try:
                notify=notify_deploy_start(item,case,deployment_id);registered=True;c=clients[item['server']]
                try:c.assign_image(item['host_id'],item['image_id'])
                except Exception as exc:
                    raw=get_host(c,item['host_id']);current_image=first(raw or {},'imageID','imageId')
                    if current_image!=s(item['image_id']):
                        cancel_deploy_start(item,deployment_id,'Image割当失敗: '+str(exc));registered=False;raise
                    audit({'event':'FOG_ASSIGN_RESPONSE_UNKNOWN_BUT_VERIFIED','deployment_id':deployment_id,'error':str(exc),**item})
                try:c.create_deploy_task(item['host_id'])
                except Exception as exc:
                    try:active=[t for t in c.get_active_tasks() if task_host_id(t)==item['host_id']]
                    except Exception as check_exc:
                        r.update({'state':'UNKNOWN','deployment_id':deployment_id,'error':f'Deploy Task作成の成否不明: {exc}; FOG照合失敗: {check_exc}'})
                        audit({'event':'DEPLOY_TASK_OUTCOME_UNKNOWN','operator':operator,'case':case,'deployment_id':deployment_id,**item,'error':r['error']});results.append(r);continue
                    if not active:
                        cancel_deploy_start(item,deployment_id,'Deploy Task作成失敗: '+str(exc));registered=False;raise
                    audit({'event':'FOG_TASK_RESPONSE_UNKNOWN_BUT_ACTIVE','deployment_id':deployment_id,'error':str(exc),**item})
                r.update({'ok':True,'deployment_id':deployment_id,'monitor_registration':notify});audit({'event':'DEPLOY_START','operator':operator,'case':case,'mapping_hash':mh,'deployment_id':deployment_id,**item})
            except Exception as exc:
                if registered and not r.get('state'):cancel_deploy_start(item,deployment_id,str(exc))
                if not r.get('error'):r['error']=str(exc)
                audit({'event':'DEPLOY_EXECUTION_ERROR','operator':operator,'case':case,'deployment_id':deployment_id,**item,'error':r['error']})
            results.append(r)
        ok=all(r.get('ok') for r in results);return (200 if ok else 502),{'ok':ok,'dry_run':False,'results':results}

def json_body(handler):
    n=int(handler.headers.get('Content-Length','0') or 0);raw=handler.rfile.read(n) if n else b'{}'
    try:return json.loads(raw.decode('utf-8'))
    except Exception:return {}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args):print(f'{self.address_string()} - {fmt%args}')
    def send_bytes(self,code,body,ctype='text/plain; charset=utf-8'):
        self.send_response(code);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(body)
    def send_json(self,code,obj):self.send_bytes(code,json.dumps(obj,ensure_ascii=False).encode(),'application/json; charset=utf-8')
    def do_GET(self):
        u=urlparse(self.path)
        if u.path=='/':
            html=(BASE/'templates/index.html').read_text(encoding='utf-8').replace('__DEFAULT_CASE__',env('DEFAULT_CASE','標準')).replace('__MODE__','DRY-RUN' if bool_env('DRY_RUN',True) else 'LIVE');return self.send_bytes(200,html.encode(),'text/html; charset=utf-8')
        if u.path=='/static/app.css':return self.send_bytes(200,(BASE/'static/app.css').read_bytes(),'text/css; charset=utf-8')
        if u.path=='/api/hosts':
            q=parse_qs(u.query);case=(q.get('case') or [env('DEFAULT_CASE','標準')])[0].strip();rows,errors,mh=list_rows(case);return self.send_json(200,{'rows':rows,'errors':errors,'case':case,'dry_run':bool_env('DRY_RUN',True),'mapping_hash':mh})
        if u.path in ('/api/driver-plan','/api/driver-package'):
            if not driver_token_ok(self.headers):return self.send_json(403,{'ok':False,'error':'Driver API tokenが不正です'})
            q=parse_qs(u.query);case=(q.get('case') or [''])[0].strip();manufacturer=(q.get('manufacturer') or [''])[0].strip();model=(q.get('model') or [''])[0].strip();deployment_id=(q.get('deployment_id') or [''])[0].strip()
            if not case or not manufacturer or not model:return self.send_json(400,{'ok':False,'error':'case/manufacturer/modelが必要です'})
            plan=driver_plan(case,manufacturer,model)
            if plan['state']!='MATCH':return self.send_json(409,{'ok':False,**plan})
            try:driver_dir=approved_driver_dir(plan)
            except RuntimeError as exc:return self.send_json(409,{'ok':False,**plan,'error':str(exc)})
            if u.path=='/api/driver-plan':
                return self.send_json(200,{'ok':True,'deployment_id':deployment_id,'package_token':make_driver_package_token(plan,driver_dir),'package_hash':driver_package_hash(driver_dir),**plan})
            package_token=(q.get('package_token') or [''])[0].strip()
            if not package_token:return self.send_json(409,{'ok':False,'error':'package_tokenが必要です。Driver planを再取得してください'})
            try:verify_driver_package_token(package_token,plan,driver_dir)
            except RuntimeError as exc:return self.send_json(409,{'ok':False,**plan,'error':str(exc)})
            tmp=tempfile.NamedTemporaryFile(prefix='osdeploy_driver_',suffix='.zip',delete=False);tmp.close();tmp_path=Path(tmp.name)
            try:
                with zipfile.ZipFile(tmp_path,'w',zipfile.ZIP_DEFLATED) as zf:
                    for item in driver_dir.rglob('*'):
                        if item.is_file():zf.write(item,item.relative_to(driver_dir))
                size=tmp_path.stat().st_size;audit({'event':'DRIVER_PACKAGE_DOWNLOAD','case':case,'deployment_id':deployment_id,'manufacturer':manufacturer,'model':model,'driver_folder':plan['driver_folder'],'bytes':size})
                self.send_response(200);self.send_header('Content-Type','application/zip');self.send_header('Content-Disposition','attachment; filename="approved_drivers.zip"');self.send_header('Content-Length',str(size));self.send_header('Cache-Control','no-store');self.end_headers()
                with tmp_path.open('rb') as src:shutil.copyfileobj(src,self.wfile,1024*1024)
                return
            finally:
                try:tmp_path.unlink()
                except Exception:pass
        if u.path=='/health':return self.send_json(200,{'ok':bool(build_clients()),'dry_run':bool_env('DRY_RUN',True),'mapping_hash':mapping_hash() if mapping_path().exists() else ''})
        return self.send_json(404,{'error':'not found'})
    def do_POST(self):
        path=urlparse(self.path).path;data=json_body(self)
        try:operator=require_deploy_role(self.headers)
        except PermissionError as exc:return self.send_json(403,{'ok':False,'error':str(exc)})
        try:
            if path=='/api/confirm':
                case=s(data.get('case'));items=data.get('items') if isinstance(data.get('items'),list) else []
                if not case or not items:return self.send_json(400,{'ok':False,'error':'案件と対象PCが必要です'})
                token,payload=make_confirmation(case,items,operator);audit({'event':'DEPLOY_CONFIRMED','operator':operator,'case':case,'mapping_hash':payload['mapping_hash'],'count':len(payload['items'])})
                return self.send_json(200,{'ok':True,'confirmation_token':token,'confirmed_at':payload['issued_at'],'expires_at':payload['expires_at'],'mapping_hash':payload['mapping_hash'],'items':payload['items']})
            if path=='/api/deploy':
                code,obj=deploy_request(data,operator);return self.send_json(code,obj)
            return self.send_json(404,{'error':'not found'})
        except (RuntimeError,ValueError,MappingError,FogApiError) as exc:
            audit({'event':'BLOCKED','operator':operator,'path':path,'error':str(exc)});return self.send_json(409,{'ok':False,'error':str(exc)})

def main():
    host=env('WEB_BIND','127.0.0.1');port=int(env('WEB_PORT','8081'));print(f'osdeploy stage2 listening on http://{host}:{port}');ThreadingHTTPServer((host,port),Handler).serve_forever()
if __name__=='__main__':main()
