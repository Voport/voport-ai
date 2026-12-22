"""Read the official local Antigravity /usage panel (quotas + reset times) without sending an AI prompt."""
from datetime import datetime, timedelta
import os, re, select, signal, struct, subprocess, time
try:
    import fcntl, pty, termios
except ImportError:
    fcntl = pty = termios = None
from pathlib import Path

ANSI=re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)')
DELTA_RE=re.compile(r'Refreshes in\s+(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)m)?',re.I)

def format_reset_delta(line,now=None):
 if not line:return '--'
 if 'quota available' in line.lower():return 'Full'
 m=DELTA_RE.search(line)
 if not m or not any(m.groups()):return '--'
 days=int(m.group(1) or 0);hours=int(m.group(2) or 0);mins=int(m.group(3) or 0)
 base=now or datetime.now()
 target=base+timedelta(days=days,hours=hours,minutes=mins)
 if target.date()==base.date():return target.strftime('%H:%M')
 return target.strftime('%m/%d %H:%M')

def parse_panel(raw,now=None):
 text=ANSI.sub('',raw).replace('\r','\n');result={}
 pattern=re.compile(
  r'(Weekly|Five Hour) Limit Remaining\s*\[[^\]]*\]\s*([\d.]+)%(?:[^\n]*\n+\s*(Refreshes in [^\n]+|Quota available))?',
  re.I,
 )
 for name,heading in [('gemini','GEMINI MODELS'),('claude_gpt','CLAUDE AND GPT MODELS')]:
  if heading not in text:continue
  section=text.split(heading,1)[1]
  if name=='gemini':section=section.split('CLAUDE AND GPT MODELS',1)[0]
  item={}
  for window,value,reset_line in pattern.findall(section):
   key='weekly' if window.lower()=='weekly' else 'five_hour'
   item[key]=float(value)
   item[key+'_reset']=format_reset_delta(reset_line.strip() if reset_line else '',now=now)
  if all(k in item and 0<=item[k]<=100 for k in ('weekly','five_hour')):result[name]=item
 if len(result)!=2:raise ValueError('Antigravity quota panel not available or layout changed')
 return result

def parse_usage_json(payload):
 from zoneinfo import ZoneInfo
 if payload.get('status')!='SUCCESS':raise ValueError('Antigravity usage request failed')
 result={}
 for group in payload.get('command',{}).get('data',{}).get('groups',[]):
  name=group.get('name','').lower()
  key='gemini' if name=='gemini models' else 'claude_gpt' if name=='claude and gpt models' else None
  if key is None:continue
  item={}
  for bucket in group.get('buckets',[]):
   window={'weekly':'weekly','5h':'five_hour'}.get(bucket.get('window'))
   if window is None:continue
   fraction=bucket.get('remaining_fraction')
   if bucket.get('disabled'):
    item[window]=-1;item[window+'_reset']='--';continue
   if isinstance(fraction,bool) or not isinstance(fraction,(int,float)) or not 0<=fraction<=1:
    raise ValueError('Invalid remaining quota fraction')
   item[window]=round(fraction*100,4)
   reset=bucket.get('reset_time')
   item[window+'_reset']=datetime.fromisoformat(reset.replace('Z','+00:00')).astimezone(ZoneInfo('Asia/Singapore')).strftime('%m/%d %H:%M') if reset else '--'
  if not all(k in item for k in ('weekly','five_hour')):raise ValueError('Incomplete quota group')
  result[key]=item
 if len(result)!=2:raise ValueError('Missing quota groups')
 return result

def read_usage(cwd,timeout=35):
 import json,sys
 from cli_discovery import resolve_binary
 kw={}
 if sys.platform=='win32':
  si=subprocess.STARTUPINFO()
  si.dwFlags|=subprocess.STARTF_USESHOWWINDOW
  si.wShowWindow=0
  kw={'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0x08000000),'startupinfo':si}
 agy_bin=resolve_binary('agy',env_var='AGY_BIN') or 'agy'
 completed=subprocess.run([agy_bin,'usage','--json'],cwd=str(cwd),stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=timeout,check=True,**kw)
 return parse_usage_json(json.loads(completed.stdout))

if __name__=='__main__':
 import json
 print(json.dumps(read_usage(Path(__file__).resolve().parents[1]/'conversation'),ensure_ascii=False))
