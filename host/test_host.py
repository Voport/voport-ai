from datetime import datetime
import queue,socket,struct,random,time,unittest
from wire import *
from codex_client import codex_quota_summary,quota_text
from render import Renderer

class WireTests(unittest.TestCase):
 def test_fragmented_frames_and_corruption(self):
  rng=random.Random(5);p=Parser();wanted=[];stream=bytearray(b'boot logs\n')
  for n in range(513):
   data=bytes(rng.randrange(256) for _ in range(n));stream.extend(encode(AUDIO,n,data));wanted.append((AUDIO,n,data))
  actual=[]
  while stream:
   n=rng.randrange(1,600);actual.extend(p.feed(stream[:n]));del stream[:n]
  self.assertEqual(actual,wanted)
  damaged=bytearray(encode(AUDIO,42,b'hello'));damaged[-1]^=1
  self.assertEqual(p.feed(damaged+encode(END,43)),[(END,43,b'')])
 def test_bounds(self):
  with self.assertRaises(ValueError):encode(AUDIO,0,bytes(513))
  p=Parser();p.feed(b'APV1'+struct.pack('<BIHI',3,0,65535,0)+bytes(100000));self.assertLessEqual(len(p.buffer),3)
 def test_quota_missing_and_windows(self):
  self.assertEqual(quota_text({}),'Quota unavailable')
  self.assertEqual(quota_text({'rateLimits':{'primary':{'usedPercent':92,'windowDurationMins':10080}}}),'Week: 8% left')
  now=datetime(2026,11,27,18,0,0)
  ts=int(datetime(2026,11,30,19,58,0).timestamp())
  self.assertEqual(codex_quota_summary({'rateLimits':{'primary':{'usedPercent':100,'resetsAt':ts}}},now=now),(0,'11/30 19:58'))
 def test_chinese_pages(self):
  try:
   r=Renderer()
  except OSError as exc:
   self.skipTest(f'Renderer font unavailable in this environment: {exc}')
  pages=r.pages('你好，这是语音测试。\n'+('你好 Codex！'*100));self.assertGreater(len(pages),1)
  for p in pages:self.assertEqual(len(p),4576)
  self.assertTrue(any(pages[0]));r.preview(pages[0],'/tmp/passport-page-preview.png')

class AudioStateTests(unittest.TestCase):
 def bridge(self):
  from bridge import Bridge
  class Pool:
   def __init__(self):self.calls=[]
   def submit(self,*a):self.calls.append(a)
  b=object.__new__(Bridge);b.busy=False;b.audio=None;b.agent=AGENT_CODEX;b.talk_agent=AGENT_CODEX
  b.statuses=[];b.status=b.statuses.append;b.ready=lambda:None;b.pool=Pool();b.talk=lambda p,a:None;b.submit_chat=lambda a:None;b.jobs=queue.Queue()
  return b
 def test_incomplete_audio_is_never_sent(self):
  b=self.bridge();b.handle(START,7,b'');b.handle(AUDIO,1,bytes(512));b.handle(END,7,b'\0')
  self.assertFalse(b.pool.calls);self.assertIn('error',b.statuses[0])
 def test_recording_limit_and_valid_audio(self):
  b=self.bridge();b.handle(START,8,bytes([AGENT_ANTIGRAVITY]));b.handle(AUDIO,0,bytes(512));b.handle(END,8,b'\2')
  self.assertEqual(len(b.pool.calls),1);self.assertEqual(b.pool.calls[0][2],AGENT_ANTIGRAVITY);self.assertTrue(b.busy)
 def test_long_recording_up_to_180s_accepted_and_over_limit_rejected(self):
  from bridge import MAX_AUDIO_BYTES
  b=self.bridge();b.handle(START,10,bytes([AGENT_CODEX]))
  # Simulate already buffered 179s of PCM, then 1 more valid 512-byte frame -> accepted
  b.audio=bytearray(16000*2*179);b.expected=100
  b.handle(AUDIO,100,bytes(512));b.handle(END,10,b'\0')
  self.assertEqual(len(b.pool.calls),1)
  b2=self.bridge();b2.handle(START,11,bytes([AGENT_CODEX]))
  b2.audio=bytearray(MAX_AUDIO_BYTES);b2.expected=200
  b2.handle(AUDIO,200,bytes(512));b2.handle(END,11,b'\0')
  self.assertFalse(b2.pool.calls)
 def test_select_agent_switches_active_target(self):
  b=self.bridge();b.handle(SELECT_AGENT,0,bytes([AGENT_ANTIGRAVITY]))
  self.assertEqual(b.agent,AGENT_ANTIGRAVITY)
  self.assertEqual(b.jobs.get_nowait(),('select',AGENT_ANTIGRAVITY))
 def test_wrong_end_session_is_rejected(self):
  b=self.bridge();b.handle(START,8,b'');b.handle(AUDIO,0,bytes(512));b.handle(END,9,b'\0');self.assertFalse(b.pool.calls)
 def test_submit_frame_dispatches_submit_chat(self):
  b=self.bridge();b.handle(SUBMIT,0,bytes([AGENT_ANTIGRAVITY]))
  self.assertTrue(b.busy)
  self.assertEqual(b.agent,AGENT_ANTIGRAVITY)
  self.assertEqual(len(b.pool.calls),1)
  self.assertEqual(b.pool.calls[0][1],AGENT_ANTIGRAVITY)

