import json,subprocess,select,time
p=subprocess.Popen(['codex','app-server'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1)
def call(i,m,params):
 p.stdin.write(json.dumps({'id':i,'method':m,'params':params})+'\n');p.stdin.flush()
 end=time.time()+45
 while time.time()<end:
  if not select.select([p.stdout],[],[],1)[0]:continue
  s=p.stdout.readline()
  if not s:raise RuntimeError('server exited')
  d=json.loads(s)
  if d.get('id')==i:return d
 raise TimeoutError(m)
try:
 r=call(1,'initialize',{'clientInfo':{'name':'voport','version':'0.1.0'}})
 print('initialize:', 'error' not in r)
 p.stdin.write('{"method":"initialized","params":{}}\n');p.stdin.flush()
 r=call(2,'account/read',{'refreshToken':False}); a=r.get('result',{}).get('account') or {};print('account:',a.get('type'),a.get('planType'))
 r=call(3,'account/rateLimits/read',{}); print('usage:',json.dumps(r.get('result',r),ensure_ascii=False))
finally:p.terminate();p.wait(timeout=10)
