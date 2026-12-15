"""Local library and portable playlist export. Native DENONDJ2 is intentionally separate."""
import contextlib, functools, hashlib, json, os, re, shutil, sqlite3, subprocess, sys, tempfile, unicodedata, math
import sape_analysis
from pathlib import Path
from datetime import datetime, timezone

EXTS={'.mp3','.wav','.aiff','.aif','.aac','.m4a','.flac','.ogg','.opus','.alac','.mp4'}
def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def connect(path):
    db=sqlite3.connect(path, timeout=20)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db

def init(path):
    with contextlib.closing(connect(path)) as db, db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS tracks(
          id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
          title TEXT NOT NULL, artist TEXT DEFAULT '', album TEXT DEFAULT '', genre TEXT DEFAULT '',
          bpm REAL, musical_key TEXT DEFAULT '', energy INTEGER DEFAULT 0, tags TEXT DEFAULT '',
          notes TEXT DEFAULT '', duration REAL, codec TEXT DEFAULT '', rate INTEGER, channels INTEGER,
          bits INTEGER, bytes INTEGER, mtime_ns INTEGER, added TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS track_hash ON tracks(fingerprint);
        CREATE TABLE IF NOT EXISTS playlists(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, parent_id INTEGER REFERENCES playlists(id) ON DELETE CASCADE,
          smart TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS entries(
          playlist_id INTEGER REFERENCES playlists(id) ON DELETE CASCADE,
          track_id INTEGER REFERENCES tracks(id) ON DELETE CASCADE, position INTEGER NOT NULL,
          PRIMARY KEY(playlist_id,track_id));
        CREATE TABLE IF NOT EXISTS analysis(
          track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
          version INTEGER NOT NULL, fingerprint TEXT NOT NULL, analyzed TEXT NOT NULL,
          bpm REAL, bpm_confidence REAL, grid_start REAL, key_index INTEGER, key_confidence REAL,
          lufs REAL, peak_db REAL, first_sound REAL, cue REAL, duration REAL,
          overview BLOB, detail BLOB, detail_fps REAL);
        """)
        # added in 0.5: NULL = not probed yet (filled in the background), 0 = unknown
        if 'bitrate' not in {r[1] for r in db.execute('PRAGMA table_info(tracks)')}:
            db.execute('ALTER TABLE tracks ADD COLUMN bitrate INTEGER')
def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()
def probe(path):
    result={'title':path.stem, 'artist':'','album':'','genre':'','bpm':None,'musical_key':'',
            'duration':None,'codec':'','rate':None,'channels':None,'bits':None,'bitrate':0}
    if not shutil.which('ffprobe'): return result
    try:
        raw=subprocess.run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(path)],
                           capture_output=True,text=True,timeout=30,check=True)
        obj=json.loads(raw.stdout); fmt=obj.get('format',{}); stream=next(x for x in obj.get('streams',[]) if x.get('codec_type')=='audio')
        tags={k.lower():v for k,v in {**stream.get('tags',{}),**fmt.get('tags',{})}.items()}
        for key in ('title','artist','album','genre'):
            if tags.get(key): result[key]=str(tags[key])
        result['musical_key']=str(tags.get('initialkey',tags.get('key','')))
        for k in ('bpm','tbpm','tempo'):
            try:
                v=float(tags[k]); result['bpm']=v if math.isfinite(v) and 0<v<=400 else None; break
            except (ValueError,KeyError,TypeError): pass
        result.update(codec=stream.get('codec_name',''), rate=int(stream.get('sample_rate') or 0) or None,
                      channels=stream.get('channels'), bits=int(stream.get('bits_per_raw_sample') or stream.get('bits_per_sample') or 0) or None)
        try: result['bitrate']=int(stream.get('bit_rate') or fmt.get('bit_rate') or 0)
        except (TypeError,ValueError): pass
        try:
            v=float(fmt.get('duration',stream.get('duration'))); result['duration']=v if math.isfinite(v) and v>=0 else None
        except (TypeError,ValueError): pass
    except (subprocess.SubprocessError,ValueError,KeyError,StopIteration): pass
    return result

# Formats the MCX8000 plays (Denon user guide / support FAQ): WAV and AIFF 16/24 bit, MP3 32–320 kbps,
# AAC 64–320 kbps; always 44.1 kHz stereo, on FAT16/FAT32. Everything else is converted on export.
def compatibility(t):
    if not t['codec'] or not t['rate'] or not t['channels']: return 'unknown'
    ext=Path(t['path']).suffix.lower()
    if t['rate']!=44100 or t['channels']!=2: return 'convert'
    if ext=='.mp3' and t['codec']=='mp3': return 'ok'
    if ext in ('.aac','.m4a') and t['codec']=='aac' and not (t.get('bitrate') and t['bitrate']<64000): return 'ok'
    if ext in ('.wav','.aif','.aiff') and t['codec'].startswith('pcm_') and t['bits'] in (16,24): return 'ok'
    return 'convert'

LOSSLESS={'flac':'FLAC','alac':'ALAC','wavpack':'WV','ape':'APE'}
LOSSY={'mp3':'MP3','aac':'AAC','vorbis':'OGG','opus':'OPUS','wmav2':'WMA'}

def _khz(rate): return f'{rate/1000:g}'

def format_name(t):
    codec=(t.get('codec') or '').lower(); ext=Path(t['path']).suffix.lower()
    if codec.startswith('pcm_'): return 'AIFF' if ext in ('.aif','.aiff') else 'WAV'
    return LOSSLESS.get(codec) or LOSSY.get(codec) or (codec.upper() if codec else ext.lstrip('.').upper())

def is_lossless(t):
    codec=(t.get('codec') or '').lower()
    return codec.startswith('pcm_') or codec in LOSSLESS

PLAIN_WAV={'kind':'wav','ext':'.wav','bits':16,'label':'WAV 16/44.1','codec':['-c:a','pcm_s16le']}

def conversion(t):
    """What the export writes for the MCX8000: None = copy unchanged, else always the plainest WAV:
    16 bit, 44.1 kHz, stereo, canonical 44-byte PCM header, no extra chunks. Nothing fancy, so the
    player reads it for sure. 16/44.1 lossless sources come out bit-identical."""
    return None if compatibility(t)!='convert' else PLAIN_WAV

@functools.lru_cache(maxsize=1)
def _soxr():
    try: return 'enable-libsoxr' in subprocess.run(['ffmpeg','-hide_banner','-buildconf'],capture_output=True,text=True,timeout=10).stdout
    except (OSError,subprocess.SubprocessError): return False

def ffmpeg_args(src,dst,t,conv):
    """FFmpeg command for one export WAV: 44.1 kHz stereo 16 bit, long resampling filter, dither when the
    source has more than 16 bit or is lossy. No tags, no LIST/INFO chunk: the header is the canonical 44 bytes."""
    resample='resampler=soxr:precision=28' if _soxr() else 'filter_size=64:phase_shift=10:cutoff=0.97'
    exact=is_lossless(t) and t.get('rate')==44100 and (t.get('bits') or 16)<=16
    af=[] if exact else ['-af',f'aresample=44100:{resample}:dither_method=triangular']
    return ['ffmpeg','-v','error','-y','-i',str(src),'-map','0:a:0','-map_metadata','-1','-fflags','+bitexact',
            '-flags:a','+bitexact',*af,'-ar','44100','-ac','2',*conv['codec'],'-f','wav',str(dst)]

def quality(t):
    """(label, sort value in kbps, details) — e.g. 'MP3 320 kbps', 'WAV 16/44.1', 'FLAC 24/96'."""
    codec=(t.get('codec') or '').lower(); name=format_name(t)
    rate,bits,ch,br=t.get('rate'),t.get('bits'),t.get('channels'),t.get('bitrate')
    lossless=is_lossless(t)
    if lossless:
        label=f'{name} {bits}/{_khz(rate)}' if bits and rate else f'{name} {_khz(rate)} kHz' if rate else name
        kbps=(rate or 0)*(bits or 16)*(ch or 2)/1000
    else:
        kbps=round(br/1000) if br else 0
        label=f'{name} {kbps} kbps' if kbps else name
    parts=[name+(' (verlustfrei)' if lossless else '')]
    if kbps and not lossless: parts.append(f'{kbps} kbps')
    if bits and lossless: parts.append(f'{bits} bit')
    if rate: parts.append(f'{_khz(rate)} kHz')
    if ch: parts.append({1:'Mono',2:'Stereo'}.get(ch,f'{ch} Kanäle'))
    return label,kbps,' · '.join(parts)

def compat_reason(t):
    """Why a file can or cannot go to the MCX8000 as it is (tooltip of the MCX column)."""
    if t.get('missing'): return 'Datei fehlt am gespeicherten Ort.'
    c=compatibility(t)
    if c=='ok': return 'Spielt der MCX8000 direkt. Beim Export wird die Datei unverändert kopiert.'
    if c=='unknown': return 'Format unbekannt (FFmpeg fehlt oder Datei nicht lesbar). Wird beim Export unverändert kopiert.'
    why=[]
    name=format_name(t); ext=Path(t['path']).suffix.lower(); codec=(t.get('codec') or '').lower()
    playable=(ext=='.mp3' and codec=='mp3') or (ext in ('.aac','.m4a') and codec=='aac') or (ext in ('.wav','.aif','.aiff') and codec.startswith('pcm_'))
    if not playable: why.append(f'Format {name} spielt der MCX8000 nicht')
    elif codec.startswith('pcm_') and t.get('bits') not in (16,24): why.append(f"{t.get('bits')} bit statt 16/24 bit")
    elif codec=='aac' and t.get('bitrate') and t['bitrate']<64000: why.append(f"AAC unter 64 kbps")
    if t.get('rate') and t['rate']!=44100: why.append(f"{_khz(t['rate'])} kHz statt 44.1 kHz")
    if t.get('channels') and t['channels']!=2: why.append('Mono' if t['channels']==1 else f"{t['channels']} Kanäle")
    return ('; '.join(why) or 'Nicht MCX-tauglich')+'.\nErst beim Export entsteht eine einfache WAV (16 bit, 44.1 kHz, Stereo) auf dem Ziel. Das Original bleibt unverändert.'

def fill_bitrates(db,progress=None,stop=None):
    """Probe tracks imported before bitrates were stored. Runs in the background, a few per second."""
    from concurrent.futures import ThreadPoolExecutor
    rows=[(r['id'],r['path']) for r in db.execute('SELECT id,path FROM tracks WHERE bitrate IS NULL') if Path(r['path']).is_file()]
    done=0
    with ThreadPoolExecutor(4) as pool:
        for start in range(0,len(rows),32):
            if stop is not None and stop.is_set(): break
            chunk=rows[start:start+32]
            for (tid,_),meta in zip(chunk,pool.map(lambda r:probe(Path(r[1])),chunk)):
                db.execute('UPDATE tracks SET bitrate=? WHERE id=?',(meta['bitrate'] or 0,tid))
            db.commit(); done+=len(chunk)
            if progress: progress(done,len(rows))
    return {'probed':done}

def needs_bitrates(db):
    return db.execute('SELECT count(*) FROM tracks WHERE bitrate IS NULL').fetchone()[0]

TRACK_LIST='''SELECT t.*, a.lufs, a.bpm_confidence, a.key_confidence, a.version AS analysis_version,
  a.fingerprint AS analysis_fingerprint FROM tracks t LEFT JOIN analysis a ON a.track_id=t.id'''

def decorate(row):
    t=dict(row); t['compatibility']=compatibility(t); t['missing']=not Path(t['path']).is_file()
    t['camelot']=sape_analysis.camelot(sape_analysis.parse_key(t['musical_key']))
    # stale: file content changed since the analysis, or the analysis algorithm improved
    v=t.pop('analysis_version',None); fp=t.pop('analysis_fingerprint',None)
    t['analysis']='none' if v is None else 'stale' if fp!=t['fingerprint'] or v<sape_analysis.VERSION else 'ok'
    return t

def audio_files(paths):
    """Audio files below the given files/folders, in a stable order."""
    out,missing=[],[]
    for root in map(lambda x:Path(x).expanduser(),paths):
        if not root.exists(): missing.append(root); continue
        found=sorted(p for p in root.rglob('*') if p.is_file()) if root.is_dir() else [root]
        out.extend(p for p in found if p.suffix.lower() in EXTS and not p.name.startswith('._'))
    return out,missing

def import_paths(db,paths,progress=None,stop=None):
    report={'added':0,'updated':0,'duplicates':0,'errors':[],'ids':[]}
    seen=set()
    candidates,missing=audio_files(paths)
    report['errors'].extend(f'Nicht gefunden: {m}' for m in missing)
    for n,p in enumerate(candidates,1):
        if stop is not None and stop.is_set(): report['errors'].append('Abgebrochen.'); break
        if progress: progress(n,len(candidates))
        try:
            p=p.resolve()
            if p in seen: continue
            seen.add(p); st=p.stat()
            old=db.execute('SELECT * FROM tracks WHERE path=?',(str(p),)).fetchone()
            if old and old['mtime_ns']==st.st_mtime_ns and old['bytes']==st.st_size:
                report['duplicates']+=1; report['ids'].append(old['id']); continue
            fp=sha(p)
            duplicate=db.execute('SELECT id,path FROM tracks WHERE fingerprint=? AND path<>?',(fp,str(p))).fetchall()
            if not old and any(Path(x['path']).is_file() for x in duplicate):
                report['duplicates']+=1; report['ids'].append(next(x['id'] for x in duplicate if Path(x['path']).is_file())); continue
            if not old and duplicate:
                tid=duplicate[0]['id']; db.execute('UPDATE tracks SET path=?,mtime_ns=?,bytes=? WHERE id=?',(str(p),st.st_mtime_ns,st.st_size,tid)); db.commit(); report['updated']+=1; report['ids'].append(tid); continue
            meta=probe(p)
            if old:
                db.execute('UPDATE tracks SET fingerprint=?,bytes=?,mtime_ns=?,codec=?,rate=?,channels=?,bits=?,bitrate=?,duration=? WHERE id=?',
                           (fp,st.st_size,st.st_mtime_ns,meta['codec'],meta['rate'],meta['channels'],meta['bits'],meta['bitrate'],meta['duration'],old['id']))
                report['updated']+=1; report['ids'].append(old['id'])
            else:
                vals={**meta,'path':str(p),'fingerprint':fp,'bytes':st.st_size,'mtime_ns':st.st_mtime_ns,'added':now()}
                cur=db.execute('INSERT INTO tracks ('+','.join(vals)+') VALUES ('+','.join('?' for _ in vals)+')',tuple(vals.values()))
                report['added']+=1; report['ids'].append(cur.lastrowid)
            db.commit()
        except Exception as e: report['errors'].append(f'{p}: {e}')
    return report

# ---------- playlist and track edits (UI-independent) ----------

def create_playlist(db,name,parent_id=None,smart=None):
    name=str(name).strip()
    if not name: raise ValueError('Name fehlt.')
    if parent_id and not db.execute("SELECT id FROM playlists WHERE id=? AND smart=''",(parent_id,)).fetchone():
        raise ValueError('Übergeordnete Playlist nicht gefunden.')
    cur=db.execute('INSERT INTO playlists(name,parent_id,smart) VALUES(?,?,?)',(name,parent_id or None,json.dumps(smart) if smart else ''))
    db.commit(); return cur.lastrowid

def rename_playlist(db,pid,name):
    name=str(name).strip()
    if not name: raise ValueError('Name fehlt.')
    db.execute('UPDATE playlists SET name=? WHERE id=?',(name,pid)); db.commit()

def set_smart_rules(db,pid,rules):
    if not db.execute("SELECT id FROM playlists WHERE id=? AND smart<>''",(pid,)).fetchone(): raise ValueError('Keine Smart-Playlist.')
    db.execute('UPDATE playlists SET smart=? WHERE id=?',(json.dumps(rules),pid)); db.commit()

def delete_playlist(db,pid):
    db.execute('DELETE FROM playlists WHERE id=?',(pid,)); db.commit()

def remove_entries(db,pid,ids):
    db.executemany('DELETE FROM entries WHERE playlist_id=? AND track_id=?',[(pid,int(x)) for x in ids]); db.commit()

def reorder(db,pid,ids):
    existing={x[0] for x in db.execute('SELECT track_id FROM entries WHERE playlist_id=?',(pid,))}
    ids=list(map(int,ids))
    if len(ids)!=len(existing) or set(ids)!=existing: raise ValueError('Playlist wurde verändert. Neu laden.')
    db.executemany('UPDATE entries SET position=? WHERE playlist_id=? AND track_id=?',[(i,pid,tid) for i,tid in enumerate(ids)]); db.commit()

EDITABLE=('title','artist','album','genre','bpm','musical_key','energy','tags','notes')

def edit_track(db,tid,fields):
    fields={k:v for k,v in fields.items() if k in EDITABLE}
    if 'bpm' in fields:
        fields['bpm']=None if fields['bpm'] in ('',None) else float(str(fields['bpm']).replace(',','.'))
        if fields['bpm'] is not None and not 0<fields['bpm']<=400: raise ValueError('BPM außerhalb 0–400.')
    if 'energy' in fields:
        fields['energy']=int(fields['energy'])
        if not 0<=fields['energy']<=5: raise ValueError('Energy: 0–5.')
    for k in ('title',):
        if k in fields and not str(fields[k]).strip(): raise ValueError('Titel fehlt.')
    if fields: db.execute('UPDATE tracks SET '+','.join(k+'=?' for k in fields)+' WHERE id=?',(*fields.values(),tid)); db.commit()

def volumes():
    """Mounted external volumes (macOS /Volumes, Linux media mounts) with free space."""
    user=os.environ.get('USER','')
    bases=[Path('/Volumes')] if sys.platform=='darwin' else [Path('/media')/user,Path('/run/media')/user,Path('/mnt')]
    out=[]
    for base in bases:
        if not base.is_dir(): continue
        for p in sorted(base.iterdir()):
            try:
                if p.is_symlink() or not p.is_dir() or (sys.platform=='darwin' and os.path.ismount(p) and p.resolve()==Path('/')): continue
                usage=shutil.disk_usage(p); out.append({'path':str(p),'name':p.name,'free':usage.free,'total':usage.total})
            except OSError: pass
    return out

def add_entries(db,pid,ids):
    if not db.execute('SELECT id FROM playlists WHERE id=? AND smart=\'\'',(pid,)).fetchone(): raise ValueError('Keine bearbeitbare Playlist.')
    pos=db.execute('SELECT COALESCE(MAX(position),-1)+1 FROM entries WHERE playlist_id=?',(pid,)).fetchone()[0]
    for tid in ids:
        db.execute('INSERT OR IGNORE INTO entries VALUES(?,?,?)',(pid,int(tid),pos)); pos+=1

def smart_match(t,r):
    try:
        for k in ('bpm_min','bpm_max','energy_min'):
            val=r.get(k)
            if val is None or val=='': continue
            actual=t['energy'] if k=='energy_min' else t['bpm']
            if actual is None or (actual<float(val) if k.endswith('min') else actual>float(val)): return False
        for k in ('genre','tags','musical_key'):
            if not r.get(k): continue
            if k=='musical_key' and sape_analysis.parse_key(r[k]) is not None:
                # 'Am', 'A minor' and '8A' all mean the same key
                if sape_analysis.parse_key(t[k])!=sape_analysis.parse_key(r[k]): return False
            elif str(r[k]).casefold() not in str(t[k]).casefold(): return False
        return True
    except (TypeError,ValueError): return False

def playlist_tracks(db,pid):
    p=db.execute('SELECT * FROM playlists WHERE id=?',(pid,)).fetchone()
    if not p: raise ValueError('Playlist nicht gefunden.')
    if p['smart']:
        return [dict(t) for t in db.execute('SELECT * FROM tracks ORDER BY title COLLATE NOCASE,id') if smart_match(t,json.loads(p['smart']))]
    return [dict(t) for t in db.execute('SELECT t.* FROM entries e JOIN tracks t ON t.id=e.track_id WHERE e.playlist_id=? ORDER BY e.position,e.track_id',(pid,))]

def clean(name,limit=100):
    name=unicodedata.normalize('NFC',str(name))
    name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',name).strip(' .')
    return (name or 'Untitled')[:limit].rstrip(' .') or 'Untitled'

def playlist_label(db,pid):
    names=[]; seen=set()
    while pid:
        if pid in seen: raise ValueError('Playlist-Zyklus.')
        seen.add(pid)
        p=db.execute('SELECT * FROM playlists WHERE id=?',(pid,)).fetchone()
        if not p: break
        names.append(clean(p['name'],40)); pid=p['parent_id']
    return ' - '.join(reversed(names))

def managed_dir(target):
    target=Path(target).expanduser().resolve()
    if not target.is_dir(): raise ValueError('Zielordner existiert nicht.')
    root=target/'SAPE_EXPORT'
    legacy=target/'CRATE_EXPORT'
    # Reuse a previously managed portable export rather than duplicating its tracks.
    if not root.exists() and not legacy.is_symlink() and (legacy/'.crate-export.json').is_file():
        root=legacy
    if root.is_symlink(): raise ValueError('Exportordner ist ein Symlink.')
    root.mkdir(exist_ok=True)
    marker=root/('.crate-export.json' if root==legacy else '.sape-export.json')
    if not marker.exists() and any(root.iterdir()): raise ValueError('SAPE_EXPORT existiert ohne SAPE-Manifest. Bitte anderes Ziel wählen.')
    if marker.is_symlink(): raise ValueError('Manifest ist ein Symlink.')
    return target,root,marker

def atomic_text(path,content):
    if path.is_symlink(): raise ValueError('Symlink als Ziel nicht erlaubt.')
    fd,tmp=tempfile.mkstemp(prefix='.sape-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as f: f.write(content); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def export_plan(db,pids,convert):
    if not pids: raise ValueError('Mindestens eine Playlist wählen.')
    picks={int(pid):playlist_tracks(db,int(pid)) for pid in pids}
    tracks={t['id']:t for ts in picks.values() for t in ts}
    missing=[t['title'] for t in tracks.values() if not Path(t['path']).is_file()]
    warnings=[t['title'] for t in tracks.values() if compatibility(t)!='ok']
    return picks,tracks,missing,warnings

def conversion_counts(tracks):
    """{'wav': n, 'copy': n} for an export plan with conversion on."""
    out={'wav':0,'copy':0}
    for t in tracks.values(): out[(conversion(t) or {'kind':'copy'})['kind']]+=1
    return out

def portable_export(db,target,pids,convert=False):
    picks,tracks,missing,warnings=export_plan(db,pids,convert)
    if missing: raise ValueError('Fehlende Dateien: '+', '.join(missing[:8]))
    if convert and warnings and not shutil.which('ffmpeg'): raise ValueError('FFmpeg fehlt für die Konvertierung.')
    target,root,marker=managed_dir(target)
    manifest=json.loads(marker.read_text()) if marker.exists() else {'format':1,'tracks':{},'playlists':{}}
    if manifest.get('format')!=1: raise ValueError('Unbekannte Manifestversion.')
    for d in (root/'Music',root/'Playlists'):
        if d.is_symlink(): raise ValueError('Symlink im Exportordner.')
        d.mkdir(exist_ok=True)
    if not marker.exists(): atomic_text(marker,json.dumps(manifest,indent=2))
    copied=converted=skipped=0; rels={}
    for tid,t in tracks.items():
        src=Path(t['path']); st=src.stat()
        if st.st_mtime_ns!=t['mtime_ns'] or st.st_size!=t['bytes'] or sha(src)!=t['fingerprint']:
            raise ValueError(f'Quelldatei geändert: {src.name}. Bitte erneut importieren.')
        conv=conversion(t) if convert else None
        trans=conv is not None
        ext=conv['ext'] if trans else src.suffix.lower()
        name=f"{clean(t['artist']+' - '+t['title'],75)}_{t['fingerprint'][:16]}{'_441' if trans else ''}{ext}"
        rel='Music/'+name; dst=root/rel; rels[tid]=rel
        previous=manifest['tracks'].get(rel,{})
        if dst.is_symlink(): raise ValueError('Symlink im Exportziel.')
        if dst.exists() and previous.get('source')==t['fingerprint'] and previous.get('output')==sha(dst): skipped+=1; continue
        if dst.exists() and not previous: raise ValueError(f'Unbekannte Datei am Ziel: {name}')
        estimate=int((t['duration'] or 0)*44100*4)+1024*1024 if trans else st.st_size
        if shutil.disk_usage(root).free<estimate+1024*1024: raise ValueError('Nicht genügend freier Speicher am Ziel.')
        if not trans and st.st_size>=2**32: raise ValueError('Datei überschreitet FAT32-Limit.')
        fd,tmp=tempfile.mkstemp(prefix='.sape-',suffix=ext,dir=dst.parent); os.close(fd)
        try:
            if trans:
                run=subprocess.run(ffmpeg_args(src,tmp,t,conv),capture_output=True,text=True)
                if run.returncode: raise ValueError('FFmpeg: '+run.stderr[-500:])
                converted+=1
            else: shutil.copy2(src,tmp); copied+=1
            if os.path.getsize(tmp)>=2**32: raise ValueError('Exportdatei überschreitet FAT32-Limit.')
            with open(tmp,'rb') as f: os.fsync(f.fileno())
            fp=sha(tmp); os.replace(tmp,dst)
            manifest['tracks'][rel]={'source':t['fingerprint'],'output':fp}
            atomic_text(marker,json.dumps(manifest,indent=2,ensure_ascii=False))
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
    for pid,ts in picks.items():
        # Stable ID prevents name collisions; renamed playlists leave old exports untouched.
        name=f'{clean(playlist_label(db,pid),100)}_{pid}.m3u8'
        lines=['#EXTM3U']
        for t in ts:
            label=(t['artist']+' - '+t['title']).replace('\r',' ').replace('\n',' ')
            lines.extend([f"#EXTINF:{int(t['duration'] or 0)},{label}",'../'+rels[t['id']]])
        p=root/'Playlists'/name
        if p.exists() and name not in manifest['playlists']: raise ValueError('Unbekannte Playlist am Ziel: '+name)
        atomic_text(p,'\n'.join(lines)+'\n')
        manifest['playlists'][name]={'id':pid,'tracks':len(ts)}
        atomic_text(marker,json.dumps(manifest,indent=2,ensure_ascii=False))
    return {'path':str(root),'copied':copied,'converted':converted,'skipped':skipped,'playlists':len(picks),
            'warnings':warnings if not convert else [],'native':False,'message':'Portabler Export, keine DENONDJ2-Datenbank.'}
