#!/usr/bin/env python3
"""Wireless (Wi-Fi TCP + UDP discovery) or USB push-to-talk -> Whisper -> Codex / Antigravity chat input box."""
import argparse,concurrent.futures,hashlib,os,queue,socket,struct,subprocess,tempfile,threading,time,wave
from pathlib import Path
from wire import *
from asr import create_asr
from codex_client import Codex,codex_quota_summary,quota_text
from chat_injector import MacChatInjector,PermissionRequiredError
from render import Renderer
from antigravity_usage import read_usage

ROOT=Path(__file__).resolve().parents[1]
DEFAULT_TCP_PORT=8765
DEFAULT_DISCOVER_PORT=8766
MAX_RECORD_SECONDS=180
MAX_AUDIO_BYTES=16000*2*(MAX_RECORD_SECONDS+5)
AGENT_NAMES={AGENT_CODEX:'Codex',AGENT_ANTIGRAVITY:'Antigravity'}

def local_lan_ips():
 ips=[]
 try:
  out=subprocess.check_output(['ifconfig'],stdin=subprocess.DEVNULL,text=True,timeout=2)
  for line in out.splitlines():
   s=line.strip()
   if s.startswith('inet '):
    ip=s.split()[1]
    if not ip.startswith('127.') and not ip.startswith('169.254.'):ips.append(ip)
 except Exception:pass
 return ips

def parse_hello(data,expected_mac=None):
 text=data.decode('ascii','strict')
 if text=='passport-voice/0.1':return ('0.1',None)
 if text.startswith('passport-voice/0.2;'):
  mac=text.split(';',1)[1].strip().lower()
  if not mac:raise RuntimeError('Empty device MAC in hello')
  if expected_mac and mac!=expected_mac.lower():
   raise RuntimeError(f'Rejected unexpected device MAC: {mac}')
  return ('0.2',mac)
 raise RuntimeError(f'Unexpected firmware version: {text!r}')

def handle_discovery_probe(payload,tcp_port,expected_mac=None):
 try:text=payload.decode('ascii','strict').strip()
 except UnicodeDecodeError:return None
 if not text.startswith('APV1_DISC'):return None
 parts=text.split()
 mac=parts[1].lower() if len(parts)>=2 else ''
 if expected_mac and mac!=expected_mac.lower():return None
 return f'APV1_HERE {tcp_port}\n'.encode('ascii')

def format_telemetry(codex_snapshot,ag_snapshot,now=None):
 cx_pct,cx_rst=codex_quota_summary(codex_snapshot,now=now)
 cx_s=str(cx_pct) if cx_pct is not None else '-1'
 def grp(name):
  if ag_snapshot and name in ag_snapshot:
   g=ag_snapshot[name]
   return (
    str(int(round(max(0,min(100,g['weekly']))))),
    g.get('weekly_reset') or '--',
    str(int(round(max(-1,min(100,g['five_hour']))))),
    g.get('five_hour_reset') or '--',
   )
  return ('-1','--','-1','--')
 g_wk,g_wk_r,g_5h,g_5h_r=grp('gemini')
 c_wk,c_wk_r,c_5h,c_5h_r=grp('claude_gpt')
 return f'{cx_s}|{cx_rst}|{g_wk}|{g_wk_r}|{g_5h}|{g_5h_r}|{c_wk}|{c_wk_r}|{c_5h}|{c_5h_r}'

class SerialTransport:
 def __init__(self,port,serial_number):
  import serial
  from serial.tools import list_ports
  matches=[p for p in list_ports.comports() if p.device==port and p.vid==0x303a and p.serial_number and p.serial_number.lower()==serial_number.lower()]
  if len(matches)!=1:raise RuntimeError('Selected USB port does not match the backed-up Espressif device')
  self.serial=serial.Serial();self.serial.port=port;self.serial.baudrate=460800;self.serial.timeout=.1;self.serial.write_timeout=1;self.serial.exclusive=True
  self.serial.dtr=False;self.serial.rts=False;self.serial.open()
 def is_connected(self):return True
 def read(self,size=2048):return self.serial.read(size)
 def write(self,data):self.serial.write(data)
 def close(self):self.serial.close()
 def describe(self):return f'USB serial {self.serial.port}'

