#!/usr/bin/env python3
import argparse, fcntl, importlib.util, json, mimetypes, os, platform, re, secrets, shutil, sqlite3, subprocess, sys, threading, time, webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import sape_core as c

BASE=Path(__file__).resolve().parent
DEFAULT_DATA=Path.home()/('Library/Application Support/SAPE' if sys.platform=='darwin' else '.local/share/SAPE')
LEGACY_DATA=Path.home()/('Library/Application Support/CRATE' if sys.platform=='darwin' else '.local/share/CRATE')
DATA=DEFAULT_DATA
if sys.platform=='darwin':
    # Finder has a minimal PATH; find common installations without relying on a login shell.
    os.environ['PATH']=os.pathsep.join(['/opt/homebrew/bin','/usr/local/bin','/opt/local/bin',os.environ.get('PATH',''),'/usr/bin','/bin'])
TOKEN=secrets.token_urlsafe(24)
DB=None
JOBS={}
JOB_LOCK=threading.Lock()
WRITE_LOCK=threading.Lock()
STOPPING=False

def job(action):
    jid=secrets.token_hex(8)
    with JOB_LOCK:
        if STOPPING: raise ValueError('SAPE wird beendet.')
        JOBS[jid]={'state':'running','started':time.time()}
    def run():
        try:
            with WRITE_LOCK:
                with c.connect(DB) as db: res=action(db)
            with JOB_LOCK: JOBS[jid].update(state='done',result=res)
        except Exception as e:
            with JOB_LOCK: JOBS[jid].update(state='error',error=str(e))
    threading.Thread(target=run,daemon=True).start()
    return {'job':jid}

def pick_folder():
    if sys.platform=='darwin':
        r=subprocess.run(['osascript','-e','POSIX path of (choose folder with prompt "Ordner für SAPE auswählen")'],capture_output=True,text=True)
    elif shutil.which('zenity'):
        r=subprocess.run(['zenity','--file-selection','--directory','--title=Ordner für SAPE auswählen'],capture_output=True,text=True)
    else: raise ValueError('Bitte den Ordnerpfad manuell eingeben.')
    return r.stdout.strip() if r.returncode==0 else ''

def volumes():
    root=Path('/Volumes') if sys.platform=='darwin' else Path('/media')/os.environ.get('USER','')
    bases=[root] if sys.platform=='darwin' else [root,Path('/run/media')/os.environ.get('USER',''),Path('/mnt')]
    out=[]
    for base in bases:
        if not base.is_dir(): continue
        for p in sorted(base.iterdir()):
            try:
                if p.is_symlink() or not p.is_dir(): continue
                usage=shutil.disk_usage(p); out.append({'path':str(p),'name':p.name,'free':usage.free,'total':usage.total})
            except OSError: pass
    return out