class AntigravityTests(unittest.TestCase):
 def test_groups_and_reset_times_parsed_independently(self):
  from antigravity_usage import parse_panel
  from bridge import format_telemetry
  now=datetime(2026,11,27,18,15,0)
  panel=(
   'GEMINI MODELS\n'
   'Weekly Limit Remaining\n[xxx] 84.34%\nRefreshes in 5d 20h 50m\n'
   'Five Hour Limit Remaining\n[xxx] 64.40%\nRefreshes in 2h 49m\n'
   'CLAUDE AND GPT MODELS\n'
   'Weekly Limit Remaining\n[xxx] 100.00%\nQuota available\n'
   'Five Hour Limit Remaining\n[xxx] 99.12%\nRefreshes in 1h 10m\n'
  )
  result=parse_panel('\x1b[2J'+panel,now=now)
  self.assertEqual(result['gemini']['weekly'],84.34)
  self.assertEqual(result['gemini']['weekly_reset'],'12/03 15:05')
  self.assertEqual(result['gemini']['five_hour'],64.40)
  self.assertEqual(result['gemini']['five_hour_reset'],'21:04')
  self.assertEqual(result['claude_gpt']['weekly_reset'],'Full')
  ts=int(datetime(2026,11,30,19,58,0).timestamp())
  tel=format_telemetry({'rateLimits':{'primary':{'usedPercent':100,'resetsAt':ts}}},result,now=now)
  self.assertEqual(tel,'0|11/30 19:58|84|12/03 15:05|64|21:04|100|Full|99|19:25')
 def test_incomplete_panel_is_not_reported_as_zero(self):
  from antigravity_usage import parse_panel
  with self.assertRaises(ValueError):parse_panel('GEMINI MODELS No quotas available')

class AntigravityJsonTests(unittest.TestCase):
 def payload(self):
  return {'status':'SUCCESS','command':{'data':{'groups':[
   {'name':'Gemini Models','buckets':[{'window':'weekly','remaining_fraction':1},{'window':'5h','remaining_fraction':.42}]},
   {'name':'Claude and GPT models','buckets':[{'window':'weekly','remaining_fraction':0},{'window':'5h','remaining_fraction':1,'disabled':True}]}]}}}
 def test_disabled_is_not_full(self):
  from antigravity_usage import parse_usage_json
  from bridge import format_telemetry
  data=parse_usage_json(self.payload())
  self.assertEqual(data['gemini']['five_hour'],42)
  self.assertEqual(data['claude_gpt']['weekly'],0)
  self.assertEqual(data['claude_gpt']['five_hour'],-1)
  self.assertTrue(format_telemetry(None,data).endswith('|0|--|-1|--'))
 def test_missing_and_invalid_rejected(self):
  from antigravity_usage import parse_usage_json
  with self.assertRaises(ValueError):parse_usage_json({})
  data=self.payload();data['command']['data']['groups'][0]['buckets'][0]['remaining_fraction']=2
  with self.assertRaises(ValueError):parse_usage_json(data)