class WirelessTransport:
 def __init__(self,bind_host='0.0.0.0',tcp_port=DEFAULT_TCP_PORT,discover_port=DEFAULT_DISCOVER_PORT,device_mac=None,on_reset=None):
  self.bind_host=bind_host;self.device_mac=device_mac.lower() if device_mac else None
  self.on_reset=on_reset;self.lock=threading.RLock();self.stop=threading.Event();self.client=None;self.peer=None
  self.server=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
  self.server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
  self.server.bind((bind_host,tcp_port));self.server.listen(2);self.server.settimeout(.1)
  self.tcp_port=self.server.getsockname()[1]
  self.udp=None;self.discover_port=discover_port
  if discover_port is not None:
   self.udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
   self.udp.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
   try:self.udp.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEPORT,1)
   except (AttributeError,OSError):pass
   self.udp.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
   self.udp.bind((bind_host,discover_port));self.udp.settimeout(.25)
   self.discover_port=self.udp.getsockname()[1]
   threading.Thread(target=self._discover_loop,daemon=True).start()
 def _discover_loop(self):
  while not self.stop.is_set():
   try:data,addr=self.udp.recvfrom(128)
   except socket.timeout:continue
   except OSError:break
   reply=handle_discovery_probe(data,self.tcp_port,self.device_mac)
   if reply:
    try:
     self.udp.sendto(reply,addr)
     print(f'Discovery probe from {addr[0]} -> replied TCP :{self.tcp_port}',flush=True)
    except OSError:pass
 def _drop_client(self):
  with self.lock:
   c=self.client;peer=self.peer;self.client=None;self.peer=None
  if c is not None:
   try:c.close()
   except OSError:pass
   if peer:print(f'Wireless device disconnected: {peer[0]}:{peer[1]}',flush=True)
   if self.on_reset:self.on_reset()
 def _accept_pending(self):
  try:conn,addr=self.server.accept()
  except socket.timeout:return
  except OSError:return
  try:
   conn.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
   conn.setsockopt(socket.SOL_SOCKET,socket.SO_KEEPALIVE,1)
   conn.settimeout(.1)
  except OSError:pass
  self._drop_client()
  with self.lock:self.client=conn;self.peer=addr
  print(f'Wireless device connected: {addr[0]}:{addr[1]}',flush=True)
 def is_connected(self):
  with self.lock:return self.client is not None
 def read(self,size=2048):
  self._accept_pending()
  with self.lock:c=self.client
  if c is None:return b''
  try:
   data=c.recv(size)
   if not data:self._drop_client();return b''
   return data
  except socket.timeout:return b''
  except OSError:self._drop_client();return b''
 def write(self,data):
  with self.lock:c=self.client
  if c is None:return
  try:c.sendall(data)
  except OSError:self._drop_client()
 def close(self):
  self.stop.set();self._drop_client()
  for s in (self.server,self.udp):
   if s is not None:
    try:s.close()
    except OSError:pass
 def describe(self):
  ips=', '.join(local_lan_ips()) or 'LAN IP unavailable'
  disc=f'UDP :{self.discover_port}' if self.udp else 'UDP off'
  mac=f' (allowed MAC {self.device_mac})' if self.device_mac else ''
  return f'Wi-Fi TCP :{self.tcp_port} / {disc} | Mac LAN IPs: {ips}{mac}'

