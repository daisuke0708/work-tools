from __future__ import annotations

import json
import os
import re
import sys
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

from fog_client import FogApiError, FogClient

BASE = Path(__file__).resolve().parent
_LOCK = threading.Lock()


def env(name: str, default: str = '') -> str:
    return os.environ.get(name, default).strip()


def bool_env(name: str, default: bool = False) -> bool:
    return env(name, 'true' if default else 'false').casefold() in {'1','true','yes','on'}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def parse_time(value: str) -> datetime:
    value=(value or '').strip()
    if not value:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        dt=datetime.fromisoformat(value.replace('Z','+00:00'))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def s(v: Any) -> str:
    return '' if v is None else str(v).strip()


def first(d: dict[str, Any], *keys: str) -> str:
    for k in keys:
        if d.get(k) not in (None,''):
            return s(d[k])
    return ''


def normalize_mac(value: str) -> str:
    # 00-11-22-33-44-55 / 00:11:... / 0011.2233.4455 / case differences -> 001122334455
    raw=re.sub(r'[^0-9A-Fa-f]', '', value or '').upper()
    return raw if len(raw)==12 else raw


def build_clients() -> dict[str, FogClient]:
    timeout=float(env('REQUEST_TIMEOUT','5')); clients={}
    for key,label in [('A','Server A'),('B','Server B')]:
        url,api,user=env(f'FOG_{key}_URL'),env(f'FOG_{key}_API_TOKEN'),env(f'FOG_{key}_USER_TOKEN')
        if url and api and user:
            clients[key]=FogClient(label,url,api,user,timeout)
    return clients


def _placeholder(value: str) -> bool:
    value=(value or '').strip()
    return (not value) or value.casefold() in {'change_me','changeme','example'} or (value.startswith('<') and value.endswith('>'))


def runtime_config_errors() -> list[str]:
    errors=[]
    postcheck=env('POSTCHECK_TOKEN')
    if _placeholder(postcheck):
        errors.append('POSTCHECK_TOKENを実値へ設定してください')

    configured=[]
    for key in ('A','B'):
        url=env(f'FOG_{key}_URL'); api=env(f'FOG_{key}_API_TOKEN'); user=env(f'FOG_{key}_USER_TOKEN')
        token_values=[api,user]
        if any(token_values):
            if _placeholder(url) or _placeholder(api) or _placeholder(user):
                errors.append(f'FOG_{key}_URL/API_TOKEN/USER_TOKENは3項目を実値で揃えてください')
            else:
                configured.append(key)
    if not configured:
        errors.append('Server A/Bの少なくとも一方のFOG URL/API Token/User Tokenを実値で設定してください')

    hosts=env('MONITOR_HOSTS')
    if not hosts:
        errors.append('MONITOR_HOSTSを対象セルのHost一覧へ設定してください')

    bind=env('WEB_BIND')
    if not bind or bind == '127.0.0.1' or _placeholder(bind):
        errors.append('WEB_BINDをセル内Windowsから到達できる実IPへ設定してください')
    if bind == '0.0.0.0' and not bool_env('ALLOW_WILDCARD_BIND_WITH_FIREWALL',False):
        errors.append('WEB_BIND=0.0.0.0はFirewall限定公開確認後にALLOW_WILDCARD_BIND_WITH_FIREWALL=trueを設定した場合だけ使用できます')
    return errors


def validate_runtime_config_or_exit() -> None:
    errors=runtime_config_errors()
    if errors:
        for item in errors:
            print(f'CONFIG ERROR: {item}', file=sys.stderr)
        raise SystemExit(2)


def state_path() -> Path:
    return Path(env('STATE_FILE','/var/lib/osdeploy-monitor/state.json'))


def empty_state() -> dict[str, Any]:
    return {'schema_version':2,'deployments':{},'latest_by_identity':{},'audit':[]}


def load_state() -> dict[str, Any]:
    try:
        data=json.loads(state_path().read_text(encoding='utf-8'))
        if data.get('schema_version')==2:
            return data
        # Legacy alias state is intentionally not promoted to a current deployment result.
        return empty_state()
    except Exception:
        return empty_state()


def save_state(data: dict[str, Any]) -> None:
    p=state_path(); p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(p)