class WirelessTests(unittest.TestCase):
 def test_parse_hello_and_mac_allowlist(self):
  from bridge import parse_hello
  self.assertEqual(parse_hello(b'passport-voice/0.2;02:00:00:00:00:01','02:00:00:00:00:01'),('0.2','02:00:00:00:00:01'))
  self.assertEqual(parse_hello(b'passport-voice/0.1',None),('0.1',None))
  with self.assertRaises(RuntimeError):parse_hello(b'passport-voice/0.2;aa:bb:cc:dd:ee:ff','02:00:00:00:00:01')
  with self.assertRaises(RuntimeError):parse_hello(b'unknown',None)
 def test_discovery_probe_filtering(self):
  from bridge import handle_discovery_probe
  self.assertEqual(handle_discovery_probe(b'APV1_DISC 02:00:00:00:00:01',8765,'02:00:00:00:00:01'),b'APV1_HERE 8765\n')
  self.assertIsNone(handle_discovery_probe(b'APV1_DISC 11:22:33:44:55:66',8765,'02:00:00:00:00:01'))
  self.assertIsNone(handle_discovery_probe(b'NOISE',8765,None))
 def test_wireless_transport_discovery_tcp_and_reconnect(self):
  from bridge import WirelessTransport
  resets=[]
  t=WirelessTransport('127.0.0.1',0,0,device_mac='02:00:00:00:00:01',on_reset=lambda:resets.append(1))
  try:
   u=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);u.settimeout(1)
   u.sendto(b'APV1_DISC 02:00:00:00:00:01',('127.0.0.1',t.discover_port))
   reply,_=u.recvfrom(64);u.close()
   self.assertEqual(reply,f'APV1_HERE {t.tcp_port}\n'.encode())
   c1=socket.create_connection(('127.0.0.1',t.tcp_port),timeout=1)
   c1.sendall(encode(HELLO,0,b'passport-voice/0.2;02:00:00:00:00:01'))
   got=b''
   deadline=time.monotonic()+1
   while not got and time.monotonic()<deadline:got+=t.read(512)
   self.assertEqual(Parser().feed(got),[(HELLO,0,b'passport-voice/0.2;02:00:00:00:00:01')])
   t.write(encode(PING))
   self.assertEqual(Parser().feed(c1.recv(512)),[(PING,0,b'')])
   c2=socket.create_connection(('127.0.0.1',t.tcp_port),timeout=1)
   c2.sendall(encode(QUOTA_REQUEST))
   got2=b''
   deadline=time.monotonic()+1
   while not got2 and time.monotonic()<deadline:got2+=t.read(512)
   self.assertEqual(Parser().feed(got2),[(QUOTA_REQUEST,0,b'')])
   self.assertGreaterEqual(len(resets),1)
   c1.close();c2.close()
  finally:t.close()

