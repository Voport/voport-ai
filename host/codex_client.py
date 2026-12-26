"""Use the installed Codex app-server; never copy account credentials."""
import json,os,shutil,subprocess,sys,threading,queue,time
from pathlib import Path

def resolve_codex_binary():
 from cli_discovery import resolve_binary
 return resolve_binary('codex',env_var='CODEX_BIN') or 'codex'

def _win_no_window_kwargs():
 if sys.platform!='win32':return {}
 si=subprocess.STARTUPINFO()
 si.dwFlags|=subprocess.STARTF_USESHOWWINDOW
 si.wShowWindow=0
 return {'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0x08000000),'startupinfo':si}

class Codex:
 def __init__(self,cwd,codex_home=None):
  codex_bin=resolve_codex_binary()
  env=None
  if codex_home:
   env=dict(os.environ)
   env['CODEX_HOME']=str(Path(codex_home).expanduser())
  self.proc=subprocess.Popen([codex_bin,'app-server'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1,env=env,**_win_no_window_kwargs())
  self.lock=threading.Lock();self.pending={};self.events=queue.Queue();self.counter=0;self.thread_id=None;self.cwd=str(Path(cwd).resolve())
  threading.Thread(target=self.read,daemon=True).start()
  try:
   self.call('initialize',{'clientInfo':{'name':'voport_voice','version':'0.1.0'}},timeout=15)
   self.send({'method':'initialized','params':{}})
  except Exception:
   self.close()
   raise
 def send(self,data):
  with self.lock:self.proc.stdin.write(json.dumps(data)+'\n');self.proc.stdin.flush()
 def read(self):
  try:
   for line in self.proc.stdout:
    d=json.loads(line)
    if 'id' in d and 'method' not in d:
     q=self.pending.get(d['id'])
     if q:q.put(d)
    elif 'id' in d:
     # This companion has no UI for approvals; explicitly reject tool requests.
     self.send({'id':d['id'],'error':{'code':-32601,'message':'Voice companion supports conversation only; use the Mac for approvals.'}})
    else:self.events.put(d)
  finally:
   for q in list(self.pending.values()):q.put({'error':{'message':'Codex server disconnected'}})
 def call(self,method,params,timeout=45):
  with self.lock:
   self.counter+=1;i=self.counter;q=queue.Queue();self.pending[i]=q
  try:
   self.send({'id':i,'method':method,'params':params});r=q.get(timeout=timeout)
   if 'error' in r:raise RuntimeError(r['error'].get('message','Codex error'))
   return r['result']
  finally:self.pending.pop(i,None)
 def usage(self):return self.call('account/rateLimits/read',{},timeout=20)
 def account(self):return self.call('account/read',{},timeout=10)
 def chat(self,text):
  if self.thread_id is None:
   models=self.call('model/list',{'limit':100})['data']
   selected=next((m for m in models if m.get('isDefault')),models[0] if models else None)
   if selected is None:raise RuntimeError('No available Codex model')
   r=self.call('thread/start',{'model':selected['model'],'cwd':self.cwd,'ephemeral':True,'sandbox':'read-only','approvalPolicy':'never',
    'developerInstructions':'This is a USB voice conversation companion. Reply in the user language, in concise plain text. Do not use tools or perform computer actions. Do not read files. Discuss requested actions and tell the user to use Codex on the Mac for execution.'})
   self.thread_id=r['thread']['id']
  r=self.call('turn/start',{'threadId':self.thread_id,'input':[{'type':'text','text':text,'text_elements':[]}]})
  turn_id=r['turn']['id'];answers=[];deadline=time.monotonic()+180
  while time.monotonic()<deadline:
   e=self.events.get(timeout=max(.1,deadline-time.monotonic()));p=e.get('params',{})
   if p.get('threadId')!=self.thread_id:continue
   if p.get('turnId') not in (None,turn_id):continue
   if e.get('method')=='item/completed':
    item=p.get('item',{})
    if item.get('type')=='agentMessage':answers.append(item.get('text',''))
   if e.get('method')=='turn/completed' and p.get('turn',{}).get('id')==turn_id:
    t=p['turn']
    if t.get('status')=='failed':raise RuntimeError((t.get('error') or {}).get('message','Turn failed'))
    return '\n'.join(answers).strip() or '没有收到文字回复。'
  raise TimeoutError('Codex response timed out')
 def close(self):
  self.proc.terminate()
  try:self.proc.wait(timeout=5)
  except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait()

def format_unix_reset(ts,now=None):
 if not isinstance(ts,(int,float)) or ts<=0:return '--'
 from datetime import datetime
 base=now or datetime.now()
 target=datetime.fromtimestamp(ts)
 if target.date()==base.date():return target.strftime('%H:%M')
 return target.strftime('%m/%d %H:%M')

def codex_quota_summary(data,now=None):
 r=(data or {}).get('rateLimits') or {}
 w=r.get('primary') or {}
 used=w.get('usedPercent')
 pct=int(round(max(0,min(100,100-used)))) if isinstance(used,(int,float)) else None
 rst=format_unix_reset(w.get('resetsAt'),now=now)
 if pct==100 and rst=='--':rst='Full'
 return pct,rst

def quota_text(data):
 r=data.get('rateLimits') or {};rows=[]
 for name in ('primary','secondary'):
  w=r.get(name)
  if not w:continue
  minutes=w.get('windowDurationMins');label='Week' if minutes==10080 else '5h' if minutes==300 else str(minutes)+'m' if minutes else 'Quota'
  used=w.get('usedPercent')
  if not isinstance(used,(int,float)):continue
  rows.append(f'{label}: {max(0,min(100,100-used)):.0f}% left')
 return ' | '.join(rows) or 'Quota unavailable'
