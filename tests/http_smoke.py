import sys,tempfile,subprocess,time,pathlib,urllib.request,json,re,urllib.error
root=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
 d=pathlib.Path(tmp);music=d/'music';music.mkdir();out=d/'out';out.mkdir()
 for i in (1,2):
  subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',f'sine=frequency={440*i}:duration=1','-ac','2','-ar','44100' if i==1 else '48000','-metadata',f'title=Test Track {i}',str(music/f'track{i}.wav')],check=True)
 p=subprocess.Popen([sys.executable,str(root/'app.py'),'--data-dir',str(d/'db'),'--port','0','--no-browser'],stdout=subprocess.PIPE,text=True)
 try:
  line=p.stdout.readline().strip();print(line);base=line.split()[-1].rstrip('/')
  html=urllib.request.urlopen(base).read().decode();token=re.search('name="sape-token" content="([^"]+)',html)[1]
  for endpoint in ['/style.css','/app.js']:assert urllib.request.urlopen(base+endpoint).status==200
  def api(path,data=None):
   req=urllib.request.Request(base+'/api/'+path,data=None if data is None else json.dumps(data).encode(),headers={} if data is None else {'Content-Type':'application/json','X-SAPE-Token':token})
   return json.load(urllib.request.urlopen(req))
  def wait(j):
   for _ in range(100):
    r=api('job/'+j['job'])
    if r['state']=='done':return r['result']
    if r['state']=='error':raise RuntimeError(r)
    time.sleep(.1)
   raise RuntimeError('timeout')
  r=wait(api('import',{'paths':[str(music)]}));assert r['added']==2,r
  st=api('state');ts=st['tracks'];assert len(ts)==2 and {t['compatibility'] for t in ts}=={'ok','convert'},ts
  if st['analysis_available']:
   an=wait(api('analyze',{'ids':r['ids'],'range':'auto'}));assert an['analyzed']==2,an
   w=api('analysis/'+str(r['ids'][0]));assert len(w['overview'])>0 and w['lufs'] is not None,w
   assert all(t['analysis']=='ok' for t in api('state')['tracks'])
  else: print('Analyse übersprungen:',st['analysis_hint'])
  pid=api('playlist',{'name':'Test'})['id'];api('add',{'id':pid,'ids':r['ids']})
  api('edit',{'id':r['ids'][0],'fields':{'bpm':'142.5','energy':'4','tags':'acid'}})
  api('order',{'id':pid,'ids':r['ids'][::-1]})
  assert api('state')['playlists'][0]['track_ids']==r['ids'][::-1]
  assert api('plan',{'ids':[pid]})['tracks']==2
  a=wait(api('export',{'target':str(out),'ids':[pid],'convert':True}));assert a['copied']==1 and a['converted']==1,a
  a=wait(api('export',{'target':str(out),'ids':[pid],'convert':True}));assert a['skipped']==2,a
  req=urllib.request.Request(base+'/audio/'+str(r['ids'][0]),headers={'Range':'bytes=0-99'})
  with urllib.request.urlopen(req) as resp:assert resp.status==206 and len(resp.read())==100
  assert api('quit',{})['stopped']
  p.wait(timeout=10)
  print('HTTP API + import + analysis + playlist + edit + order + audio range + converted incremental export + clean shutdown: PASS')
 finally:
  if p.poll() is None:p.terminate();p.wait()