class Bridge:
 def __init__(self,transport,device_mac=None,auto_send=False,injector=None,asr_engine='auto',asr=None,hotwords_path=None):
  self.transport=transport;self.device_mac=device_mac.lower() if device_mac else None
  self.auto_send=bool(auto_send)
  self.write_lock=threading.RLock();self.parser=Parser();self.render=Renderer()
  self.codex_lock=threading.Lock();self.usage_lock=threading.Lock()
  self._usage_inflight_lock=threading.Lock();self._usage_inflight=False;self._usage_notify_pending=False
  self.usage_retries=2;self.usage_retry_delay=1.0
  self.codex=None
  try:self.codex=self._new_codex()
  except Exception as exc:print(f'Codex startup init warning ({type(exc).__name__}: {exc})',flush=True)
  self.injector=injector or MacChatInjector()
  self.asr=asr or create_asr(ROOT,engine=asr_engine,hotwords_path=hotwords_path)
  self.agent=AGENT_CODEX;self.talk_agent=AGENT_CODEX
  mode_hint='松开自动输入并发送' if self.auto_send else '松开输入聊天框\n按 OK 键发送内容'
  self.agent_pages={
   AGENT_CODEX:self.render.pages(f'Codex 语音输入就绪\n\n按住下键说话，{mode_hint}\n按住上键返回首页'),
   AGENT_ANTIGRAVITY:self.render.pages(f'Antigravity 语音输入就绪\n\n按住下键说话，{mode_hint}\n按住上键返回首页'),
  }
  self.agent_page_idx={AGENT_CODEX:0,AGENT_ANTIGRAVITY:0}
  self.drafts={AGENT_CODEX:[],AGENT_ANTIGRAVITY:[]}
  self.image_seq=0;self.acks={};self.busy=False;self.audio=None;self.expected=0;self.bad=False;self.started=0
  self.pool=concurrent.futures.ThreadPoolExecutor(max_workers=1)
  self.usage_pool=concurrent.futures.ThreadPoolExecutor(max_workers=1)
  self.jobs=queue.Queue();self.online=False;self.stop=threading.Event()
  self.last_audio=0;self.usage_snapshot=None;self.ag_usage=None
 @property
 def pages(self):return self.agent_pages[self.agent]
 @pages.setter
 def pages(self,val):self.agent_pages[self.agent]=val
 @property
 def page(self):return self.agent_page_idx[self.agent]
 @page.setter
 def page(self,val):self.agent_page_idx[self.agent]=val
 def reset_link(self):
  self.online=False;self.audio=None;self.parser=Parser()
  for ev in list(self.acks.values()):ev.set()
  self.acks.clear()
 def send(self,kind,seq=0,data=b''):
  with self.write_lock:self.transport.write(encode(kind,seq,data))
 def status(self,text):self.send(STATUS,data=text.encode('ascii','replace')[:95])
 def show(self,agent=None):
  target=self.agent if agent is None else agent
  with self.write_lock:
   self.image_seq+=1;seq=self.image_seq
   data=self.agent_pages[target][self.agent_page_idx[target]]
   event=threading.Event();self.acks[seq]=event
   self.send(IMAGE_BEGIN,seq)
   for offset in range(0,len(data),384):self.send(IMAGE_CHUNK,seq,struct.pack('<H',offset)+data[offset:offset+384])
   self.send(IMAGE_END,seq,struct.pack('<I',checksum(data)))
  if not event.wait(5) or not self.online:raise RuntimeError('Device did not acknowledge screen page')
  self.acks.pop(seq,None)
 def _new_codex(self):
  return Codex(ROOT/'conversation')
 def _close_codex(self):
  c=getattr(self,'codex',None)
  if c is not None:
   try:c.close()
   except Exception:pass
   self.codex=None
 def _fetch_codex_usage(self):
  retries=max(1,int(getattr(self,'usage_retries',2)))
  delay=float(getattr(self,'usage_retry_delay',1.0))
  lock=getattr(self,'codex_lock',None)
  ctx=lock if lock is not None else threading.Lock()
  with ctx:
   last_exc=None
   for attempt in range(retries):
    try:
     if getattr(self,'codex',None) is None:
      self.codex=self._new_codex()
     return self.codex.usage()
    except Exception as exc:
     last_exc=exc
     self._close_codex()
     if attempt+1<retries and delay>0:
      time.sleep(delay)
   raise last_exc
 def _fetch_ag_usage(self):
  retries=max(1,int(getattr(self,'usage_retries',2)))
  delay=float(getattr(self,'usage_retry_delay',1.0))
  reader=getattr(self,'_ag_reader',read_usage)
  last_exc=None
  for attempt in range(retries):
   try:
    return reader(ROOT/'conversation')
   except Exception as exc:
    last_exc=exc
    if attempt+1<retries and delay>0:
     time.sleep(delay)
  raise last_exc
 def _send_telemetry(self):
  snap=self.usage_snapshot;ag_snap=self.ag_usage
  cx_pct,_=codex_quota_summary(snap)
  cx=f"{cx_pct}%" if cx_pct is not None else '--'
  ag=f"{ag_snap['gemini']['weekly']:.0f}%" if ag_snap else '--'
  self.send(QUOTA,data=f"Codex {cx} | AG {ag}".encode())
  self.send(TELEMETRY,data=format_telemetry(snap,ag_snap).encode('ascii','replace'))
 def _consume_notify_pending(self):
  lock=getattr(self,'_usage_inflight_lock',None)
  if lock is None:return False
  with lock:
   val=bool(getattr(self,'_usage_notify_pending',False))
   self._usage_notify_pending=False
   return val
 def _trigger_usage(self,notify_refreshed=False):
  lock=getattr(self,'_usage_inflight_lock',None)
  pool=getattr(self,'usage_pool',None)
  if lock is None or pool is None:
   self.usage(send=True,notify_refreshed=notify_refreshed)
   return
  with lock:
   if self._usage_inflight:
    if notify_refreshed:self._usage_notify_pending=True
    return
   self._usage_inflight=True
   self._usage_notify_pending=bool(notify_refreshed)
  def _run():
   try:
    self.usage(send=True,notify_refreshed=False)
   except Exception as exc:
    print(f'Quota refresh worker error: {type(exc).__name__}: {exc}',flush=True)
   finally:
    with lock:
     self._usage_inflight=False
     self._usage_notify_pending=False
  pool.submit(_run)
 def usage(self,send=True,notify_refreshed=False):
  lock=getattr(self,'usage_lock',None)
  ctx=lock if lock is not None else threading.Lock()
  with ctx:
   cx_ok=False;ag_ok=False
   try:
    data=self._fetch_codex_usage();self.usage_snapshot=data;cx_ok=True
    print('Quota updated:',quota_text(data),flush=True)
   except Exception as exc:
    detail=f': {str(exc)[:160]}' if str(exc) else ''
    kept='; keeping last snapshot' if self.usage_snapshot is not None else ''
    print(f'Codex quotas unavailable ({type(exc).__name__}{detail}){kept}',flush=True)
   try:
    self.ag_usage=self._fetch_ag_usage();ag_ok=True
    print('Antigravity quotas updated:',self.ag_usage,flush=True)
   except Exception as exc:
    detail=''
    if isinstance(exc,subprocess.CalledProcessError):
     lines=(exc.stderr or exc.stdout or '').strip().splitlines()
     if lines:detail=f': {lines[-1][:160]}'
    elif str(exc):
     detail=f': {str(exc)[:160]}'
    kept='; keeping last snapshot' if self.ag_usage is not None else ''
    print(f'Antigravity quotas unavailable ({type(exc).__name__}{detail}){kept}',flush=True)
   notify=bool(notify_refreshed) or self._consume_notify_pending()
   if send and getattr(self,'online',True):
    self._send_telemetry()
    if notify and not getattr(self,'busy',False):
     if cx_ok or ag_ok:self.status('Quotas refreshed')
     elif self.usage_snapshot is not None or self.ag_usage is not None:self.status('Quotas cached (retry later)')
     else:self.status('Quotas unavailable')
 def ready(self):self.send(READY,data=bytes([not self.busy]))
 def transcribe(self,pcm):
  return self.asr.transcribe(pcm)
 def submit_chat(self,agent=AGENT_CODEX):
  name=AGENT_NAMES.get(agent,'Codex')
  try:
   self.status(f'Sending {name}...')
   result=self.injector.submit(agent)
   draft_list=self.drafts.get(agent,[])
   sent_text='\n'.join(draft_list) if draft_list else ''
   draft_list.clear()
   print(f'Submitted in {name} ({result.app_name}, strategy={result.focus_strategy})',flush=True)
   body=f'已发送给 {name}：\n\n{sent_text}' if sent_text else f'已触发 {name} 发送当前聊天框内容'
   self.agent_pages[agent]=self.render.pages(body)
   self.agent_page_idx[agent]=0;self.show(agent)
   self.status(f'Ready: Sent {name}')
  except PermissionRequiredError as e:
   print(f'Accessibility permission required for {name}: {e}',flush=True)
   self.status('Need Accessibility perm')
   self.agent_pages[agent]=self.render.pages(str(e))
   self.agent_page_idx[agent]=0
   try:self.show(agent)
   except Exception:pass
  except Exception as e:
   print(f'Submit to {name} failed: {e}',flush=True)
   self.status('Send failed; try again')
   self.agent_pages[agent]=self.render.pages(f'发送给 {name} 失败：\n'+str(e))
   self.agent_page_idx[agent]=0
   try:self.show(agent)
   except Exception:pass
  finally:
   self.busy=False;self.ready()
 def talk(self,pcm,agent=AGENT_CODEX):
  name=AGENT_NAMES.get(agent,'Codex')
  text=''
  duration_ms=int(round(len(pcm)/32.0))
  pcm_hash=hashlib.sha256(pcm).hexdigest()[:8]
  try:
   self.status('Transcribing speech...');text=self.transcribe(pcm)
   self.agent_pages[agent]=self.render.pages(f'识别文字：\n{text}\n\n正在输入到 {name} 聊天框…')
   self.agent_page_idx[agent]=0;self.show(agent);self.status(f'Typing -> {name}...')
   result=self.injector.inject(agent,text,auto_send=self.auto_send)
   asr_stats=getattr(self.asr,'last_stats',None) or {}
   stat_s=f", asr={asr_stats.get('elapsed_ms','?')}ms/seg={asr_stats.get('segments','?')}" if asr_stats else ''
   print(f'Injected into {name} ({result.app_name}, strategy={result.focus_strategy}, verified={result.paste_verified}, {duration_ms}ms{stat_s}, pcm={pcm_hash}): {text}',flush=True)
   if self.auto_send:
    self.drafts.setdefault(agent,[]).clear()
    self.agent_pages[agent]=self.render.pages(f'已输入并发送给 {name}：\n\n{text}')
    self.agent_page_idx[agent]=0;self.show(agent)
    self.status(f'Ready: Sent {name}')
   else:
    self.drafts.setdefault(agent,[]).append(text)
    self.agent_pages[agent]=self.render.pages(f'已输入 {name} 聊天框：\n{text}\n\n按 OK 发送 / 按住下键补充')
    self.agent_page_idx[agent]=0;self.show(agent)
    self.status('Ready: Press OK to send')
  except PermissionRequiredError as e:
   print(f'Accessibility permission required for {name}: {e}',flush=True)
   self.status('Need Accessibility perm')
   detail=f'{e}\n\n识别文字：\n{text}' if text else str(e)
   self.agent_pages[agent]=self.render.pages(detail)
   self.agent_page_idx[agent]=0
   try:self.show(agent)
   except Exception:pass
  except Exception as e:
   print(f'Voice input to {name} failed: {e}',flush=True)
   self.status('Input failed; try again')
   detail=f'输入到 {name} 失败：\n{e}'+(f'\n\n识别文字：\n{text}' if text else '')
   self.agent_pages[agent]=self.render.pages(detail)
   self.agent_page_idx[agent]=0
   try:self.show(agent)
   except Exception:pass
  finally:
   self.busy=False;self.ready()
 def handle(self,kind,seq,data):
  if kind==ACK:
   event=self.acks.get(seq)
   if event and data==b'\x01':
    event.set();print('Device screen page acknowledged:',seq,flush=True)
  elif kind==HELLO:
   try:ver,mac=parse_hello(data,self.device_mac)
   except RuntimeError as e:
    print(e,flush=True)
    if hasattr(self.transport,'_drop_client'):self.transport._drop_client()
    return
   if not self.online:
    self.online=True;self.send(PING);self.ready();self.jobs.put('hello')
    print(f'Device firmware connected: {ver}'+(f' ({mac})' if mac else ''),flush=True)
  elif kind==SELECT_AGENT and len(data)==1 and data[0] in (AGENT_CODEX,AGENT_ANTIGRAVITY):
   self.agent=data[0]
   print(f'Active AI agent selected: {AGENT_NAMES[self.agent]}',flush=True)
   if not self.busy:self.jobs.put(('select',self.agent))
  elif kind==START:
   if self.busy:self.audio=None;return
   if len(data)==1 and data[0] in (AGENT_CODEX,AGENT_ANTIGRAVITY):self.agent=data[0]
   self.talk_agent=self.agent
   self.audio=bytearray();self.expected=0;self.bad=False;self.started=seq;self.last_audio=time.monotonic()
  elif kind==AUDIO and self.audio is not None:
   if seq!=self.expected or len(data)%2 or len(self.audio)+len(data)>MAX_AUDIO_BYTES:self.bad=True
   else:self.audio.extend(data)
   self.expected=seq+1;self.last_audio=time.monotonic()
  elif kind==END and self.audio is not None:
   audio=self.audio;self.audio=None
   if seq!=self.started or data not in (b'\0',b'\2') or self.bad:self.status('Audio transfer error; retry');self.ready();return
   self.busy=True;self.ready();self.pool.submit(self.talk,bytes(audio),self.talk_agent)
  elif kind==SUBMIT:
   if self.busy:return
   if len(data)==1 and data[0] in (AGENT_CODEX,AGENT_ANTIGRAVITY):self.agent=data[0]
   self.busy=True;self.ready();self.pool.submit(self.submit_chat,self.agent)
  elif kind==QUOTA_REQUEST:self.jobs.put('quota_page')
  elif kind==PAGE and not self.busy and data in (b'\x01',b'\xff'):
   direction=1 if data==b'\1' else -1;self.jobs.put(direction)
 def work(self):
  while not self.stop.is_set():
   try:job=self.jobs.get(timeout=.5)
   except queue.Empty:continue
   if not self.online:continue
   try:
    if job=='hello':
     self.show();self.status('Online');self.ready()
     if self.usage_snapshot is not None or self.ag_usage is not None:
      self._send_telemetry()
     self._trigger_usage(notify_refreshed=False)
    elif isinstance(job,tuple) and job[0]=='select' and not self.busy:
     ag=job[1];self.show(ag);self.status(f'{AGENT_NAMES[ag]} ready');self.ready()
    elif job in ('usage','quota_page'):
     self._trigger_usage(notify_refreshed=(job=='quota_page'))
    elif isinstance(job,int) and not self.busy:
     pages=self.agent_pages[self.agent]
     if len(pages)>1:
      self.agent_page_idx[self.agent]=(self.agent_page_idx[self.agent]+job)%len(pages)
     else:
      self.agent_page_idx[self.agent]=0
     self.show();self.status(f'Page {self.agent_page_idx[self.agent]+1}/{len(pages)}')
   except Exception:
    if self.online:self.status('Display transfer failed')
 def _warmup_asr(self):
  try:
   t0=time.monotonic();self.asr.warmup()
   print(f'ASR ready ({self.asr.name}, loaded in {time.monotonic()-t0:.2f}s)',flush=True)
  except Exception as exc:
   print(f'ASR warmup warning: {exc}',flush=True)
 def run(self):
  threading.Thread(target=self.work,daemon=True).start();ping=0;usage=time.monotonic()
  print(f'Bridge running ({self.transport.describe()}). Hold DOWN to dictate, press OK to send, hold UP for home (auto_send={self.auto_send}); Ctrl-C stops. No recordings are retained.',flush=True)
  print(f'ASR engine: {self.asr.name}',flush=True)
  threading.Thread(target=self._warmup_asr,daemon=True).start()
  self._trigger_usage(notify_refreshed=False)
  try:
   trusted=self.injector.check_permission()
   print(f'macOS Accessibility permission: {"granted" if trusted else "NOT granted (fallback to clipboard until enabled)"}',flush=True)
  except Exception as exc:
   print(f'macOS Accessibility check skipped: {exc}',flush=True)
  try:
   while True:
    chunk=self.transport.read(2048)
    if chunk:
     for f in self.parser.feed(chunk):self.handle(*f)
    now=time.monotonic()
    if self.transport.is_connected() and now-ping>2:
     self.send(PING)
     if self.online and self.audio is None:self.ready()
     ping=now
    if self.online and now-usage>60:self.jobs.put('usage');usage=now
    if self.audio is not None and now-self.last_audio>3:self.audio=None;self.status('Recording interrupted');self.ready()
  finally:
   self.stop.set();self.transport.close();self._close_codex()
   self.pool.shutdown(wait=False,cancel_futures=True)
   self.usage_pool.shutdown(wait=False,cancel_futures=True)