class ChatInjectorTests(unittest.TestCase):
 def setUp(self):
  import chat_injector
  from pathlib import Path
  from unittest.mock import patch
  self._p_helper=patch.object(chat_injector,'ensure_helper_built',return_value=Path('/tmp/fake-voport-injector'))
  self._p_helper.start()
 def tearDown(self):
  self._p_helper.stop()
 def _fake_runner(self,payload,returncode=0):
  calls=[]
  class Proc:
   def __init__(self,out,rc):self.stdout=out;self.stderr='';self.returncode=rc
  def runner(cmd,input=None,capture_output=True,text=True,timeout=15):
   calls.append((cmd,input))
   import json
   return Proc(json.dumps(payload),returncode)
  return runner,calls
 def test_inject_targets_codex_and_antigravity_without_auto_send(self):
  import chat_injector
  runner,calls=self._fake_runner({'ok':True,'code':'ok','appName':'ChatGPT','focusStrategy':'ax_focus','focusedRole':'AXTextArea','pasteVerified':True})
  inj=chat_injector.MacChatInjector(runner=runner)
  res=inj.inject(AGENT_CODEX,'帮我检查一下日志')
  self.assertEqual(res.bundle_id,'com.openai.codex')
  self.assertEqual(res.focus_strategy,'ax_focus')
  self.assertTrue(res.paste_verified)
  self.assertEqual(calls[0][1],'帮我检查一下日志')
  self.assertIn('--bundle-id',calls[0][0])
  self.assertNotIn('--auto-send',calls[0][0])
  res2=inj.inject(AGENT_ANTIGRAVITY,'重构这个函数',auto_send=True)
  self.assertEqual(res2.bundle_id,'com.google.antigravity')
  self.assertIn('--auto-send',calls[1][0])
 def test_permission_and_missing_app_fallback_to_clipboard(self):
  import chat_injector
  copied=[]
  orig=chat_injector.copy_to_clipboard
  chat_injector.copy_to_clipboard=lambda t:(copied.append(t) or True)
  try:
   runner,_=self._fake_runner({'ok':False,'code':'permission_required','message':'perm'},returncode=3)
   with self.assertRaises(chat_injector.PermissionRequiredError) as ctx:
    chat_injector.MacChatInjector(runner=runner).inject(AGENT_CODEX,'测试权限回退')
   self.assertTrue(ctx.exception.copied_to_clipboard)
   self.assertEqual(copied[-1],'测试权限回退')
   runner2,_=self._fake_runner({'ok':False,'code':'app_not_running','message':'not running'},returncode=4)
   with self.assertRaises(chat_injector.TargetAppNotRunningError) as ctx2:
    chat_injector.MacChatInjector(runner=runner2).inject(AGENT_ANTIGRAVITY,'测试未打开')
   self.assertTrue(ctx2.exception.copied_to_clipboard)
   self.assertEqual(copied[-1],'测试未打开')
  finally:
   chat_injector.copy_to_clipboard=orig
 def test_submit_only_passes_flag(self):
  import chat_injector
  runner,calls=self._fake_runner({'ok':True,'code':'ok','appName':'Antigravity','focusStrategy':'already_focused'})
  res=chat_injector.MacChatInjector(runner=runner).submit(AGENT_ANTIGRAVITY)
  self.assertEqual(res.bundle_id,'com.google.antigravity')
  self.assertIn('--submit-only',calls[0][0])
  self.assertIsNone(calls[0][1])

class BridgeDictationTests(unittest.TestCase):
 def _make_bridge(self):
  from bridge import Bridge
  from chat_injector import InjectionResult
  b=object.__new__(Bridge)
  b.auto_send=False;b.busy=True;b.agent=AGENT_ANTIGRAVITY
  b.agent_pages={AGENT_CODEX:[],AGENT_ANTIGRAVITY:[]}
  b.agent_page_idx={AGENT_CODEX:0,AGENT_ANTIGRAVITY:0}
  b.drafts={AGENT_CODEX:[],AGENT_ANTIGRAVITY:[]}
  try:
   b.render=Renderer()
  except OSError as exc:
   self.skipTest(f'Renderer font unavailable in this environment: {exc}')
  b.statuses=[];b.status=b.statuses.append
  b.shown=[];b.show=lambda ag=None:b.shown.append(ag)
  b.ready_calls=0;b.ready=lambda:setattr(b,'ready_calls',b.ready_calls+1)
  b.usage_calls=0;b.usage=lambda:setattr(b,'usage_calls',b.usage_calls+1)
  b.asr=None
  b.transcribe=lambda pcm:'把这段话输入到聊天框'
  b.injected=[];b.submitted=[]
  class FakeInjector:
   def inject(self,agent,text,auto_send=False):
    b.injected.append((agent,text,auto_send))
    return InjectionResult(agent=agent,agent_name='Antigravity',bundle_id='com.google.antigravity',app_name='Antigravity',focus_strategy='already_focused')
   def submit(self,agent):
    b.submitted.append(agent)
    return InjectionResult(agent=agent,agent_name='Antigravity',bundle_id='com.google.antigravity',app_name='Antigravity',focus_strategy='already_focused')
  b.injector=FakeInjector()
  return b
 def test_talk_dictates_then_ok_submit_sends(self):
  b=self._make_bridge()
  # 1. Hold DOWN and speak -> injects into chat box without sending
  b.talk(b'\x00'*24000,AGENT_ANTIGRAVITY)
  self.assertEqual(b.injected,[(AGENT_ANTIGRAVITY,'把这段话输入到聊天框',False)])
  self.assertEqual(b.drafts[AGENT_ANTIGRAVITY],['把这段话输入到聊天框'])
  self.assertFalse(b.busy)
  self.assertEqual(b.usage_calls,0)
  self.assertEqual(b.statuses[-1],'Ready: Press OK to send')
  # 2. Dedicated OK button (PW_SUBMIT) sends the drafted message
  b.busy=True
  b.submit_chat(AGENT_ANTIGRAVITY)
  self.assertEqual(b.submitted,[AGENT_ANTIGRAVITY])
  self.assertEqual(b.drafts[AGENT_ANTIGRAVITY],[])
  self.assertEqual(b.statuses[-1],'Ready: Sent Antigravity')
  self.assertFalse(b.busy)
 def test_ok_submit_works_even_without_prior_draft(self):
  b=self._make_bridge()
  b.submit_chat(AGENT_CODEX)
  self.assertEqual(b.submitted,[AGENT_CODEX])
  self.assertEqual(b.statuses[-1],'Ready: Sent Codex')
  self.assertFalse(b.busy)

