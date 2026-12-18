from __future__ import annotations
import csv,hashlib,json,os,shutil,subprocess,threading
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from fog_client import FogClient,FogApiError
from workflow import make_job,normalize_mac,read_precheck,safe_image_name,transition,validate_precheck,TERMINAL
BASE=Path(__file__).resolve().parent; LOCK=threading.Lock(); OP_LOCK=threading.Lock()
def env(n,d=''):return os.environ.get(n,d).strip()
def benv(n,d=False):return env(n,'true' if d else 'false').casefold() in {'1','true','yes','on'}
def s(v):return '' if v is None else str(v).strip()
def first(d,*ks):
 for k in ks:
  if isinstance(d,dict) and d.get(k) not in (None,''):return s(d[k])
 return ''
def now():return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')
def client(prefix,label):
 u,a,t=env(f'FOG_{prefix}_URL'),env(f'FOG_{prefix}_API_TOKEN'),env(f'FOG_{prefix}_USER_TOKEN')
 return FogClient(label,u,a,t,float(env('REQUEST_TIMEOUT','5'))) if u and a and t else None
def spath():return Path(env('STATE_FILE','/var/lib/osdeploy-master/state.json'))
def load():
 try:return json.loads(spath().read_text(encoding='utf-8'))
 except Exception:return {'job':None,'history':[]}