if __name__=='__main__':
 p=argparse.ArgumentParser()
 p.add_argument('--wireless',action='store_true',help='Run Wi-Fi TCP + UDP discovery bridge (default when --port is omitted)')
 p.add_argument('--bind',default='0.0.0.0')
 p.add_argument('--tcp-port',type=int,default=DEFAULT_TCP_PORT)
 p.add_argument('--discover-port',type=int,default=DEFAULT_DISCOVER_PORT)
 p.add_argument('--device-mac',default=None,help='Allow only this AI Passport MAC address')
 p.add_argument('--port',default=None,help='Optional legacy USB serial port')
 p.add_argument('--serial-number',default=None,help='Device serial / MAC address')
 p.add_argument('--auto-send',action='store_true',help='Also press Enter after inserting text into the chat box')
 p.add_argument('--asr',choices=['auto','sensevoice','whisper'],default='auto',help='Offline speech recognition engine')
 p.add_argument('--hotwords',default=None,help='Optional path to custom hotwords.json')
 a=p.parse_args()
 (ROOT/'conversation').mkdir(exist_ok=True)
 mac=a.device_mac or a.serial_number
 if a.port and not a.wireless:
  if not mac:raise SystemExit('--serial-number is required with --port')
  bridge=Bridge(SerialTransport(a.port,mac),device_mac=mac,auto_send=a.auto_send,asr_engine=a.asr,hotwords_path=a.hotwords)
 else:
  holder={}
  transport=WirelessTransport(a.bind,a.tcp_port,a.discover_port,device_mac=mac,on_reset=lambda:holder.get('b') and holder['b'].reset_link())
  bridge=Bridge(transport,device_mac=mac,auto_send=a.auto_send,asr_engine=a.asr,hotwords_path=a.hotwords);holder['b']=bridge
 try:bridge.run()
 except KeyboardInterrupt:pass