def analyze(db,ids):
    try: import librosa
    except Exception as e: raise ValueError('Optionale Audioanalyse nicht installiert. Siehe README (requirements-analysis.txt).') from e
    import numpy as np
    # Krumhansl profiles, heuristic key estimation. Tempo can be half/double.
    major=np.array([6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88])
    minor=np.array([6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17])
    names=['C','C#','D','D#','E','F','F#','G','G#','A','A#','B']
    done=0; errors=[]
    for tid in ids:
        t=db.execute('SELECT * FROM tracks WHERE id=?',(tid,)).fetchone()
        if not t: continue
        try:
            y,sr=librosa.load(t['path'],sr=22050,mono=True,duration=180)
            if len(y)<sr: raise ValueError('Audio zu kurz.')
            tempo,_=librosa.beat.beat_track(y=y,sr=sr)
            bpm=float(np.asarray(tempo).reshape(-1)[0])
            chroma=librosa.feature.chroma_stft(y=y,sr=sr).mean(axis=1)
            scores=[(float(np.corrcoef(chroma,np.roll(profile,k))[0,1]),names[k]+suffix) for profile,suffix in [(major,' maj'),(minor,' min')] for k in range(12)]
            key=max(scores)[1] if np.std(chroma)>1e-8 else ''
            db.execute('UPDATE tracks SET bpm=?,musical_key=? WHERE id=?',(round(bpm,2) if bpm>0 else None,key,tid)); db.commit(); done+=1
        except Exception as e: errors.append(f"{t['title']}: {e}")
    return {'analyzed':done,'errors':errors}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def allowed(self):
        return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')
    def send_json(self,obj,status=200):
        b=json.dumps(obj,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def file(self,p,range_ok=False):
        p=Path(p)
        if not p.is_file(): self.send_error(404); return
        size=p.stat().st_size; start=0; end=size-1; status=200
        r=self.headers.get('Range') if range_ok else None
        if r:
            m=re.fullmatch(r'bytes=(\d*)-(\d*)',r)
            if not m or size==0: self.send_error(416); return
            a,b=m.groups()
            if a: start=int(a); end=min(int(b),end) if b else end
            elif b: start=max(0,size-int(b))
            else: self.send_error(416); return
            if start>end: self.send_error(416); return
            status=206
        self.send_response(status); self.send_header('Content-Type',mimetypes.guess_type(p.name)[0] or 'application/octet-stream')
        self.send_header('Content-Length',str(end-start+1)); self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','no-store')
        if range_ok: self.send_header('Accept-Ranges','bytes')
        if status==206: self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        self.end_headers()
        with p.open('rb') as f:
            f.seek(start); left=end-start+1
            while left>0:
                data=f.read(min(left,65536))
                if not data: break
                try: self.wfile.write(data)
                except (BrokenPipeError,ConnectionResetError): break
                left-=len(data)
    def do_GET(self):
        if not self.allowed(): self.send_error(403); return
        path=urlsplit(self.path).path
        try:
            if path=='/':
                b=(BASE/'static/index.html').read_text().replace('__TOKEN__',TOKEN).encode()
                self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b); return
            if path in ('/style.css','/app.js'): return self.file(BASE/'static'/path[1:])
            if path=='/api/state':
                with c.connect(DB) as db:
                    ts=[c.decorate(x) for x in db.execute('SELECT * FROM tracks ORDER BY id DESC')]
                    ps=[]
                    for p in db.execute('SELECT * FROM playlists ORDER BY name COLLATE NOCASE,id'):
                        d=dict(p); d['track_ids']=[t['id'] for t in c.playlist_tracks(db,p['id'])]; ps.append(d)
                return self.send_json({'tracks':ts,'playlists':ps,'volumes':volumes(),'ffmpeg':bool(shutil.which('ffmpeg')),'ffprobe':bool(shutil.which('ffprobe')),'native_export':False,'analysis_available':importlib.util.find_spec('librosa') is not None})
            if path.startswith('/api/job/'):
                with JOB_LOCK: res=JOBS.get(path.rsplit('/',1)[1])
                return self.send_json(res or {'state':'error','error':'Job nicht gefunden.'})
            if path.startswith('/audio/'):
                tid=int(path.rsplit('/',1)[1])
                with c.connect(DB) as db: t=db.execute('SELECT * FROM tracks WHERE id=?',(tid,)).fetchone()
                if not t: self.send_error(404); return
                p=Path(t['path'])
                if p.suffix.lower() not in ('.mp3','.wav','.m4a','.aac','.ogg','.flac','.opus') and shutil.which('ffmpeg'):
                    cache=DATA/'preview'; cache.mkdir(exist_ok=True); dst=cache/(t['fingerprint']+'.mp3')
                    if not dst.exists():
                        tmp=cache/(secrets.token_hex(8)+'.mp3')
                        try:
                            subprocess.run(['ffmpeg','-v','error','-y','-i',str(p),'-map','0:a:0','-c:a','libmp3lame','-q:a','4',str(tmp)],check=True,timeout=180,capture_output=True)
                            os.replace(tmp,dst)
                        finally: tmp.unlink(missing_ok=True)
                    p=dst
                return self.file(p,True)
            self.send_error(404)
        except Exception as e: self.send_json({'error':str(e)},400)
    def do_POST(self):
        global STOPPING
        if not self.allowed() or self.headers.get('X-SAPE-Token')!=TOKEN or self.headers.get('Content-Type','').split(';')[0]!='application/json': self.send_error(403); return
        try:
            n=int(self.headers.get('Content-Length','0'))
            if n>5*1024*1024: raise ValueError('Anfrage zu groß.')
            d=json.loads(self.rfile.read(n) or b'{}'); path=urlsplit(self.path).path
            if path=='/api/quit':
                with JOB_LOCK:
                    if any(j['state']=='running' for j in JOBS.values()): raise ValueError('Ein Auftrag läuft noch. Bitte warten.')
                    STOPPING=True
                self.send_json({'stopped':True})
                threading.Thread(target=self.server.shutdown,daemon=True).start()
                return
            if STOPPING: raise ValueError('SAPE wird beendet.')
            if path=='/api/pick': return self.send_json({'path':pick_folder()})
            if path=='/api/import': return self.send_json(job(lambda db: c.import_paths(db,d['paths'])))
            if path=='/api/analyze': return self.send_json(job(lambda db: analyze(db,d['ids'])))
            if path=='/api/export': return self.send_json(job(lambda db: c.portable_export(db,d['target'],d['ids'],bool(d.get('convert')))))
            if path=='/api/plan':
                with c.connect(DB) as db:
                    picks,tracks,missing,warnings=c.export_plan(db,d['ids'],d.get('convert',False))
                return self.send_json({'tracks':len(tracks),'bytes':sum(t['bytes'] for t in tracks.values()),'missing':missing,'warnings':warnings,'playlists':len(picks)})
            with WRITE_LOCK,c.connect(DB) as db:
                if path=='/api/playlist':
                    name=str(d['name']).strip()
                    if not name: raise ValueError('Name fehlt.')
                    parent=d.get('parent_id') or None
                    smart=json.dumps(d['smart']) if d.get('smart') else ''
                    cur=db.execute('INSERT INTO playlists(name,parent_id,smart) VALUES(?,?,?)',(name,parent,smart)); result={'id':cur.lastrowid}
                elif path=='/api/rename':
                    name=str(d['name']).strip()
                    if not name: raise ValueError('Name fehlt.')
                    db.execute('UPDATE playlists SET name=? WHERE id=?',(name,d['id'])); result={}
                elif path=='/api/delete-playlist':
                    db.execute('DELETE FROM playlists WHERE id=?',(d['id'],)); result={}
                elif path=='/api/add':
                    c.add_entries(db,d['id'],d['ids']); result={}
                elif path=='/api/remove':
                    db.executemany('DELETE FROM entries WHERE playlist_id=? AND track_id=?',[(d['id'],x) for x in d['ids']]); result={}
                elif path=='/api/order':
                    existing={x[0] for x in db.execute('SELECT track_id FROM entries WHERE playlist_id=?',(d['id'],))}
                    ids=list(map(int,d['ids']))
                    if len(ids)!=len(existing) or set(ids)!=existing: raise ValueError('Playlist wurde verändert. Neu laden.')
                    db.executemany('UPDATE entries SET position=? WHERE playlist_id=? AND track_id=?',[(i,d['id'],tid) for i,tid in enumerate(ids)]); result={}
                elif path=='/api/edit':
                    fields={k:v for k,v in d['fields'].items() if k in ['title','artist','album','genre','bpm','musical_key','energy','tags','notes']}
                    if 'bpm' in fields:
                        fields['bpm']=None if fields['bpm'] in ('',None) else float(fields['bpm'])
                        if fields['bpm'] is not None and not 0<fields['bpm']<=400: raise ValueError('BPM außerhalb 0–400.')
                    if 'energy' in fields:
                        fields['energy']=int(fields['energy'])
                        if not 0<=fields['energy']<=5: raise ValueError('Energy: 0–5.')
                    if fields: db.execute('UPDATE tracks SET '+','.join(k+'=?' for k in fields)+' WHERE id=?',(*fields.values(),d['id']))
                    result={}
                else: raise ValueError('Unbekannte Aktion.')
            return self.send_json(result)
        except Exception as e: self.send_json({'error':str(e)},400)