def save(st):
 p=spath();p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(st,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(p)
def audit(e):
 p=Path(env('AUDIT_LOG','/var/log/osdeploy/master_update_audit.jsonl'));p.parent.mkdir(parents=True,exist_ok=True); rec={'time':now(),**e}
 with LOCK:
  with p.open('a',encoding='utf-8') as f:f.write(json.dumps(rec,ensure_ascii=False)+'\n')
def ui_user(h):
 name=s(h.headers.get(env('AUTH_USER_HEADER','X-Remote-User'))); groups=s(h.headers.get(env('AUTH_GROUPS_HEADER','X-Remote-Groups')))
 if not name and benv('DRY_RUN',True) and benv('ALLOW_ANONYMOUS_DRY_RUN',True): name='dry-run-user';groups='osdeploy-operators,osdeploy-approvers'
 if not name:raise RuntimeError('認証済み利用者を確認できません。リバースプロキシ認証を設定してください')
 return name,{x.strip() for x in groups.split(',') if x.strip()}
def require_role(h,role):
 u,g=ui_user(h); req=env('APPROVER_GROUP','osdeploy-approvers') if role=='approve' else env('OPERATOR_GROUP','osdeploy-operators')
 if req and req not in g:raise RuntimeError(f'{role}権限がありません')
 return u
def jdir(j):return Path(env('JOB_LOG_ROOT','/srv/deploy/05_Logs/MasterUpdate'))/j['id']
def ensure_jdir(j):
 p=jdir(j);p.mkdir(parents=True,exist_ok=True);os.chmod(p,0o2770);return p
def exact_image(c,name):
 m=[x for x in c.search_images(name) if first(x,'name')==name]
 if len(m)>1:raise RuntimeError(f'FOG Image {name} が複数完全一致')
 return m[0] if m else None
def find_host(c,name):
 m=[x for x in c.get_hosts() if first(x,'name','hostname','hostName')==name]
 if len(m)>1:raise RuntimeError(f'Host {name} が複数一致')
 return m[0] if m else None
def image_rel(i):
 p=first(i,'path').strip().strip('/')
 if p.startswith('images/'):p=p[7:]
 return p
def imgdir_from_image(i):return Path(env('IMAGE_ROOT','/images'))/image_rel(i)
def dirsize(p):
 if not p.exists():return 0
 return sum((Path(r)/f).stat().st_size for r,_,fs in os.walk(p) for f in fs if (Path(r)/f).exists())
def hash_tree(p):
 h=hashlib.sha256();n=0
 if not p.exists():return {'files':0,'sha256':None}
 for f in sorted(x for x in p.rglob('*') if x.is_file()):
  n+=1;h.update(str(f.relative_to(p)).encode())
  with f.open('rb') as q:
   for b in iter(lambda:q.read(1024*1024),b''):h.update(b)
 return {'files':n,'sha256':h.hexdigest()}
def diskinfo():
 try:
  u=shutil.disk_usage(Path(env('IMAGE_ROOT','/images')));return {'total':u.total,'used':u.used,'free':u.free,'min_free':int(float(env('MIN_FREE_GB','100'))*1024**3)}
 except Exception as e:return {'error':str(e)}
def ident_for_master(c):
 hn=env('MASTER_HOST_NAME');h=find_host(c,hn) if hn else None
 if not h:raise RuntimeError('MASTER_HOST_NAMEに一致するFOG Hostがありません')
 hid=first(h,'id','hostID');inv={}
 try:
  for x in c.get_inventories():
   if first(x,'hostID','hostId','hostid','inventoryHostID')==hid:inv=x;break
 except Exception as exc:raise RuntimeError(f'基準PC Inventory取得に失敗しました: {exc}') from exc
 serial=first(inv,'sysserial') or first(h,'serial','sysserial','inventorySerial');mac=normalize_mac(first(h,'primac','mac','macAddress'))
 if not hid or not serial or not mac:raise RuntimeError('基準PCのHost ID/Serial/MACをすべて取得できません')
 return {'host_name':hn,'host_id':hid,'serial':serial,'mac':mac}
def active_conflict(c,host_id):
 for t in c.get_active_tasks():
  if first(t,'hostID','hostid','host_id')==str(host_id):return t
 return None
def capture_plan(job,*,allow_create=False,update_existing=False):
 c=client('A','Server A');
 if not c:raise RuntimeError('Server A API設定がありません')
 ident=ident_for_master(c);existing=exact_image(c,job['image_name']);create=False
 if existing is None:
  if not allow_create:raise RuntimeError('FOG Image定義がありません。DRY-RUNでは作成せず、LIVEでも明示的にAUTO_CREATE_IMAGEを有効化してください')
  create=True;image={'name':job['image_name'],'path':job['image_name'],'id':''}
 else:image=existing
 path=image_rel(image) or job['image_name'];p=Path(env('IMAGE_ROOT','/images'))/path;sz=dirsize(p)
 if existing is not None and sz>0 and not update_existing:raise RuntimeError('既存の実データを持つImage名/Pathへの上書きを拒否しました。新版Image名を使うか明示的な更新承認が必要です')
 if update_existing and not benv('ALLOW_EXISTING_IMAGE_UPDATE',False):raise RuntimeError('既存Image更新は設定で許可されていません')
 if active_conflict(c,ident['host_id']):raise RuntimeError('基準PCにActive Taskがあります')
 d=diskinfo();
 if d.get('error'):raise RuntimeError('Image領域の空き容量を取得できません: '+s(d.get('error')))
 if d['free']<d['min_free']:raise RuntimeError('Image領域の空き容量がMIN_FREE_GB未満です')
 return {**ident,'image_id':first(image,'id','imageID'),'image_name':job['image_name'],'image_path':path,'create_image':create,'existing_bytes':sz,'update_existing':update_existing}
def execute_capture_plan(plan):
 c=client('A','Server A')
 if plan['create_image']:
  c.create_image(plan['image_name'],plan['image_path'],env('FOG_IMAGE_TYPE_ID','1'),env('FOG_OS_ID','9'))
  i=exact_image(c,plan['image_name'])
  if not i:raise RuntimeError('Image定義作成後の再取得に失敗')
  plan['image_id']=first(i,'id','imageID')
 if not plan['image_id']:raise RuntimeError('Image IDを取得できません')
 c.assign_image(plan['host_id'],plan['image_id']);resp=c.create_capture_task(plan['host_id']);plan['capture_request_response']=resp;return resp
def _parse_fog_time(v):
 raw=s(v)
 if not raw:return None
 try:
  dt=datetime.fromisoformat(raw.replace('Z','+00:00'));return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
 except Exception:
  for fmt in ('%Y-%m-%d %H:%M:%S','%Y-%m-%dT%H:%M:%S'):
   try:return datetime.strptime(raw[:19],fmt).replace(tzinfo=timezone.utc)
   except Exception:pass
 return None
def verify_capture(job):
 c=client('A','Server A');cap=job.get('capture') or {};queued=_parse_fog_time(cap.get('queued_at'))
 if not c or not cap:raise RuntimeError('Capture情報がありません')
 if not cap.get('host_id') or not cap.get('image_id') or not queued:raise RuntimeError('Capture照合に必要なHost ID/Image ID/開始時刻がありません')
 matched=[]
 for t in c.get_tasks():
  th=first(t,'hostID','hostid','host_id');iid=first(t,'imageID','imageid','image_id');typ=first(t,'taskTypeID','typeID','tasktypeid');ts=_parse_fog_time(first(t,'createdTime','created_at','startTime','start_at'))
  if not th or not iid or not typ or not ts:continue
  if th!=str(cap.get('host_id')) or iid!=str(cap.get('image_id')) or typ!='2' or ts<queued:continue
  status=(first(t,'state','status','name') or '').casefold();sid=first(t,'stateID','statusID')
  if any(x in status for x in ('complete','finished','success')) or sid in {'2','3','4','5'}:matched.append((ts,t))
 if not matched:raise RuntimeError('今回のFOG Capture Task（Host/Image/Task種別/開始時刻一致）の完了を確認できません')
 p=Path(env('IMAGE_ROOT','/images'))/cap['image_path'];tree=hash_tree(p)
 if tree['files']<=0:raise RuntimeError('Capture先にファイルがありません')
 matched.sort(key=lambda x:x[0]);return {'verified_at':now(),'task':matched[-1][1],'image_files':tree['files'],'image_sha256':tree['sha256'],'image_bytes':dirsize(p)}
def _remote_parts(target):
 if ':' not in target:raise RuntimeError('rsync接続先は user@host:/path 形式で指定してください')
 host,path=target.split(':',1)
 if not host or not path.startswith('/'):raise RuntimeError('rsync接続先は user@host:/absolute/path 形式で指定してください')
 return host,path.rstrip('/') or '/'
def _ssh_base():
 key=env('RSYNC_SSH_KEY');known=env('RSYNC_KNOWN_HOSTS')
 if not key or not known:raise RuntimeError('rsync方式ではRSYNC_SSH_KEYとRSYNC_KNOWN_HOSTSが必須です')
 kp,kh=Path(key),Path(known)
 if not kp.is_file():raise RuntimeError(f'rsync SSH鍵がありません: {kp}')
 if not kh.is_file():raise RuntimeError(f'known_hostsがありません: {kh}')
 return ['ssh','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o',f'UserKnownHostsFile={kh}','-i',str(kp)]
def _rsync_ssh():
 import shlex
 return ' '.join(shlex.quote(x) for x in _ssh_base())
def remote_free(target):
 host,path=_remote_parts(target);cmd=_ssh_base()+[host,f"df -PB1 {path!r} | tail -1 | awk '{{print $4}}'"]
 try:
  cp=subprocess.run(cmd,capture_output=True,text=True,timeout=15)
  return int(cp.stdout.strip()) if cp.returncode==0 and cp.stdout.strip().isdigit() else None
 except Exception:return None
def replication_plan(job):
 if env('REPLICATION_MODE','recapture').lower()=='recapture':return {'mode':'recapture','instruction':'承認済み基準PCをセルBへ移し、Server Bに同じ版をCapture。Bから1台Deployし検証後にB_VERIFIEDへ進める。'}
 cB=client('B','Server B')
 if not cB:raise RuntimeError('rsync方式ではServer B API設定が必要です')
 iA=exact_image(client('A','Server A'),job['image_name']);iB=exact_image(cB,job['image_name'])
 if not iA or not iB:raise RuntimeError('A/B両方に同名Image定義が必要です')
 src=Path(env('IMAGE_ROOT','/images'))/image_rel(iA);dest_path=image_rel(iB)
 target=env('RSYNC_TARGET')
 if not target:raise RuntimeError('RSYNC_TARGETが未設定です')
 free=remote_free(target)
 if free is None:raise RuntimeError('Server Bの空き容量を取得できません。容量不明のまま複製しません')
 return {'mode':'rsync','source':str(src),'destination':target.rstrip('/')+'/'+dest_path.rstrip('/')+'/', 'server_b_image_path':dest_path,'required_bytes':dirsize(src),'server_b_free_bytes':free}
def _rsync_verify(source,destination,timeout=None):
 cmd=['rsync','-aH','--no-owner','--no-group','--omit-dir-times','--delete','--checksum','--dry-run','--itemize-changes','-e',_rsync_ssh(),source.rstrip('/')+'/',destination]
 cp=subprocess.run(cmd,capture_output=True,text=True,timeout=timeout or int(env('RSYNC_TIMEOUT_SECONDS','7200')))
 if cp.returncode:raise RuntimeError('rsync整合性確認失敗: '+cp.stderr[-1500:])
 delta=[x for x in cp.stdout.splitlines() if x.strip()]
 if delta:raise RuntimeError('rsync後の差分が残っています: '+' | '.join(delta[:20]))
 tree=hash_tree(Path(source))
 return {'verified':True,'local_files':tree['files'],'local_sha256':tree['sha256'],'delta_count':0}
def rsync_run(plan):
 cmd=['rsync','-aH','--no-owner','--no-group','--delete-delay','--partial','--info=stats2','-e',_rsync_ssh(),plan['source'].rstrip('/')+'/',plan['destination']]
 cp=subprocess.run(cmd,capture_output=True,text=True,timeout=int(env('RSYNC_TIMEOUT_SECONDS','7200')))
 if cp.returncode:raise RuntimeError('rsync失敗: '+cp.stderr[-1500:])
 verify=_rsync_verify(plan['source'],plan['destination'])
 return {'command':cmd,'stdout_tail':cp.stdout[-1500:],'returncode':cp.returncode,'verification':verify}
def sync_supporting_files():
 # Driver/CSVは管理LANがある場合だけ同期。書込みはLIVEの明示SYNC後のみ呼ばれる。
 target=env('SUPPORT_SYNC_TARGET');root=Path(env('DEPLOY_ROOT','/srv/deploy')).resolve()
 if not target:raise RuntimeError('rsync方式ではSUPPORT_SYNC_TARGETが必須です')
 host,remote_root=_remote_parts(target); items=[root/'04_Config'/'machine_image_map.csv',root/'03_Drivers'];out=[]
 for src in items:
  if not src.exists():raise RuntimeError(f'同期必須資産がありません: {src}')
  rel=src.relative_to(root); remote_parent=str((Path(remote_root)/rel.parent).as_posix())+'/'
  destination=f'{host}:{remote_parent}'
  cmd=['rsync','-aH','--no-owner','--no-group','--partial','-e',_rsync_ssh(),str(src),destination]
  cp=subprocess.run(cmd,capture_output=True,text=True,timeout=3600)
  if cp.returncode:raise RuntimeError('Driver/CSV同期失敗: '+cp.stderr[-1000:])
  # Directoryは中身を、CSVは単一ファイルをchecksum dry-runで照合する。
  if src.is_dir(): verify=_rsync_verify(str(src),f'{host}:{(Path(remote_root)/rel).as_posix()}/',3600)
  else:
   vcmd=['rsync','-aH','--no-owner','--no-group','--checksum','--dry-run','--itemize-changes','-e',_rsync_ssh(),str(src),destination]
   vp=subprocess.run(vcmd,capture_output=True,text=True,timeout=3600)
   if vp.returncode or vp.stdout.strip():raise RuntimeError('CSV同期後の整合性確認に失敗しました: '+(vp.stderr or vp.stdout)[-1000:])
   verify={'verified':True,'bytes':src.stat().st_size,'sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'delta_count':0}
  out.append({'source':str(src),'destination':destination,'verification':verify})
 return {'synced':out}
def mapping_path():return Path(env('MAPPING_CSV','/srv/deploy/04_Config/machine_image_map.csv'))
def publish_mapping(job):
 p=mapping_path();p.parent.mkdir(parents=True,exist_ok=True);rows=[]
 if p.exists():
  with p.open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
 # Stage2 mapping.py requires these canonical column names. Keep publication output directly consumable by Stage2.
 fields=['案件','メーカー','機種名','FOG Image名','ServerA Image ID','ServerB Image ID','Image Path','版','更新日','承認者','旧版情報','ドライバーフォルダー','有効/無効','備考']
 def g(r,*names):
  for name in names:
   if r.get(name) not in (None,''):return r.get(name,'')
  return ''
 key=(job.get('case',''),job.get('manufacturer',''),job.get('model',''));old=[];driver=''
 for r in rows:
  rkey=(g(r,'案件'),g(r,'メーカー'),g(r,'機種名','型番'))
  if rkey==key:
   old.append(dict(r));driver=g(r,'ドライバーフォルダー','Driver folder')
 cA,cB=client('A','Server A'),client('B','Server B');ia=exact_image(cA,job['image_name']) if cA else None;ib=exact_image(cB,job['image_name']) if cB else None
 if not ia:raise RuntimeError('Server A Imageを解決できません')
 new={'案件':key[0],'メーカー':key[1],'機種名':key[2],'FOG Image名':job['image_name'],'ServerA Image ID':first(ia,'id','imageID'),'ServerB Image ID':first(ib,'id','imageID') if ib else '', 'Image Path':image_rel(ia),'版':job.get('version') or job['image_name'],'更新日':datetime.now().strftime('%Y-%m-%d'),'承認者':job.get('approval',{}).get('approver',''),'旧版情報':' | '.join(g(x,'FOG Image名','Image名') for x in old if g(x,'FOG Image名','Image名')),'ドライバーフォルダー':driver,'有効/無効':'有効','備考':''}
 rows=[r for r in rows if (g(r,'案件'),g(r,'メーカー'),g(r,'機種名','型番'))!=key]+[new]
 backup=p.with_suffix(p.suffix+'.'+datetime.now().strftime('%Y%m%d%H%M%S')+'.bak')
 if p.exists():shutil.copy2(p,backup)
 with p.open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows({k:r.get(k,'') for k in fields} for r in rows)
 return {'path':str(p),'backup':str(backup) if backup.exists() else None,'row':new}
def update(mut):
 with LOCK:
  st=load();j=st.get('job')
  if not isinstance(j,dict):raise RuntimeError('更新ジョブがありません')
  mut(j);j['updated_at']=now();st['job']=j;save(st);return j
def body(h):
 n=int(h.headers.get('Content-Length','0') or 0)
 try:return json.loads((h.rfile.read(n) if n else b'{}').decode())
 except Exception:return {}
class H(BaseHTTPRequestHandler):
 def log_message(self,fmt,*a):print(fmt%a)
 def out(self,code,obj,ctype='application/json; charset=utf-8'):
  b=obj if isinstance(obj,bytes) else (json.dumps(obj,ensure_ascii=False).encode() if 'json' in ctype else str(obj).encode());self.send_response(code);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(b)
 def do_GET(self):
  p=urlparse(self.path).path
  if p=='/':return self.out(200,(BASE/'templates/index.html').read_bytes(),'text/html; charset=utf-8')
  if p=='/static/app.css':return self.out(200,(BASE/'static/app.css').read_bytes(),'text/css; charset=utf-8')
  if p=='/api/status':
   st=load();j=st.get('job');return self.out(200,{'state':st,'dry_run':benv('DRY_RUN',True),'disk':diskinfo(),'owner':env('UPDATE_OWNER'),'replication_mode':env('REPLICATION_MODE','recapture'),'generations_keep':int(env('KEEP_APPROVED_GENERATIONS','2'))})
  if p=='/api/replication/plan':
   try:
    j=load().get('job');return self.out(200,{'ok':True,'plan':replication_plan(j)})
   except Exception as e:return self.out(409,{'ok':False,'error':str(e)})
  return self.out(404,{'error':'not found'})
 def do_POST(self):
  p=urlparse(self.path).path;d=body(self);locked=False
  try:
   if p.startswith('/api/'):
    locked=OP_LOCK.acquire(blocking=False)
    if not locked:raise RuntimeError('別の更新操作を処理中です。完了後に再実行してください')
   op=require_role(self,'approve' if p=='/api/approve' else 'operate')
   if p=='/api/job/create':
    st=load();old=st.get('job')
    if isinstance(old,dict) and old.get('status') not in TERMINAL:
     if not (d.get('replace_existing') is True and s(d.get('replace_confirm'))=='REPLACE'):raise RuntimeError('進行中ジョブがあります。無断で置き換えできません')
     old['status']='ABORTED';old['aborted_at']=now();st.setdefault('history',[]).append(old)
    j=make_job(safe_image_name(s(d.get('image_name'))),op,case=s(d.get('case')),manufacturer=s(d.get('manufacturer')),model=s(d.get('model')),version=s(d.get('version')));st['job']=j;save(st);ensure_jdir(j);audit({'event':'JOB_CREATE','job':j['id'],'operator':op});return self.out(200,{'ok':True,'job':j})
   if p=='/api/precheck/refresh':
    j=load().get('job');c=client('A','Server A');ident=ident_for_master(c);pre=read_precheck(jdir(j)/'precheck.json');ok,errs=validate_precheck(pre,j,ident,max_age_minutes=int(env('PRECHECK_MAX_AGE_MINUTES','120')),sysprep_policy=env('SYSPREP_POLICY','required'))
    def m(x):
     target='PRECHECK_OK' if ok else 'PRECHECK_NG';transition(x,target);x['precheck']={'ok':ok,'errors':errs,'data':pre,'path':str(jdir(x)/'precheck.json'),'verified_identity':ident}
    j=update(m);audit({'event':'PRECHECK','job':j['id'],'ok':ok,'operator':op,'errors':errs});return self.out(200 if ok else 409,{'ok':ok,'errors':errs,'job':j})
   if p=='/api/capture':
    j=load().get('job');
    if j.get('status')!='PRECHECK_OK':raise RuntimeError('PRECHECK_OK以外からCaptureできません')
    c=client('A','Server A');ident=ident_for_master(c);pre=read_precheck(jdir(j)/'precheck.json');pre_ok,pre_errs=validate_precheck(pre,j,ident,max_age_minutes=int(env('PRECHECK_MAX_AGE_MINUTES','120')),sysprep_policy=env('SYSPREP_POLICY','required'))
    if not pre_ok:raise RuntimeError('Capture直前Precheck再検証NG: '+' / '.join(pre_errs))
    if d.get('checked') is not True or s(d.get('confirm'))!=env('CAPTURE_CONFIRM_WORD','CAPTURE'):raise RuntimeError('Capture確認チェックと確認文字が必要です')
    upd=d.get('update_existing') is True
    if upd and s(d.get('overwrite_confirm'))!='OVERWRITE':raise RuntimeError('既存Image更新にはOVERWRITE確認が必要です')
    # DRY-RUN判定より前は読み取り専用のplanだけ。Image作成/割当/Task発行は禁止。
    plan=capture_plan(j,allow_create=benv('AUTO_CREATE_IMAGE',False),update_existing=upd)
    if benv('DRY_RUN',True):audit({'event':'CAPTURE_PLAN','job':j['id'],'operator':op,'plan':plan});return self.out(200,{'ok':True,'dry_run':True,'plan':plan,'message':'DRY-RUN: 外部書込みは行いません'})
    execute_capture_plan(plan)
    def m(x):transition(x,'CAPTURE_QUEUED');x['capture']={**plan,'queued_at':now(),'operator':op}
    j=update(m);audit({'event':'CAPTURE_QUEUED','job':j['id'],'operator':op});return self.out(200,{'ok':True,'job':j})
   if p=='/api/capture/complete':
    j=load().get('job');
    if j.get('status')!='CAPTURE_QUEUED':raise RuntimeError('CAPTURE_QUEUED以外から完了確認できません')
    v=verify_capture(j)
    def m(x):transition(x,'CAPTURE_COMPLETE');x['capture'].update(v)
    j=update(m);audit({'event':'CAPTURE_COMPLETE','job':j['id'],'operator':op,**{k:v[k] for k in v if k!='task'}});return self.out(200,{'ok':True,'job':j})
   if p=='/api/approve':
    if s(d.get('confirm'))!=env('APPROVE_CONFIRM_WORD','APPROVE'):raise RuntimeError('APPROVE確認が必要です')
    def m(x):
     if x.get('status')!='CAPTURE_COMPLETE':raise RuntimeError('CAPTURE_COMPLETE以外から承認できません')
     transition(x,'APPROVED');x['approval']={'approved_at':now(),'approver':op}
    j=update(m);audit({'event':'APPROVED','job':j['id'],'approver':op});return self.out(200,{'ok':True,'job':j})
   if p=='/api/replicate':
    j=load().get('job');
    if j.get('status')!='APPROVED':raise RuntimeError('APPROVED以外から複製できません')
    plan=replication_plan(j)
    if benv('DRY_RUN',True):audit({'event':'REPLICATION_PLAN','job':j['id'],'operator':op,'plan':plan});return self.out(200,{'ok':True,'dry_run':True,'plan':plan,'message':'DRY-RUN: rsync/ファイル複製/CSV更新は行いません'})
    if plan['mode']=='recapture':return self.out(200,{'ok':True,'mode':'recapture','plan':plan})
    if not benv('ENABLE_RSYNC_EXECUTION',False):return self.out(409,{'ok':False,'error':'ENABLE_RSYNC_EXECUTION=falseのため実行しません','plan':plan})
    if s(d.get('confirm'))!=env('SYNC_CONFIRM_WORD','SYNC'):raise RuntimeError('SYNC確認文字が必要です')
    if plan.get('server_b_free_bytes') is not None and plan['server_b_free_bytes']<plan['required_bytes']+int(float(env('MIN_FREE_GB','100'))*1024**3):raise RuntimeError('Server Bの空き容量が不足しています')
    rs=rsync_run(plan);sup=sync_supporting_files()
    def m(x):transition(x,'REPLICATED');x['replication']={'mode':'rsync','completed_at':now(),'plan':plan,'rsync':rs,'support_sync':sup,'operator':op}
    j=update(m);audit({'event':'REPLICATED','job':j['id'],'operator':op,'mode':'rsync'});return self.out(200,{'ok':True,'job':j})
   if p=='/api/replicate/complete':
    if env('REPLICATION_MODE','recapture').lower()!='recapture':raise RuntimeError('手動反映完了APIはREPLICATION_MODE=recaptureの場合だけ使用できます')
    if benv('DRY_RUN',True):return self.out(200,{'ok':True,'dry_run':True,'message':'DRY-RUN: 手動反映完了の状態更新は行いません'})
    def m(x):
     if x.get('status')!='APPROVED':raise RuntimeError('APPROVED以外からB反映完了にできません')
     transition(x,'REPLICATED');x['replication']={'mode':'recapture','completed_at':now(),'note':s(d.get('note')),'operator':op}
    j=update(m);audit({'event':'REPLICATED','job':j['id'],'operator':op,'mode':'recapture'});return self.out(200,{'ok':True,'job':j})
   if p=='/api/b-verify':
    if benv('DRY_RUN',True):return self.out(200,{'ok':True,'dry_run':True,'message':'DRY-RUN: Server B実機検証済み状態へは進めません'})
    if s(d.get('confirm'))!='BVERIFY':raise RuntimeError('BVERIFY確認が必要です')
    def m(x):
     if x.get('status')!='REPLICATED':raise RuntimeError('REPLICATED以外からB検証完了にできません')
     transition(x,'B_VERIFIED');x['replication']['b_verified_at']=now();x['replication']['b_verify_note']=s(d.get('note'));x['replication']['verified_by']=op
    j=update(m);audit({'event':'B_VERIFIED','job':j['id'],'operator':op});return self.out(200,{'ok':True,'job':j})
   if p=='/api/publish':
    j=load().get('job');
    if j.get('status')!='B_VERIFIED':raise RuntimeError('B_VERIFIED以外から通常展開へ公開できません')
    if s(d.get('confirm'))!='PUBLISH':raise RuntimeError('PUBLISH確認が必要です')
    if benv('DRY_RUN',True):return self.out(200,{'ok':True,'dry_run':True,'message':'DRY-RUN: CSV更新は行いません'})
    if not all(s(j.get(x)) for x in ('case','manufacturer','model')):raise RuntimeError('対応表更新には案件・メーカー・型番が必要です')
    pub=publish_mapping(j);post_publish_sync=None
    if env('REPLICATION_MODE','recapture').lower()=='rsync':post_publish_sync=sync_supporting_files()
    def m(x):transition(x,'PUBLISHED');x['publication']={**pub,'post_publish_sync':post_publish_sync,'published_at':now(),'operator':op}
    j=update(m);audit({'event':'PUBLISHED','job':j['id'],'operator':op});return self.out(200,{'ok':True,'job':j})
   if p=='/api/complete':
    if benv('DRY_RUN',True):return self.out(200,{'ok':True,'dry_run':True,'message':'DRY-RUN: ジョブ完了状態へは進めません'})
    def m(x):
     if x.get('status')!='PUBLISHED':raise RuntimeError('PUBLISHED以外から完了できません')
     transition(x,'COMPLETE');x['completed_at']=now()
    j=update(m);audit({'event':'JOB_COMPLETE','job':j['id'],'operator':op});return self.out(200,{'ok':True,'job':j})
   return self.out(404,{'error':'not found'})
  except (RuntimeError,ValueError,FileNotFoundError,FogApiError,subprocess.TimeoutExpired) as e:
   audit({'event':'ERROR','path':p,'error':str(e)});return self.out(409,{'ok':False,'error':str(e)})
  finally:
   if locked:OP_LOCK.release()
def main():ThreadingHTTPServer((env('WEB_BIND','127.0.0.1'),int(env('WEB_PORT','8082'))),H).serve_forever()
if __name__=='__main__':main()