def audit(event: dict[str, Any]) -> None:
    path=Path(env('AUDIT_LOG','/var/log/osdeploy/monitor_audit.jsonl')); path.parent.mkdir(parents=True,exist_ok=True)
    rec={'time':now_iso(),**event}
    with _LOCK:
        with path.open('a',encoding='utf-8') as f: f.write(json.dumps(rec,ensure_ascii=False)+'\n')


def identity_keys(server: str, host_id: str='', host_name: str='', serial: str='', mac: str='') -> list[str]:
    server=(server or '').upper(); out=[]
    if host_id: out.append(f'{server}:id:{host_id.casefold()}')
    if host_name: out.append(f'{server}:name:{host_name.casefold()}')
    if serial: out.append(f'{server}:serial:{serial.casefold()}')
    nm=normalize_mac(mac)
    if nm: out.append(f'{server}:mac:{nm}')
    return out


def register_deployment(state: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
    deployment_id=s(rec.get('deployment_id')) or f'DEP-{datetime.now().strftime("%Y%m%d%H%M%S")}-{uuid.uuid4().hex[:8]}'
    server=s(rec.get('server')).upper()
    if server not in ('A','B'): raise ValueError('serverはA/Bが必要です')
    if not any(s(rec.get(k)) for k in ('host_id','host_name','serial','mac')): raise ValueError('Host識別子が必要です')
    created={
        'deployment_id':deployment_id,'server':server,'case':s(rec.get('case')),
        'host_id':s(rec.get('host_id')),'host_name':s(rec.get('host_name')),'serial':s(rec.get('serial')),
        'mac':normalize_mac(s(rec.get('mac'))),'image_id':s(rec.get('image_id')),'image_name':s(rec.get('image_name')),
        'deploy_started_at':s(rec.get('deploy_started_at')) or now_iso(),'registered_at':now_iso(),
        'fog_task_id':s(rec.get('fog_task_id')),'fog_task_started_at':s(rec.get('fog_task_started_at')),
        'checks':[],'closed':False,
    }
    state.setdefault('deployments',{})[deployment_id]=created
    latest=state.setdefault('latest_by_identity',{})
    for key in identity_keys(server,created['host_id'],created['host_name'],created['serial'],created['mac']): latest[key]=deployment_id
    return created


def cancel_deployment(state: dict[str, Any], deployment_id: str, reason: str='') -> dict[str, Any] | None:
    dep=state.get('deployments',{}).get(deployment_id)
    if not isinstance(dep,dict): return None
    dep['closed']=True; dep['cancelled_at']=now_iso(); dep['cancel_reason']=reason
    latest=state.setdefault('latest_by_identity',{})
    for key in identity_keys(dep.get('server',''),dep.get('host_id',''),dep.get('host_name',''),dep.get('serial',''),dep.get('mac','')):
        if latest.get(key)==deployment_id: latest.pop(key,None)
    return dep


def task_is_deploy(task: dict[str,Any]) -> bool:
    tid=first(task,'taskTypeID','tasktypeid','typeID','typeId')
    if tid: return tid in {'1','8'}
    text=' '.join(first(task,k) for k in ('type','taskType','name','description')).casefold()
    return ('deploy' in text or 'download' in text) and 'capture' not in text and 'upload' not in text
def task_id(t: dict[str,Any]) -> str:
    return first(t,'id','taskID','taskId','taskid')

def task_started_at(t: dict[str,Any]) -> str:
    return first(t,'startTime','started','createdTime','created','created_at','start_at')

def identity_conflicts(dep: dict[str,Any], server: str='', host_id: str='', host_name: str='', serial: str='', mac: str='') -> list[str]:
    conflicts=[]
    checks=(('server',s(server).upper(),s(dep.get('server')).upper()),('host_id',s(host_id),s(dep.get('host_id'))),('host_name',s(host_name).casefold(),s(dep.get('host_name')).casefold()),('serial',s(serial).casefold(),s(dep.get('serial')).casefold()),('mac',normalize_mac(mac),normalize_mac(s(dep.get('mac')))))
    for name,given,expected in checks:
        if given and expected and given!=expected: conflicts.append(name)
    return conflicts

def windows_postcheck_identity_conflicts(dep: dict[str,Any], server: str='', host_id: str='', serial: str='', mac: str='') -> list[str]:
    """Windows自動PostCheck専用の本人性判定。

    FOG/Monitorの管理Host名（PC01等）とWindows Computer Name（DESKTOP-xxxx）は
    別の名前空間として扱う。Windows自動PostCheckに限りhost_name差異は本人性
    conflictにしないが、server/host_id/serial/macの照合は従来どおり維持する。
    manual-postcheckやFOG側処理はこの関数を使用せず、identity_conflicts()の
    strict判定を継続する。
    """
    return identity_conflicts(dep,server,host_id,'',serial,mac)

def deployment_for_windows_identity(state: dict[str, Any], server: str, host_id: str='', serial: str='', mac: str='') -> dict[str, Any] | None:
    """Windows自動PostCheckのfallback検索。Host名を検索キーに使用しない。"""
    return deployment_for_identity(state,server,host_id,'',serial,mac)

def task_matches_deployment(dep: dict[str,Any], task: dict[str,Any]) -> bool:
    tid=task_id(task); started=task_started_at(task)
    if dep.get('fog_task_id') and tid: return s(dep.get('fog_task_id'))==tid
    if dep.get('fog_task_started_at') and started: return parse_time(s(dep.get('fog_task_started_at')))==parse_time(started)
    if dep.get('checks'): return False
    if started and dep.get('deploy_started_at'):
        delta=(parse_time(started)-parse_time(s(dep.get('deploy_started_at')))).total_seconds()
        if delta < -300 or delta > 300: return False
    return True

def deployment_for_identity(state: dict[str, Any], server: str, host_id: str='', host_name: str='', serial: str='', mac: str='') -> dict[str, Any] | None:
    latest=state.get('latest_by_identity',{}); ids=[]
    for key in identity_keys(server,host_id,host_name,serial,mac):
        did=latest.get(key)
        if did and did not in ids: ids.append(did)
    for did in ids:
        dep=state.get('deployments',{}).get(did)
        if isinstance(dep,dict) and not dep.get('closed') and not identity_conflicts(dep,server,host_id,host_name,serial,mac): return dep
    return None
def check_for_deployment(dep: dict[str, Any]) -> dict[str, Any]:
    checks=[x for x in dep.get('checks',[]) if isinstance(x,dict)]
    if not checks: return {}
    # Result belonging to the current deployment only. Newer checked_at wins; Windows wins on exact tie.
    def key(x):
        t=parse_time(s(x.get('pnp_checked_at')) or s(x.get('received_at')))
        source_rank=1 if s(x.get('source')).lower()=='windows' else 0
        return (t,source_rank,parse_time(s(x.get('received_at'))))
    return sorted(checks,key=key)[-1]


def append_check(state: dict[str, Any], dep: dict[str, Any], data: dict[str, Any], source: str, operator: str='') -> tuple[dict[str, Any], bool]:
    check_id=s(data.get('check_id')) or str(uuid.uuid4())
    checks=dep.setdefault('checks',[])
    if any(s(x.get('check_id'))==check_id for x in checks if isinstance(x,dict)):
        existing=next(x for x in checks if isinstance(x,dict) and s(x.get('check_id'))==check_id)
        return existing, False
    rec={
        'check_id':check_id,'source':source,'operator':operator,'pnp':s(data.get('pnp')).upper(),
        'result':s(data.get('result')).upper(),'error':s(data.get('error')),'pnp_checked_at':s(data.get('pnp_checked_at')) or now_iso(),
        'received_at':now_iso(),'host_name':s(data.get('host_name')),'serial':s(data.get('serial')),
        'mac':normalize_mac(s(data.get('mac'))),'image_id':s(data.get('image_id')),'image_name':s(data.get('image_name')),
        'deployment_id':dep['deployment_id']
    }
    checks.append(rec)
    dep['checks']=checks[-30:]
    return rec, True


def inventory_map(client: FogClient) -> tuple[dict[str,dict[str,Any]], str]:
    try:
        values=client.get_inventories()
        return {first(i,'hostID','hostId','hostid','inventoryHostID'):i for i in values if first(i,'hostID','hostId','hostid','inventoryHostID')}, ''
    except FogApiError as exc:
        return {}, str(exc)


def image_map(client: FogClient) -> tuple[dict[str,str], str]:
    try:
        vals=client.get_images(); return {first(i,'id','imageID'):first(i,'name') for i in vals if first(i,'id','imageID')}, ''
    except FogApiError as exc:
        return {}, str(exc)


def host_info(host: dict[str,Any], inv: dict[str,Any]|None=None, images: dict[str,str]|None=None) -> dict[str,str]:
    inventory=inv if isinstance(inv,dict) else (host.get('inventory') if isinstance(host.get('inventory'),dict) else {})
    image_obj=host.get('image') if isinstance(host.get('image'),dict) else {}
    image_id=first(host,'imageID','imageId') or first(image_obj,'id','imageID')
    image_name=first(host,'imagename') or first(image_obj,'name') or ((images or {}).get(image_id,''))
    return {'id':first(host,'id','hostID'),'name':first(host,'name','hostname','hostName'),
            'manufacturer':first(inventory,'sysman') or first(host,'manufacturer'),
            'model':first(inventory,'sysproduct') or first(host,'model'),
            'serial':first(inventory,'sysserial') or first(host,'serial'),
            'mac':normalize_mac(first(host,'primac','mac','macAddress')),
            'image_id':image_id,'image':image_name or (f'ID:{image_id}' if image_id else '不明')}


def task_host_id(t):
    h=t.get('host') if isinstance(t.get('host'),dict) else {}; return first(t,'hostID','hostId','hostid') or first(h,'id','hostID')

def task_host_name(t):
    h=t.get('host') if isinstance(t.get('host'),dict) else {}; return first(t,'hostname','hostName','name') or first(h,'name','hostname')

def task_progress(t):
    v=first(t,'percent','progress','pct'); return (v if '%' in v else v+'%') if v else '-'

def task_status(t): return first(t,'state','status','type','taskName','name') or 'IMAGING'

def elapsed(t):
    raw=first(t,'startTime','started','createdTime','created')
    if not raw: return '-'
    for fmt in ('%Y-%m-%d %H:%M:%S','%Y-%m-%dT%H:%M:%S'):
        try:
            start=datetime.strptime(raw[:19],fmt).replace(tzinfo=timezone.utc); sec=max(0,int((datetime.now(timezone.utc)-start).total_seconds())); return f'{sec//60:02d}:{sec%60:02d}'
        except ValueError: pass
    return raw


def target_names():
    raw=env('MONITOR_HOSTS'); return [x.strip() for x in raw.split(',') if x.strip()] if raw else [f'PC{i:02d}' for i in range(1,21)]


def collect():
    state=load_state(); names=target_names(); rows=[]; errors=[]; clients=build_clients()
    if not clients:
        errors.append('FOG API設定がありません。Server A/Bの少なくとも一方を設定してください')
        return rows,errors
    # 管理LAN成立前はセル単体監視を許可する。未設定側はdisabled扱いで通信エラーにしない。
    for server in ('A','B'):
        c=clients.get(server)
        if not c:
            continue
        try: hosts=c.get_hosts(); tasks=c.get_active_tasks(); sessions=c.get_multicast_sessions()
        except FogApiError as exc: errors.append(str(exc)); continue
        inv_by_host,inv_err=inventory_map(c); images,img_err=image_map(c)
        if inv_err: errors.append(f'Server {server}: Inventory通信失敗: {inv_err}')
        if img_err: errors.append(f'Server {server}: Image通信失敗: {img_err}')
        byid={task_host_id(t):t for t in tasks if task_host_id(t)}; byname={task_host_name(t).casefold():t for t in tasks if task_host_name(t)}
        for raw in hosts:
            hid=first(raw,'id','hostID'); h=host_info(raw,inv_by_host.get(hid),images)
            if names and h['name'] not in names: continue
            task=byid.get(h['id']) or byname.get(h['name'].casefold())
            dep=deployment_for_identity(state,server,h['id'],h['name'],h['serial'],h['mac'])
            if task and task_is_deploy(task):
                with _LOCK:
                    latest_state=load_state(); dep=deployment_for_identity(latest_state,server,h['id'],h['name'],h['serial'],h['mac'])
                    if dep and task_matches_deployment(dep,task):
                        changed=False
                        if not dep.get('fog_task_id') and task_id(task): dep['fog_task_id']=task_id(task); changed=True
                        if not dep.get('fog_task_started_at') and task_started_at(task): dep['fog_task_started_at']=task_started_at(task); changed=True
                        if changed: save_state(latest_state)
                    else:
                        if dep: cancel_deployment(latest_state,dep['deployment_id'],'new FOG deploy task detected')
                        dep=register_deployment(latest_state,{'server':server,'host_id':h['id'],'host_name':h['name'],'serial':h['serial'],'mac':h['mac'],'image_id':h.get('image_id',''),'image_name':h.get('image',''),'deploy_started_at':task_started_at(task) or now_iso(),'fog_task_id':task_id(task),'fog_task_started_at':task_started_at(task),'case':env('FOG_MANUAL_CASE','FOG_MANUAL')})
                        save_state(latest_state)
                        audit({'event':'FOG_MANUAL_DEPLOY_DISCOVERED',**{k:dep.get(k,'') for k in ('deployment_id','server','host_id','host_name','image_id','image_name','fog_task_id')}})
            check=check_for_deployment(dep) if dep else {}
            if task: status='IMAGING'; deploy_status='IMAGING'
            elif dep: deploy_status='TASK_NOT_ACTIVE'; status=check.get('result') or 'PNP_WAIT'
            else: deploy_status='未開始'; status='WAIT'
            if status=='PENDING': status='REBOOT_REQUIRED'
            rows.append({'server':server,**h,'status':status,'deploy_status':deploy_status,
                         'status_detail':task_status(task) if task else deploy_status,'progress':task_progress(task) if task else '-',
                         'elapsed':elapsed(task) if task else '-','pnp':check.get('pnp','未実施'),'result':check.get('result','-'),
                         'error':check.get('error',''),'deployment_id':dep.get('deployment_id','') if dep else '',
                         'deploy_started_at':dep.get('deploy_started_at','') if dep else '',
                         'pnp_checked_at':check.get('pnp_checked_at',''),'result_received_at':check.get('received_at',''),
                         'result_source':check.get('source',''),'multicast_count':len(sessions),
                         'inventory_status':'OK' if h['manufacturer'] and h['model'] else ('通信失敗' if inv_err else '不明'),
                         'image_status':'OK' if h['image']!='不明' else ('通信失敗' if img_err else '不明')})
    order={n:i for i,n in enumerate(names)}; rows.sort(key=lambda r:(order.get(r['name'],9999),r['server'],r['name']))
    return rows,errors


def json_body(handler):
    n=int(handler.headers.get('Content-Length','0') or 0); raw=handler.rfile.read(n) if n else b'{}'
    try: return json.loads(raw.decode('utf-8'))
    except Exception: return {}


def token_ok(headers) -> bool:
    required=env('POSTCHECK_TOKEN')
    return (not required) or headers.get('X-Postcheck-Token','')==required


def ui_operator(headers) -> str:
    header=env('REMOTE_USER_HEADER','X-Remote-User'); group_header=env('REMOTE_GROUPS_HEADER','X-Remote-Groups')
    operator=s(headers.get(header,'')); groups={x.strip() for x in s(headers.get(group_header,'')).split(',') if x.strip()}; required=env('MANUAL_RESULT_GROUP','osdeploy-operators')
    if operator and (not required or required in groups): return operator
    if bool_env('ALLOW_UNAUTHENTICATED_UI_IN_DRY_RUN',True) and bool_env('DRY_RUN',True): return 'poc-anonymous'
    return ''


def _forward_url(kind: str) -> str:
    if kind=='deploy':
        explicit=env('FORWARD_DEPLOY_START_URL')
        if explicit:return explicit
        base=env('FORWARD_POSTCHECK_URL')
        return base.rsplit('/api/',1)[0]+'/api/deploy-start' if '/api/' in base else ''
    return env('FORWARD_POSTCHECK_URL')

def forward_json(kind: str, data: dict[str,Any]) -> bool:
    url=_forward_url(kind)
    if not url:return True
    body=json.dumps(data,ensure_ascii=False).encode('utf-8');headers={'Content-Type':'application/json'}
    token=env('FORWARD_POSTCHECK_TOKEN') or env('POSTCHECK_TOKEN')
    if token:headers['X-Postcheck-Token']=token
    try:
        with urlopen(Request(url,data=body,method='POST',headers=headers),timeout=float(env('REQUEST_TIMEOUT','5'))) as r:r.read()
        return True
    except Exception as exc:
        audit({'event':f'FORWARD_{kind.upper()}_ERROR','error':str(exc),'deployment_id':s(data.get('deployment_id'))});return False

def forward_postcheck(data: dict[str,Any]) -> bool:
    return forward_json('postcheck',data)

def forward_deployment(dep: dict[str,Any]) -> bool:
    return forward_json('deploy',{k:dep.get(k,'') for k in ('deployment_id','server','case','host_id','host_name','serial','mac','image_id','image_name','deploy_started_at')})


class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args): print(f'{self.address_string()} - {fmt%args}')
    def send_bytes(self,code,body:bytes,ctype='text/plain; charset=utf-8'):
        self.send_response(code); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(body)
    def send_json(self,code,obj): self.send_bytes(code,json.dumps(obj,ensure_ascii=False).encode('utf-8'),'application/json; charset=utf-8')
    def do_GET(self):
        u=urlparse(self.path); path=u.path
        if path=='/':
            html=(BASE/'templates/index.html').read_text(encoding='utf-8').replace('__REFRESH__',env('MONITOR_REFRESH_SECONDS','5')); return self.send_bytes(200,html.encode(),'text/html; charset=utf-8')
        if path=='/static/app.css': return self.send_bytes(200,(BASE/'static/app.css').read_bytes(),'text/css; charset=utf-8')
        if path=='/api/status':
            rows,errors=collect(); return self.send_json(200,{'rows':rows,'errors':errors,'updated_at':now_iso()})
        if path=='/api/deploy-context':
            if not token_ok(self.headers): return self.send_json(403,{'ok':False,'error':'postcheck tokenが不正です'})
            q=parse_qs(u.query); server=(q.get('server') or [''])[0].upper(); host_id=(q.get('host_id') or [''])[0]; host_name=(q.get('host_name') or [''])[0]; serial=(q.get('serial') or [''])[0]; mac=(q.get('mac') or [''])[0]
            dep=deployment_for_identity(load_state(),server,host_id,host_name,serial,mac)
            if not dep: return self.send_json(404,{'ok':False,'error':'現在の展開回を特定できません'})
            return self.send_json(200,{'ok':True,'deployment':{k:dep.get(k,'') for k in ('deployment_id','server','case','host_id','host_name','serial','mac','image_id','image_name','deploy_started_at')}})
        if path=='/health': return self.send_json(200,{'ok':bool(build_clients()),'configured_servers':sorted(build_clients().keys()),'state_schema':2})
        return self.send_json(404,{'error':'not found'})
    def do_POST(self):
        path=urlparse(self.path).path; data=json_body(self)
        if path=='/api/deploy-start':
            if not token_ok(self.headers): return self.send_json(403,{'ok':False,'error':'postcheck tokenが不正です'})
            try:
                with _LOCK:
                    state=load_state(); did=s(data.get('deployment_id')); existing=state.get('deployments',{}).get(did) if did else None
                    if isinstance(existing,dict):
                        conflicts=identity_conflicts(existing,s(data.get('server')),s(data.get('host_id')),s(data.get('host_name')),s(data.get('serial')),s(data.get('mac')))
                        if conflicts: raise ValueError('同一deployment_idの識別情報が一致しません: '+','.join(conflicts))
                        dep=existing
                    else: dep=register_deployment(state,data); save_state(state)
                audit({'event':'DEPLOY_START_REGISTERED','idempotent':isinstance(existing,dict),**{k:dep.get(k,'') for k in ('deployment_id','server','host_id','host_name','image_id','image_name','case')}})
                return self.send_json(200,{'ok':True,'deployment':dep,'idempotent':isinstance(existing,dict)})
            except ValueError as exc: return self.send_json(400,{'ok':False,'error':str(exc)})
        if path=='/api/deploy-cancel':
            if not token_ok(self.headers): return self.send_json(403,{'ok':False,'error':'postcheck tokenが不正です'})
            did=s(data.get('deployment_id')); reason=s(data.get('reason')) or 'FOG write/task creation failed'
            if not did:return self.send_json(400,{'ok':False,'error':'deployment_idが必要です'})
            with _LOCK:
                state=load_state(); dep=cancel_deployment(state,did,reason); save_state(state)
            if not dep:return self.send_json(404,{'ok':False,'error':'展開回が見つかりません'})
            audit({'event':'DEPLOY_START_CANCELLED','deployment_id':did,'reason':reason})
            return self.send_json(200,{'ok':True,'deployment_id':did})
        if path in ('/api/postcheck','/api/manual-postcheck'):
            source='windows' if path=='/api/postcheck' else 'manual';operator=''
            if source=='windows':
                if not token_ok(self.headers): return self.send_json(403,{'ok':False,'error':'postcheck tokenが不正です'})
            else:
                operator=ui_operator(self.headers)
                if not operator: return self.send_json(403,{'ok':False,'error':'手動記録は認証済みUIから実行してください'})
            server=s(data.get('server')).upper(); did=s(data.get('deployment_id'));pnp=s(data.get('pnp')).upper();result=s(data.get('result')).upper()
            if pnp not in ('OK','NG','REBOOT_REQUIRED','未実施',''): return self.send_json(400,{'ok':False,'error':'pnp値が不正です'})
            if result not in ('SUCCESS','FAIL','PENDING','-',''): return self.send_json(400,{'ok':False,'error':'result値が不正です'})
            with _LOCK:
                if did:
                    state=load_state(); dep=state.get('deployments',{}).get(did)
                else:
                    state=load_state()
                    dep=(deployment_for_windows_identity(state,server,s(data.get('host_id')),s(data.get('serial')),s(data.get('mac')))
                         if source=='windows' else
                         deployment_for_identity(state,server,s(data.get('host_id')),s(data.get('host_name')),s(data.get('serial')),s(data.get('mac'))))
                if not isinstance(dep,dict) or dep.get('closed'): return self.send_json(409,{'ok':False,'error':'現在の有効な展開回を特定できません。過去結果は今回結果として使用しません'})
                conflicts=(windows_postcheck_identity_conflicts(dep,server,s(data.get('host_id')),s(data.get('serial')),s(data.get('mac')))
                           if source=='windows' else
                           identity_conflicts(dep,server,s(data.get('host_id')),s(data.get('host_name')),s(data.get('serial')),s(data.get('mac'))))
                if conflicts:return self.send_json(409,{'ok':False,'error':'物理端末識別情報が現在の展開回と一致しません: '+','.join(conflicts)})
                for fld in ('image_id','image_name'):
                    if s(data.get(fld)) and s(dep.get(fld)) and s(data.get(fld))!=s(dep.get(fld)): return self.send_json(409,{'ok':False,'error':f'{fld}が現在の展開回と一致しません'})
                checked=parse_time(s(data.get('pnp_checked_at'))) if s(data.get('pnp_checked_at')) else datetime.now(timezone.utc);started=parse_time(s(dep.get('deploy_started_at')))
                if started!=datetime.min.replace(tzinfo=timezone.utc) and checked<started:return self.send_json(409,{'ok':False,'error':'PnP検査日時がDeploy開始日時より前です'})
                rec,created=append_check(state,dep,data,source,operator);save_state(state)
            audit({'event':'PNP_RESULT','created':created,'source':source,'operator':operator,'deployment_id':dep['deployment_id'],'result':rec['result'],'pnp':rec['pnp']})
            if source=='windows' and _forward_url('postcheck'):
                ok=forward_deployment(dep) and forward_postcheck({**data,'deployment_id':dep['deployment_id'],'check_id':rec['check_id']})
                if not ok:return self.send_json(502,{'ok':False,'created':created,'deployment_id':dep['deployment_id'],'check':rec,'error':'中央Server Aへの結果転送に失敗しました。Windows側で再送してください'})
            return self.send_json(200,{'ok':True,'created':created,'deployment_id':dep['deployment_id'],'check':rec})
        return self.send_json(404,{'error':'not found'})


def main():
    validate_runtime_config_or_exit()
    host=env('WEB_BIND','127.0.0.1'); port=int(env('WEB_PORT','8080')); print(f'osdeploy-monitor listening on http://{host}:{port}'); ThreadingHTTPServer((host,port),Handler).serve_forever()

if __name__=='__main__':
    if '--check-config' in sys.argv:
        validate_runtime_config_or_exit()
        print('CONFIG OK')
    else:
        main()