class QuotaResilienceTests(unittest.TestCase):
 def _make_bridge(self):
  import threading
  from bridge import Bridge
  b=object.__new__(Bridge)
  b.online=True;b.busy=False
  b.usage_snapshot=None;b.ag_usage=None
  b.codex=None
  b.codex_lock=threading.Lock();b.usage_lock=threading.Lock()
  b._usage_inflight_lock=threading.Lock();b._usage_inflight=False;b._usage_notify_pending=False
  b.usage_retries=2;b.usage_retry_delay=0
  b.usage_pool=None
  b.sent=[];b.send=lambda kind,seq=0,data=b'':b.sent.append((kind,data))
  b.statuses=[];b.status=b.statuses.append
  b.shown=[];b.show=lambda ag=None:b.shown.append(ag)
  b.ready_calls=0;b.ready=lambda:setattr(b,'ready_calls',b.ready_calls+1)
  b.jobs=queue.Queue();b.stop=threading.Event()
  return b

 def _sample_cx(self,used=90):
  return {'rateLimits':{'primary':{'usedPercent':used,'windowDurationMins':10080,'resetsAt':0}}}

 def _sample_ag(self,wk=58.0,h5=88.0):
  return {
   'gemini':{'weekly':wk,'weekly_reset':'12/13 15:08','five_hour':h5,'five_hour_reset':'19:45'},
   'claude_gpt':{'weekly':100.0,'weekly_reset':'--','five_hour':100.0,'five_hour_reset':'--'},
  }

 def test_usage_preserves_last_good_snapshots_on_failure(self):
  b=self._make_bridge()
  b.usage_snapshot=self._sample_cx(used=90)
  b.ag_usage=self._sample_ag(wk=58.0,h5=88.0)
  created=[]
  class FailingCodex:
   def __init__(self):self.closed=False
   def usage(self):raise RuntimeError('network down')
   def close(self):self.closed=True
  def make_cx():
   c=FailingCodex();created.append(c);return c
  b._new_codex=make_cx
  b._ag_reader=lambda cwd:(_ for _ in ()).throw(RuntimeError('EOF'))

  b.usage(send=True,notify_refreshed=True)

  self.assertEqual(len(created),2)
  self.assertTrue(all(c.closed for c in created))
  self.assertEqual(b.usage_snapshot,self._sample_cx(used=90))
  self.assertEqual(b.ag_usage,self._sample_ag(wk=58.0,h5=88.0))
  quota_frames=[d for k,d in b.sent if k==QUOTA]
  tel_frames=[d for k,d in b.sent if k==TELEMETRY]
  self.assertEqual(quota_frames[-1],b'Codex 10% | AG 58%')
  self.assertTrue(tel_frames[-1].startswith(b'10|--|58|12/13 15:08|88|19:45|100|--|100|--'))
  self.assertEqual(b.statuses[-1],'Quotas cached (retry later)')

 def test_usage_retries_and_reconnects_codex_before_succeeding(self):
  b=self._make_bridge()
  cx_attempts=[0];ag_attempts=[0];closed=[]
  class FakeCodex:
   def __init__(self,should_fail):self.should_fail=should_fail
   def usage(self):
    cx_attempts[0]+=1
    if self.should_fail:raise RuntimeError('Codex server disconnected')
    return {'rateLimits':{'primary':{'usedPercent':25,'windowDurationMins':10080,'resetsAt':0}}}
   def close(self):closed.append(self.should_fail)
  b.codex=FakeCodex(should_fail=True)
  b._new_codex=lambda:FakeCodex(should_fail=False)
  def fake_ag(cwd):
   ag_attempts[0]+=1
   if ag_attempts[0]==1:raise RuntimeError('transient EOF')
   return self._sample_ag(wk=72.0,h5=91.0)
  b._ag_reader=fake_ag

  b.usage(send=True,notify_refreshed=True)

  self.assertEqual(cx_attempts[0],2)
  self.assertEqual(ag_attempts[0],2)
  self.assertEqual(closed,[True])
  self.assertEqual([d for k,d in b.sent if k==QUOTA][-1],b'Codex 75% | AG 72%')
  self.assertEqual(b.statuses[-1],'Quotas refreshed')

 def test_hello_pushes_cached_telemetry_before_live_refresh(self):
  b=self._make_bridge()
  b.usage_snapshot=self._sample_cx(used=80)
  b.ag_usage=self._sample_ag(wk=60.0,h5=90.0)
  events=[]
  b.show=lambda ag=None:events.append('show')
  b.status=lambda text:events.append(('status',text))
  b.ready=lambda:events.append('ready')
  b._send_telemetry=lambda:events.append('cached_telemetry')
  b._trigger_usage=lambda notify_refreshed=False:events.append(('trigger_usage',notify_refreshed))
  b.jobs.put('hello')
  def stop_after_hello():
   while len(events)<5:time.sleep(0.01)
   b.stop.set()
  import threading
  t=threading.Thread(target=stop_after_hello,daemon=True);t.start()
  b.work()
  t.join(timeout=1)
  self.assertEqual(events[:5],['show',('status','Online'),'ready','cached_telemetry',('trigger_usage',False)])

