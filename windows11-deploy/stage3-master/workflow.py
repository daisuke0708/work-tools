from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import json, re

IMAGE_RE=re.compile(r'^[A-Za-z0-9._-]{3,80}$')
TERMINAL={'COMPLETE','ABORTED'}
TRANSITIONS={
 'DRAFT':{'PRECHECK_OK','PRECHECK_NG','ABORTED'},
 'PRECHECK_NG':{'PRECHECK_OK','PRECHECK_NG','ABORTED'},
 'PRECHECK_OK':{'PRECHECK_OK','PRECHECK_NG','CAPTURE_QUEUED','ABORTED'},
 'CAPTURE_QUEUED':{'CAPTURE_COMPLETE','ABORTED'},
 'CAPTURE_COMPLETE':{'APPROVED','ABORTED'},
 'APPROVED':{'REPLICATED','ABORTED'},
 'REPLICATED':{'B_VERIFIED','ABORTED'},
 'B_VERIFIED':{'PUBLISHED','ABORTED'},
 'PUBLISHED':{'COMPLETE'},
 'COMPLETE':set(),'ABORTED':set(),
}

def safe_image_name(v:str)->str:
    v=(v or '').strip()
    if not IMAGE_RE.fullmatch(v): raise ValueError('Image名は英数字・._- の3～80文字で指定してください')
    return v

def now_iso()->str: return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')

def normalize_mac(v:str)->str: return re.sub(r'[^0-9A-Fa-f]','',v or '').upper()

def make_job(image_name:str, owner:str, *, case:str='', manufacturer:str='', model:str='', version:str='')->dict:
    image_name=safe_image_name(image_name); now=now_iso()
    return {'id':datetime.now().strftime('%Y%m%d_%H%M%S_%f'),'image_name':image_name,'owner':owner,
      'case':case.strip(),'manufacturer':manufacturer.strip(),'model':model.strip(),'version':version.strip(),
      'status':'DRAFT','created_at':now,'updated_at':now,'precheck':None,'capture':{},'approval':{},'replication':{},'publication':{}}

def transition(job:dict,new_status:str)->None:
    cur=str(job.get('status') or 'DRAFT')
    if new_status not in TRANSITIONS.get(cur,set()): raise ValueError(f'禁止された状態遷移です: {cur} -> {new_status}')
    job['status']=new_status; job['updated_at']=now_iso()

def read_precheck(path:str|Path)->dict:
    p=Path(path)
    if not p.exists(): raise FileNotFoundError(f'precheck.jsonがありません: {p}')
    try: d=json.loads(p.read_text(encoding='utf-8-sig'))
    except Exception as e: raise ValueError(f'precheck.jsonを解析できません: {e}') from e
    if not isinstance(d,dict): raise ValueError('precheck.jsonはJSON objectである必要があります')
    return d

def _parse_time(v):
    try:
        s=str(v or '').replace('Z','+00:00'); dt=datetime.fromisoformat(s)
        if dt.tzinfo is None: dt=dt.astimezone()
        return dt
    except Exception: return None

def validate_precheck(data:dict, job:dict, expected:dict, *, max_age_minutes:int=120, sysprep_policy:str='required')->tuple[bool,list[str]]:
    e=[]
    required=['generated_at','job_id','host_name','host_id','serial','mac','pnp_problem_count','windows_update_complete','office_checked','common_settings_checked','secure_boot','driver_task_present']
    for k in required:
        if k not in data or data.get(k) in (None,''): e.append(f'必須項目 {k} がありません')
    if str(data.get('job_id')) != str(job.get('id')): e.append('precheck.jsonのジョブIDが現在ジョブと一致しません')
    pairs=[('host_name','host_name'),('host_id','host_id'),('serial','serial')]
    for dk,ek in pairs:
        if expected.get(ek) and str(data.get(dk,'')).strip().casefold()!=str(expected.get(ek,'')).strip().casefold(): e.append(f'{dk}が基準PCと一致しません')
    if expected.get('mac') and normalize_mac(str(data.get('mac',''))) != normalize_mac(str(expected.get('mac',''))): e.append('MACが基準PCと一致しません')
    dt=_parse_time(data.get('generated_at'))
    if not dt: e.append('取得日時が不正です')
    else:
        age=(datetime.now(dt.tzinfo)-dt).total_seconds()/60
        if age < -5 or age > max_age_minutes: e.append(f'precheck.jsonが有効期限外です（{age:.0f}分）')
    try:
        if int(data.get('pnp_problem_count',999999)) != 0: e.append('問題デバイスが残っています（承認済み例外機能は未実装）')
    except Exception: e.append('pnp_problem_countが不正です')
    for k,label in [('windows_update_complete','Windows Update'),('office_checked','Office'),('common_settings_checked','共通設定'),('driver_task_present','Driver補完タスク')]:
        if data.get(k) is not True: e.append(f'{label}の確認が完了していません')
    if data.get('driver_apply_requested') is True and data.get('driver_apply_success') is not True: e.append('承認済みDriver適用が完了していません')
    secure=str(data.get('secure_boot','UNKNOWN')).upper()
    if secure=='UNKNOWN': e.append('Secure BootがUNKNOWNです')
    elif secure!='OFF': e.append('Secure BootがOFFではありません')
    policy=(sysprep_policy or 'required').lower()
    # required: Precheck is intentionally performed BEFORE the final Sysprep.
    # Sysprep success must be confirmed by the actual Sysprep log/shutdown and the
    # subsequent PXE Capture sequence; a self-reported precheck flag is not proof.
    if policy=='waiver' and not str(data.get('sysprep_waiver_id','')).strip(): e.append('Sysprepなし運用の承認済みWaiver IDがありません')
    elif policy not in {'required','waiver'}: e.append('SYSPREP_POLICYが不正です')
    return not e,e