def launch_browser(url):
    if sys.platform=='darwin':
        subprocess.Popen(['/usr/bin/open',url],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    else: webbrowser.open(url)

def migrate_library(destination,legacy):
    """Copy the previous version safely using SQLite backup; leave the original intact."""
    if destination.exists() or not legacy.is_file(): return False
    temp=destination.with_suffix('.migrating')
    # A prior interrupted migration is local temporary data only.
    temp.unlink(missing_ok=True)
    try:
        with sqlite3.connect(legacy.as_uri()+'?mode=ro',uri=True) as old, sqlite3.connect(temp) as new:
            old.backup(new)
            if new.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('Alte Bibliothek fehlerhaft.')
        os.replace(temp,destination)
        return True
    finally: temp.unlink(missing_ok=True)

def main():
    global DB,DATA
    p=argparse.ArgumentParser(description='SAPE — Standalone Audio Player Exporter')
    p.add_argument('--data-dir',type=Path,default=DEFAULT_DATA)
    p.add_argument('--port',type=int,default=8765)
    p.add_argument('--no-browser',action='store_true')
    p.add_argument('--version',action='version',version='SAPE 0.2.0')
    a=p.parse_args()
    DATA=a.data_dir.expanduser().resolve(); DATA.mkdir(parents=True,exist_ok=True)
    if getattr(sys,'frozen',False) and (sys.stdout is None or sys.stderr is None):
        log=open(DATA/'sape.log','a',encoding='utf-8',buffering=1)
        sys.stdout=sys.stderr=log
    # One server per data directory. Reopening the app opens the running instance.
    lock=(DATA/'instance.lock').open('a+')
    runtime=DATA/'runtime.json'
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        for _ in range(30):
            try:
                info=json.loads(runtime.read_text())
                url=info['url']
                if re.fullmatch(r'http://127\.0\.0\.1:[0-9]{1,5}/',url):
                    if not a.no_browser: launch_browser(url)
                    print('SAPE läuft bereits:',url,flush=True)
                    return
            except (OSError,ValueError,KeyError): pass
            time.sleep(.1)
        print('SAPE läuft bereits, Start noch nicht abgeschlossen.',flush=True)
        return
    try:
        runtime.unlink(missing_ok=True)
        DB=DATA/'sape.sqlite3'
        if DATA==DEFAULT_DATA.resolve() and migrate_library(DB,LEGACY_DATA/'crate.sqlite3'):
            print('Vorhandene CRATE-Bibliothek übernommen.',flush=True)
        c.init(DB)
        try: server=ThreadingHTTPServer(('127.0.0.1',a.port),Handler)
        except OSError: server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        url=f'http://127.0.0.1:{server.server_port}/'
        c.atomic_text(runtime,json.dumps({'url':url,'pid':os.getpid()}))
        print('SAPE läuft:',url, '\nDatenbank:',DB,'\nBeenden über die Oberfläche oder Ctrl+C.',flush=True)
        if not a.no_browser: threading.Timer(.3,lambda:launch_browser(url)).start()
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally: server.server_close()
    finally:
        runtime.unlink(missing_ok=True)
        lock.close()
if __name__=='__main__': main()