class AsrTests(unittest.TestCase):
 def test_clean_transcript_strips_sensevoice_tags(self):
  from asr import clean_transcript
  self.assertEqual(clean_transcript('<|zh|><|NEUTRAL|><|Speech|><|withitn|>你好，测试一下。'),'你好，测试一下。')
  with self.assertRaises(RuntimeError):clean_transcript('<|zh|><|nospeech|>')
  with self.assertRaises(RuntimeError):clean_transcript('[BLANK_AUDIO]')
 def test_hotwords_postprocess_and_live_reload(self):
  import json,os,tempfile
  from pathlib import Path
  from asr import HotwordProcessor
  root=Path(__file__).resolve().parents[1]
  hp=HotwordProcessor(root/'host'/'hotwords.json')
  self.assertEqual(
   hp.apply('按一下ok键发送给codeex或者anttic gravity，还有anti gravityv和book'),
   '按一下OK键发送给Codex或者Antigravity，还有Antigravity和book',
  )
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'hw.json'
   p.write_text(json.dumps({'replacements':{'反回首页':'返回首页'}}),encoding='utf-8')
   hp2=HotwordProcessor(p)
   self.assertEqual(hp2.apply('按上键反回首页'),'按上键返回首页')
   p.write_text(json.dumps({'replacements':{'反回首页':'回到主页'}}),encoding='utf-8')
   st=p.stat();os.utime(p,(st.st_atime,st.st_mtime+2))
   self.assertEqual(hp2.apply('按上键反回首页'),'按上键回到主页')
 def test_join_segments_and_fixed_chunk_split(self):
  import numpy as np
  from asr import join_segments,split_fixed_chunks
  self.assertEqual(join_segments(['第一句。','第二句？']),'第一句。第二句？')
  self.assertEqual(join_segments(['第一句','第二句']),'第一句，第二句')
  self.assertEqual(join_segments(['Hello','world']),'Hello world')
  chunks=split_fixed_chunks(np.zeros(16000*65,dtype=np.float32),16000,25.0)
  self.assertEqual([len(c) for c in chunks],[16000*25,16000*25,16000*15])
 def test_create_asr_has_vad_and_rejects_pure_silence(self):
  from pathlib import Path
  from asr import create_asr,SenseVoiceASR,WhisperASR
  root=Path(__file__).resolve().parents[1]
  try:
   sv=create_asr(root,'auto')
  except (FileNotFoundError,RuntimeError,ImportError) as exc:
   self.skipTest(f'Offline ASR model unavailable in this environment: {exc}')
  if not isinstance(sv,SenseVoiceASR):
   self.skipTest('SenseVoice model unavailable; auto fell back to Whisper')
  self.assertIsNotNone(sv.vad)
  with self.assertRaises(RuntimeError):sv.transcribe(bytes(16000*2*2))
  try:
   wh=create_asr(root,'whisper')
  except (FileNotFoundError,RuntimeError,ImportError) as exc:
   self.skipTest(f'Whisper model unavailable in this environment: {exc}')
  self.assertIsInstance(wh,WhisperASR)

