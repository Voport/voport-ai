"""Chat with the installed local Antigravity CLI (`agy`) without copying credentials."""
import json,shutil,subprocess,sys,threading
from pathlib import Path
from cli_discovery import resolve_binary

def _win_no_window_kwargs():
 if sys.platform!='win32':return {}
 si=subprocess.STARTUPINFO()
 si.dwFlags|=subprocess.STARTF_USESHOWWINDOW
 si.wShowWindow=0
 return {'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0x08000000),'startupinfo':si}

VOICE_PREFIX=(
 "[AI Passport pocket voice card] Reply in the user's language in concise plain text "
 "(no markdown tables, no code blocks unless asked, no tool actions or file edits). "
 "User said:\n"
)

class AntigravityClient:
 def __init__(self,cwd):
  self.cwd=str(Path(cwd).resolve())
  self.conversation_id=None
  self.lock=threading.Lock()

 def chat(self,text,timeout=120):
  with self.lock:
   prompt=text if self.conversation_id else (VOICE_PREFIX+text)
   agy_bin=resolve_binary('agy',env_var='AGY_BIN') or 'agy'
   cmd=[agy_bin,'-p',prompt,'--output-format','json','--disable-slash-commands','--effort','low']
   if self.conversation_id:
    cmd.extend(['--conversation',self.conversation_id])
   p=subprocess.run(cmd,cwd=self.cwd,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=timeout,**_win_no_window_kwargs())
   if p.returncode!=0:
    msg=(p.stderr or p.stdout or '').strip().splitlines()[-1:]
    raise RuntimeError(msg[0] if msg else 'Antigravity CLI request failed')
   payload=None
   for line in reversed(p.stdout.splitlines()):
    line=line.strip()
    if line.startswith('{') and line.endswith('}'):
     try:
      payload=json.loads(line)
      break
     except json.JSONDecodeError:
      continue
   if not payload:
    raise RuntimeError('Antigravity CLI returned no JSON response')
   if payload.get('status')!='SUCCESS':
    raise RuntimeError(str(payload.get('error') or payload.get('status') or 'Antigravity error'))
   cid=payload.get('conversation_id')
   if cid:self.conversation_id=cid
   reply=(payload.get('response') or '').strip()
   return reply or '没有收到文字回复。'