class ChatInjectorRoutingTests(unittest.TestCase):
 def test_project_new_session_not_found_aborts_without_clipboard_fallback(self):
  from chat_injector import MacChatInjector,ChatInjectionError
  inj=MacChatInjector()
  inj._run_helper=lambda args,stdin_text=None,timeout=22:{
   'ok':False,
   'code':'project_new_session_not_found',
   'message':'未在桌面端侧边栏找到项目「设备维护」的新建会话按钮',
  }
  with self.assertRaises(ChatInjectionError) as ctx:
   inj.inject_target(
    bundle_id='com.openai.codex',
    agent_name='Codex',
    text='排查路由器监控',
    auto_send=True,
    new_session=True,
    window_title='设备维护',
   )
  self.assertEqual(ctx.exception.code,'project_new_session_not_found')
  self.assertFalse(ctx.exception.copied_to_clipboard)
  self.assertIn('设备维护',str(ctx.exception))

 def test_require_idle_passes_flag_and_aborts_when_target_session_busy(self):
  from chat_injector import MacChatInjector,ChatInjectionError
  inj=MacChatInjector()
  seen_args=[]
  def fake_helper(args,stdin_text=None,timeout=22):
   seen_args.extend(args)
   return {'ok':False,'code':'target_session_busy','message':'Codex 当前仍在生成回复'}
  inj._run_helper=fake_helper
  with self.assertRaises(ChatInjectionError) as ctx:
   inj.inject_target(
    bundle_id='com.openai.codex',
    agent_name='Codex',
    text='排队消息',
    auto_send=True,
    require_idle=True,
   )
  self.assertIn('--require-idle',seen_args)
  self.assertEqual(ctx.exception.code,'target_session_busy')
  self.assertFalse(ctx.exception.copied_to_clipboard)

 def test_resolve_bundled_host_path_prefers_meipass_host_subdir(self):
  import sys,tempfile
  from pathlib import Path
  from unittest import mock
  import chat_injector as ci
  with tempfile.TemporaryDirectory() as td:
   mp=Path(td)/'Frameworks'
   bundled=mp/'host'/'bin'/'voport-injector'
   bundled.parent.mkdir(parents=True,exist_ok=True)
   bundled.write_bytes(b'bin')
   with mock.patch.object(sys,'_MEIPASS',str(mp),create=True):
    resolved=ci._resolve_bundled_host_path('bin','voport-injector')
   self.assertEqual(resolved,bundled)

if __name__=='__main__':unittest.main()
