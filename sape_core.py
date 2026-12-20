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

def _table_columns(db,table):
    return {r[1] for r in db.execute(f'PRAGMA table_info({table})')}

# What this version adds to a library of an older one (all additive: older SAPE versions keep
# working with the library, they ignore what they do not know).
NEW_TABLES=('hot_cues','loops','sort_logics')
NEW_COLUMNS={'tracks':('bitrate','cue'),'playlists':('export_sort','quick_key')}

def needs_update(db):
    """An existing library lacks tables or columns of this version (a new, empty file does not count)."""
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'tracks' not in tables: return False
    if any(t not in tables for t in NEW_TABLES): return True
    return any(col not in _table_columns(db,table) for table,cols in NEW_COLUMNS.items() for col in cols)

def init(path, backup=True):
    """Creates the library or brings an older one up to this version. Before an older library is
    changed, a complete copy goes to Backups/ next to it (sape_backup, kind 'update')."""
    path=Path(path)
    if backup and path.is_file():
        with contextlib.closing(connect(path)) as db:
            update=needs_update(db)
            if update:
                import sape_backup
                try: print('Sicherung vor dem Update:',sape_backup.create(db,path.parent/sape_backup.FOLDER,'update'),flush=True)
                except Exception as e: print('Sicherung vor dem Update fehlgeschlagen:',e,file=sys.stderr,flush=True)
    with contextlib.closing(connect(path)) as db, db:
        had_sorts='sort_logics' in {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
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
        CREATE TABLE IF NOT EXISTS hot_cues(
          track_id INTEGER REFERENCES tracks(id) ON DELETE CASCADE,
          slot INTEGER NOT NULL CHECK(slot BETWEEN 1 AND 8), position REAL NOT NULL,
          PRIMARY KEY(track_id,slot));
        CREATE TABLE IF NOT EXISTS loops(
          track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
          start REAL NOT NULL, end REAL NOT NULL, beats INTEGER);
        CREATE TABLE IF NOT EXISTS sort_logics(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, keys TEXT NOT NULL DEFAULT '[]');
        """)
        # added in 0.5: NULL = not probed yet (filled in the background), 0 = unknown
        cols=_table_columns(db,'tracks')
        if 'bitrate' not in cols:
            db.execute('ALTER TABLE tracks ADD COLUMN bitrate INTEGER')
        # added in 0.8: the main cue set by hand; NULL = the automatic cue from the analysis
        if 'cue' not in cols:
            db.execute('ALTER TABLE tracks ADD COLUMN cue REAL')
        # added in 0.9: order on export (NULL = like the parent playlist, 0 = playlist order,
        # else a sort_logics id) and the quick key ⌘1–⌘9 for sorting tracks in
        cols=_table_columns(db,'playlists')
        if 'export_sort' not in cols:
            db.execute('ALTER TABLE playlists ADD COLUMN export_sort INTEGER')
        if 'quick_key' not in cols:
            db.execute('ALTER TABLE playlists ADD COLUMN quick_key INTEGER')
        if not had_sorts:
            db.executemany('INSERT INTO sort_logics(name,keys) VALUES(?,?)',[(n,json.dumps(k)) for n,k in DEFAULT_SORTS])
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
# AAC 64–320 kbps; always 44.1 kHz stereo, on FAT16/FAT32.
def playable(t):
    """The MCX8000 can play the file as it is."""
    if not t.get('codec') or not t.get('rate') or not t.get('channels'): return False
    ext=Path(t['path']).suffix.lower(); codec=t['codec']
    if t['rate']!=44100 or t['channels']!=2: return False
    if ext=='.mp3' and codec=='mp3': return True
    if ext in ('.aac','.m4a') and codec=='aac' and not (t.get('bitrate') and t['bitrate']<64000): return True
    return ext in ('.wav','.aif','.aiff') and codec.startswith('pcm_') and t.get('bits') in (16,24)

# Device tests 2026-12-16: the MCX8000 reads the analysis (waveform, beat grid, cue) of an MP3 from
# .DDJMEMO/<name>.mmp, of a WAV from .DDJMEMO/<name>.mwv (mcx8000.memo_suffix). Which name it wants for
# AIFF is unknown, so AIFF becomes WAV on export; the audio stays identical.
def compatibility(t):
    """'ok' = copied unchanged on export, 'convert' = converted on export (conversion()), 'unknown' = not probed."""
    if not t['codec'] or not t['rate'] or not t['channels']: return 'unknown'
    return 'ok' if playable(t) and Path(t['path']).suffix.lower() not in ('.aif','.aiff') else 'convert'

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

# Lossless sources become the plainest WAV: 16 bit, 44.1 kHz, stereo, canonical 44-byte PCM header,
# no extra chunks. 16/44.1 sources come out bit-identical.
PLAIN_WAV={'kind':'wav','ext':'.wav','bits':16,'label':'WAV 16/44.1','bytes_per_second':176400,
           'codec':['-c:a','pcm_s16le']}
# Lossy sources become MP3 320 kbps CBR, 44.1 kHz, stereo: a WAV of them would only be bigger. FFmpeg
# writes an Info header with the LAME encoder delay (576) and padding, so decoders see exactly the
# samples of the source and the beat grid stays sample-exact. The encoder string is set to what
# libmp3lame is, "LAME3.100" (FFmpeg would write "Lavc…"): the MP3s the MCX8000 showed at once carry
# "LAME3.99r", and some decoders read the delay only after "LAME".
PLAIN_MP3={'kind':'mp3','ext':'.mp3','label':'MP3 320 kbps','bytes_per_second':40000,
           'codec':['-c:a','libmp3lame','-b:a','320k','-compression_level','2','-metadata:s:a:0','encoder=LAME3.100']}

def conversion(t):
    """What the export writes for the MCX8000: None = copy unchanged, PLAIN_WAV for lossless sources
    (FLAC, ALAC, AIFF, WAV in other formats), PLAIN_MP3 for lossy ones (OGG, Opus, WMA, MP3/AAC that
    the MCX8000 does not play)."""
    if compatibility(t)!='convert': return None
    return PLAIN_WAV if is_lossless(t) else PLAIN_MP3

def estimated_bytes(t,conv):
    """Upper estimate of the converted file's size, for free space and the FAT32 limit."""
    return int((t.get('duration') or 0)*conv['bytes_per_second'])+1024*1024

@functools.lru_cache(maxsize=1)
def _soxr():
    try: return 'enable-libsoxr' in subprocess.run(['ffmpeg','-hide_banner','-buildconf'],capture_output=True,text=True,timeout=10).stdout
    except (OSError,subprocess.SubprocessError): return False

@functools.lru_cache(maxsize=1)
def mp3_encoder():
    """FFmpeg can write MP3 (needs libmp3lame)."""
    try: return bool(re.search(r'^\s*A\S*\s+libmp3lame\b',subprocess.run(['ffmpeg','-hide_banner','-encoders'],capture_output=True,text=True,timeout=10).stdout,re.M))
    except (OSError,subprocess.SubprocessError): return False

MP3_MISSING='Diesem FFmpeg fehlt der MP3-Encoder (libmp3lame). Bitte ein FFmpeg mit libmp3lame installieren, z. B. über Homebrew.'

def ffmpeg_args(src,dst,t,conv):
    """FFmpeg command for one export file, 44.1 kHz stereo, long resampling filter where the rate differs.
    WAV: 16 bit, dither when the source has more than 16 bit or is resampled; no tags, no LIST/INFO chunk,
    so the header is the canonical 44 bytes. MP3: 320 kbps CBR; title, artist, album and genre from SAPE."""
    resample='resampler=soxr:precision=28' if _soxr() else 'filter_size=64:phase_shift=10:cutoff=0.97'
    if conv['kind']=='wav':
        exact=is_lossless(t) and t.get('rate')==44100 and (t.get('bits') or 16)<=16
        af=[] if exact else ['-af',f'aresample=44100:{resample}:dither_method=triangular']
        return ['ffmpeg','-v','error','-y','-i',str(src),'-map','0:a:0','-map_metadata','-1','-fflags','+bitexact',
                '-flags:a','+bitexact',*af,'-ar','44100','-ac','2',*conv['codec'],'-f','wav',str(dst)]
    af=[] if t.get('rate')==44100 else ['-af',f'aresample=44100:{resample}']
    tags=[]
    for key in ('title','artist','album','genre'):
        value=str(t.get(key) or '').replace('\x00','').strip()
        if value: tags+=['-metadata',f'{key}={value}']
    return ['ffmpeg','-v','error','-y','-i',str(src),'-map','0:a:0','-map_metadata','-1',*tags,
            *af,'-ar','44100','-ac','2',*conv['codec'],'-write_id3v1','0','-f','mp3',str(dst)]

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
    conv=conversion(t)
    after=('.\nErst beim Export entsteht eine einfache WAV (16 bit, 44.1 kHz, Stereo) auf dem Ziel.' if conv['kind']=='wav' else
           '.\nErst beim Export entsteht eine MP3 (320 kbps, 44.1 kHz, Stereo) auf dem Ziel. Aus verlustbehaftetem Audio würde eine WAV nur größer, nicht besser.')
    after+=' Das Original bleibt unverändert.'
    name=format_name(t)
    if playable(t): return f'{name} spielt der MCX8000 zwar, ob er die Wellenform dazu fertig liest, ist aber ungetestet'+after
    why=[]
    ext=Path(t['path']).suffix.lower(); codec=(t.get('codec') or '').lower()
    known=(ext=='.mp3' and codec=='mp3') or (ext in ('.aac','.m4a') and codec=='aac') or (ext in ('.wav','.aif','.aiff') and codec.startswith('pcm_'))
    if not known: why.append(f'Format {name} spielt der MCX8000 nicht')
    elif codec.startswith('pcm_') and t.get('bits') not in (16,24): why.append(f"{t.get('bits')} bit statt 16/24 bit")
    elif codec=='aac' and t.get('bitrate') and t['bitrate']<64000: why.append(f"AAC unter 64 kbps")
    if t.get('rate') and t['rate']!=44100: why.append(f"{_khz(t['rate'])} kHz statt 44.1 kHz")
    if t.get('channels') and t['channels']!=2: why.append('Mono' if t['channels']==1 else f"{t['channels']} Kanäle")
    return ('; '.join(why) or 'Nicht MCX-tauglich')+after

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

def eject_command(path):
    """Command that safely ejects the drive mounted at path (like Finder's ⏏), or None if it is no mounted volume.

    macOS: diskutil flushes the write cache and ejects the whole stick. Linux: gio (desktop) or umount."""
    p=Path(path)
    try:
        if p.is_symlink() or not os.path.ismount(p) or p.resolve()==Path('/'): return None
    except OSError: return None
    if sys.platform=='darwin': return ['/usr/sbin/diskutil','eject',str(p)]
    if shutil.which('gio'): return ['gio','mount','--eject',str(p)]
    return ['umount',str(p)]

def volume_for(path,vols):
    """Mount path of the volume (from volumes()) that contains path, else None."""
    try: p=Path(path).expanduser().resolve()
    except OSError: return None
    for v in vols:
        try: root=Path(v['path']).resolve()
        except OSError: continue
        if p==root or p.is_relative_to(root): return v['path']
    return None

def add_entries(db,pid,ids):
    """Appends tracks to a normal playlist; tracks already in it stay where they are.
    Returns the ids that were really added (for undo)."""
    if not db.execute('SELECT id FROM playlists WHERE id=? AND smart=\'\'',(pid,)).fetchone(): raise ValueError('Keine bearbeitbare Playlist.')
    pos=db.execute('SELECT COALESCE(MAX(position),-1)+1 FROM entries WHERE playlist_id=?',(pid,)).fetchone()[0]
    added=[]
    for tid in ids:
        if db.execute('INSERT OR IGNORE INTO entries VALUES(?,?,?)',(pid,int(tid),pos)).rowcount: added.append(int(tid))
        pos+=1
    return added

def entry_positions(db,pid,ids):
    """[(track id, position)] of the given tracks in a playlist, to put them back after removing (undo)."""
    ids=[int(x) for x in ids]
    if not ids: return []
    q=f"SELECT track_id,position FROM entries WHERE playlist_id=? AND track_id IN ({','.join('?'*len(ids))})"
    return [(r[0],r[1]) for r in db.execute(q,(pid,*ids))]

def restore_entries(db,pid,pairs):
    """Puts removed entries back at their old positions (undo of remove_entries)."""
    if not db.execute('SELECT id FROM playlists WHERE id=? AND smart=\'\'',(pid,)).fetchone(): raise ValueError('Playlist gibt es nicht mehr.')
    # tracks deleted from the library in the meantime are skipped
    db.executemany('INSERT OR IGNORE INTO entries SELECT ?,id,? FROM tracks WHERE id=?',[(pid,int(p),int(t)) for t,p in pairs]); db.commit()

QUICK_KEYS=range(1,10)

def set_quick_key(db,pid,key):
    """Quick key ⌘1–⌘9 for sorting tracks into a playlist; each key belongs to one playlist. None removes it."""
    if key is not None:
        key=int(key)
        if key not in QUICK_KEYS: raise ValueError('Schnelltaste: nur 1–9.')
        if not db.execute("SELECT id FROM playlists WHERE id=? AND smart=''",(pid,)).fetchone(): raise ValueError('Nur normale Playlists bekommen eine Schnelltaste.')
        db.execute('UPDATE playlists SET quick_key=NULL WHERE quick_key=?',(key,))
    db.execute('UPDATE playlists SET quick_key=? WHERE id=?',(key,pid)); db.commit()

def quick_key_playlist(db,key):
    r=db.execute("SELECT id FROM playlists WHERE quick_key=? AND smart='' ORDER BY id LIMIT 1",(int(key),)).fetchone()
    return r[0] if r else None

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

def playlist_tracks(db,pid,deep=False):
    """Tracks of a playlist. deep: followed by the tracks of all sub-playlists (tree order, each track once),
    like a folder that shows everything inside it."""
    p=db.execute('SELECT * FROM playlists WHERE id=?',(pid,)).fetchone()
    if not p: raise ValueError('Playlist nicht gefunden.')
    if p['smart']:
        own=[dict(t) for t in db.execute('SELECT * FROM tracks ORDER BY title COLLATE NOCASE,id') if smart_match(t,json.loads(p['smart']))]
    else:
        own=[dict(t) for t in db.execute('SELECT t.* FROM entries e JOIN tracks t ON t.id=e.track_id WHERE e.playlist_id=? ORDER BY e.position,e.track_id',(pid,))]
    if not deep: return own
    out,seen=[],set()
    for t in own+[t for child in playlist_children(db,pid) for t in playlist_tracks(db,child,True)]:
        if t['id'] not in seen: seen.add(t['id']); out.append(t)
    return out

def playlist_children(db,pid):
    return [r[0] for r in db.execute('SELECT id FROM playlists WHERE parent_id IS ? ORDER BY name COLLATE NOCASE,id',(pid,))]

def playlist_descendants(db,pid):
    out=[]; todo=playlist_children(db,pid)
    while todo:
        x=todo.pop(0); out.append(x); todo.extend(playlist_children(db,x))
    return out

def playlist_path(db,pid):
    """Names from the top level down to the playlist, e.g. ['Techno', 'Raw']."""
    names=[]; seen=set()
    while pid:
        if pid in seen: raise ValueError('Playlist-Zyklus.')
        seen.add(pid)
        p=db.execute('SELECT name,parent_id FROM playlists WHERE id=?',(pid,)).fetchone()
        if not p: break
        names.append(p['name']); pid=p['parent_id']
    return list(reversed(names))

def move_playlist(db,pid,parent_id):
    """Moves a playlist (with everything below it) into parent_id, or to the top level with None."""
    if not db.execute('SELECT id FROM playlists WHERE id=?',(pid,)).fetchone(): raise ValueError('Playlist nicht gefunden.')
    if parent_id is not None:
        parent_id=int(parent_id)
        if parent_id==pid or parent_id in playlist_descendants(db,pid): raise ValueError('Eine Playlist kann nicht in sich selbst liegen.')
        if not db.execute("SELECT id FROM playlists WHERE id=? AND smart=''",(parent_id,)).fetchone():
            raise ValueError('Ziel ist keine normale Playlist.')
    db.execute('UPDATE playlists SET parent_id=? WHERE id=?',(parent_id,pid)); db.commit()

def playlists_from_folders(db,root,depth=1):
    """Playlists that mirror the folders on disk: the chosen folder becomes a playlist, each subfolder
    (up to `depth` levels) a sub-playlist. Every library track below the folder lands in the playlist of
    its folder (deeper folders count to their ancestor at `depth`). Existing playlists with the same name
    in the same place are reused, so running it again only adds what is new."""
    root=Path(root).expanduser().resolve()
    if not root.is_dir(): raise ValueError('Ordner existiert nicht.')
    depth=max(0,int(depth))
    def node(name,parent):
        row=db.execute("SELECT id FROM playlists WHERE parent_id IS ? AND smart='' AND name=? COLLATE NOCASE",(parent,name)).fetchone()
        if row: return row[0],False
        return db.execute("INSERT INTO playlists(name,parent_id,smart) VALUES(?,?,'')",(name,parent)).lastrowid,True
    made,added=0,0; ids={}
    top,new=node(root.name or str(root),None); made+=new
    for t in db.execute('SELECT id,path FROM tracks ORDER BY path'):
        try: rel=Path(t['path']).resolve().relative_to(root)
        except (ValueError,OSError): continue
        pid=top
        for part in rel.parent.parts[:depth]:
            key=(pid,part.casefold())
            if key not in ids:
                ids[key],new=node(part,pid); made+=new
            pid=ids[key]
        before=db.total_changes
        add_entries(db,pid,[t['id']]); added+=db.total_changes-before
    db.commit()
    return {'playlist':top,'created':made,'added':added}

# ---------- sort logics: the order of a playlist on export ----------

SORT_FIELDS=[('artist','Künstler'),('title','Titel'),('album','Album'),('genre','Genre'),('bpm','BPM'),
             ('key','Tonart (Camelot)'),('energy','Energy'),('lufs','Lautheit (LUFS)'),('duration','Dauer'),
             ('added','Hinzugefügt'),('tags','Tags'),('file','Dateiname'),('position','Playlist-Reihenfolge')]
SORT_LABEL=dict(SORT_FIELDS)
SORT_LEVELS=4
# put into a library once, when it gets sort logics; afterwards they belong to the user
DEFAULT_SORTS=[('Künstler A–Z',[['artist','asc'],['title','asc']]),
               ('Künstler Z–A',[['artist','desc'],['title','asc']]),
               ('Titel A–Z',[['title','asc']]),
               ('BPM aufsteigend',[['bpm','asc'],['artist','asc']]),
               ('BPM absteigend',[['bpm','desc'],['artist','asc']]),
               ('Tonart (Camelot), dann BPM',[['key','asc'],['bpm','asc']]),
               ('Energy, dann BPM',[['energy','asc'],['bpm','asc']]),
               ('Neueste zuerst',[['added','desc']])]
ORDER_NAME='Playlist-Reihenfolge'

def _clean_keys(keys):
    out=[]
    for k in keys or []:
        field,direction=(list(k)+['asc'])[:2]
        if field not in SORT_LABEL: raise ValueError(f'Unbekanntes Sortierfeld: {field}')
        if direction not in ('asc','desc'): raise ValueError('Richtung: asc oder desc.')
        if field not in (f for f,_ in out): out.append([field,direction])
    if not out: raise ValueError('Mindestens ein Sortierfeld wählen.')
    return out[:SORT_LEVELS]

def sort_logics(db):
    """[{'id','name','keys'}] in the order they were made."""
    out=[]
    for r in db.execute('SELECT id,name,keys FROM sort_logics ORDER BY id'):
        try: keys=_clean_keys(json.loads(r['keys']))
        except (ValueError,TypeError): keys=[]
        out.append({'id':r['id'],'name':r['name'],'keys':keys})
    return out

def save_sort_logic(db,lid,name,keys):
    """Creates (lid None) or changes a sort logic; returns its id."""
    name=str(name).strip()
    if not name: raise ValueError('Name fehlt.')
    keys=json.dumps(_clean_keys(keys))
    if lid is None: lid=db.execute('INSERT INTO sort_logics(name,keys) VALUES(?,?)',(name,keys)).lastrowid
    else: db.execute('UPDATE sort_logics SET name=?,keys=? WHERE id=?',(name,keys,lid))
    db.commit(); return lid

def delete_sort_logic(db,lid):
    """Playlists that used it go back to 'like the parent'."""
    db.execute('UPDATE playlists SET export_sort=NULL WHERE export_sort=?',(lid,))
    db.execute('DELETE FROM sort_logics WHERE id=?',(lid,)); db.commit()

def set_export_sort(db,pid,value):
    """None = like the parent playlist (top level: playlist order), 0 = playlist order, else a logic id."""
    if value not in (None,0) and not db.execute('SELECT id FROM sort_logics WHERE id=?',(int(value),)).fetchone():
        raise ValueError('Sortierlogik nicht gefunden.')
    db.execute('UPDATE playlists SET export_sort=? WHERE id=?',(None if value is None else int(value),pid)); db.commit()

def _logic(db,value):
    """{'id','name','keys'} for a stored value: 0 or an unknown id is the playlist order (keys [])."""
    if value:
        r=db.execute('SELECT id,name,keys FROM sort_logics WHERE id=?',(int(value),)).fetchone()
        if r:
            try: return {'id':r['id'],'name':r['name'],'keys':_clean_keys(json.loads(r['keys']))}
            except (ValueError,TypeError): pass
    return {'id':0,'name':ORDER_NAME,'keys':[]}

def effective_sort(db,pid):
    """The order a playlist gets on export: its own setting, else that of the nearest parent with one,
    else the playlist order. Adds 'from': the playlist the setting comes from (None: nobody set one)."""
    seen=set(); at=pid
    while at and at not in seen:
        seen.add(at)
        p=db.execute('SELECT parent_id,export_sort FROM playlists WHERE id=?',(at,)).fetchone()
        if not p: break
        if p['export_sort'] is not None: return {**_logic(db,p['export_sort']),'from':at}
        at=p['parent_id']
    return {**_logic(db,0),'from':None}

def _fold(text):
    """Text sort key: case and accents ignored (Ä like A), numbers by value (Track 2 before Track 10)."""
    s=''.join(ch for ch in unicodedata.normalize('NFKD',str(text or '')) if not unicodedata.combining(ch)).casefold().strip()
    if not s: return None
    return [int(x) if i%2 else x for i,x in enumerate(re.split(r'(\d+)',s))]

def sort_value(t,field,index=0):
    """Sort key of one track for one field; None sorts last in both directions."""
    if field=='position': return index
    if field in ('artist','title','album','genre','tags'): return _fold(t.get(field))
    if field=='file': return _fold(Path(t.get('path') or '').name)
    if field=='added': return t.get('added') or None
    if field=='energy': return t.get('energy') or None          # 0 = no energy set
    if field=='key':
        code=sape_analysis.camelot(sape_analysis.parse_key(t.get('musical_key') or ''))
        try: return (int(code[:-1]),code[-1])
        except (TypeError,ValueError,IndexError): return None
    v=t.get(field)                                              # bpm, lufs, duration
    try: v=float(v)
    except (TypeError,ValueError): return None
    return v if math.isfinite(v) else None

def sort_tracks(tracks,keys):
    """Tracks in the order of the sort keys [[field,'asc'|'desc'], ...]; ties keep the playlist order.
    Missing values (no BPM, no key …) go to the end in both directions."""
    out=list(enumerate(tracks))
    for field,direction in reversed(keys or []):
        vals=[(sort_value(t,field,i),i,t) for i,t in out]
        have=[x for x in vals if x[0] is not None]
        have.sort(key=lambda x:x[0],reverse=direction=='desc')   # stable, also reversed
        out=[(i,t) for _,i,t in have]+[(i,t) for v,i,t in vals if v is None]
    return [t for _,t in out]

def _with_lufs(db,tracks):
    lufs={r[0]:r[1] for r in db.execute('SELECT track_id,lufs FROM analysis')}
    return [{**t,'lufs':lufs.get(t['id'])} for t in tracks]

def ordered_tracks(db,pid,sort=None):
    """Tracks of a playlist with everything below it, in export order.
    sort: None = as set for the playlist (effective_sort), 0 = playlist order, or a sort logic id."""
    tracks=playlist_tracks(db,pid,deep=True)
    keys=(effective_sort(db,pid) if sort is None else _logic(db,sort))['keys']
    if any(f=='lufs' for f,_ in keys): tracks=_with_lufs(db,tracks)
    return sort_tracks(tracks,keys)

# ---------- hot cues (8 like the MCX8000 pads) ----------

HOT_CUES=8

def hot_cues(db,tid):
    """{slot: seconds} of a track; slots 1-8."""
    return {r['slot']:r['position'] for r in db.execute('SELECT slot,position FROM hot_cues WHERE track_id=? ORDER BY slot',(tid,))}

def set_hot_cue(db,tid,slot,position):
    slot=int(slot); position=float(position)
    if not 1<=slot<=HOT_CUES: raise ValueError(f'Hot Cue {slot}: nur 1–{HOT_CUES}.')
    if not math.isfinite(position) or position<0: raise ValueError('Position ungültig.')
    db.execute('INSERT OR REPLACE INTO hot_cues(track_id,slot,position) VALUES(?,?,?)',(tid,slot,round(position,4))); db.commit()

def delete_hot_cue(db,tid,slot):
    db.execute('DELETE FROM hot_cues WHERE track_id=? AND slot=?',(tid,int(slot))); db.commit()

def _seconds(value,what):
    value=float(value)
    if not math.isfinite(value) or value<0: raise ValueError(f'{what}: Position ungültig.')
    return round(value,4)

def set_cue(db,tid,position):
    """Main cue (start point) set by hand. None: back to the automatic cue of the analysis."""
    db.execute('UPDATE tracks SET cue=? WHERE id=?',(None if position is None else _seconds(position,'Cue'),tid)); db.commit()

LOOP_BEATS=(4,8,16,32)

def track_loop(db,tid):
    """The track's saved loop: {'start','end','beats'} in seconds, or None."""
    r=db.execute('SELECT start,end,beats FROM loops WHERE track_id=?',(tid,)).fetchone()
    return dict(r) if r else None

def set_loop(db,tid,start,end,beats=None):
    start,end=_seconds(start,'Loop'),_seconds(end,'Loop')
    if end<=start: raise ValueError('Loop: das Ende muss nach dem Anfang liegen.')
    db.execute('INSERT OR REPLACE INTO loops(track_id,start,end,beats) VALUES(?,?,?,?)',(tid,start,end,beats)); db.commit()

def delete_loop(db,tid):
    db.execute('DELETE FROM loops WHERE track_id=?',(tid,)); db.commit()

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

APPLEDOUBLE_MAGIC=b'\x00\x05\x16\x07'

def remove_appledouble(root):
    """Delete macOS AppleDouble files ("._name") in and next to root. Returns how many were removed.

    On FAT32 macOS keeps extended attributes (e.g. com.apple.provenance, added to every file a process
    writes) in a "._" sibling. Players see them as broken tracks/playlists. Only files that start with
    the AppleDouble signature are deleted; removing one also drops the attribute for good."""
    root=Path(root)
    if not root.is_dir() or root.is_symlink(): return 0
    candidates=[root.parent/('._'+root.name)]
    for dirpath,_dirnames,filenames in os.walk(root,onerror=lambda _e:None,followlinks=False):
        candidates.extend(Path(dirpath)/name for name in filenames if name.startswith('._'))
    removed=0
    for p in candidates:
        try:
            if p.is_symlink() or not p.is_file(): continue
            with open(p,'rb') as f:
                if f.read(4)!=APPLEDOUBLE_MAGIC: continue
            p.unlink(); removed+=1
        except OSError: pass
    return removed

def export_plan(db,pids,convert,sort=None):
    """sort: None = each playlist in the order set for it, 0 = playlist order, else a sort logic id for all."""
    if not pids: raise ValueError('Mindestens eine Playlist wählen.')
    picks={int(pid):ordered_tracks(db,int(pid),sort) for pid in pids}
    tracks={t['id']:t for ts in picks.values() for t in ts}
    missing=[t['title'] for t in tracks.values() if not Path(t['path']).is_file()]
    warnings=[t['title'] for t in tracks.values() if compatibility(t)!='ok']
    return picks,tracks,missing,warnings

def conversion_counts(tracks):
    """{'wav': n, 'mp3': n, 'copy': n} for an export plan with conversion on."""
    out={'wav':0,'mp3':0,'copy':0}
    for t in tracks.values(): out[(conversion(t) or {'kind':'copy'})['kind']]+=1
    return out

def portable_export(db,target,pids,convert=False,sort=None):
    picks,tracks,missing,warnings=export_plan(db,pids,convert,sort)
    if missing: raise ValueError('Fehlende Dateien: '+', '.join(missing[:8]))
    if convert and warnings and not shutil.which('ffmpeg'): raise ValueError('FFmpeg fehlt für die Konvertierung.')
    if convert and any((conversion(t) or {}).get('kind')=='mp3' for t in tracks.values()) and not mp3_encoder(): raise ValueError(MP3_MISSING)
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
        estimate=estimated_bytes(t,conv) if trans else st.st_size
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
    remove_appledouble(root)
    return {'path':str(root),'copied':copied,'converted':converted,'skipped':skipped,'playlists':len(picks),
            'warnings':warnings if not convert else [],'native':False,'message':'Portabler Export, keine DENONDJ2-Datenbank.'}

# ---------- M3U: playlists that point to the files where they are (nothing is copied) ----------

M3U_EXTS=('.m3u','.m3u8')

def m3u_files(db,pids,folder,layout='flat',ext='.m3u'):
    """{playlist id: file} for exporting playlists into folder.
    layout 'flat': all in folder, named by their path ("Techno - Raw.m3u");
    layout 'tree': subfolders like the playlist tree ("Techno/Raw.m3u", next to "Techno.m3u")."""
    if ext not in M3U_EXTS: raise ValueError('Endung: .m3u oder .m3u8')
    folder=Path(folder).expanduser().resolve()
    out,used={},set()
    for pid in dict.fromkeys(int(p) for p in pids):
        names=playlist_path(db,pid)
        if not names: raise ValueError(f'Playlist {pid} nicht gefunden.')
        if layout=='tree':
            parts=[clean(n,80) for n in names]; base=folder.joinpath(*parts[:-1])/parts[-1]
        else: base=folder/clean(' - '.join(names),120)
        f,n=base.with_name(base.name+ext),2
        while str(f).casefold() in used:
            f=base.with_name(f'{base.name} ({n}){ext}'); n+=1
        used.add(str(f).casefold()); out[pid]=f
    return out

def m3u_text(tracks,playlist_file,relative=True):
    """Extended M3U (UTF-8). relative: paths from the folder of the playlist file, else absolute."""
    base=Path(playlist_file).parent
    lines=['#EXTM3U']
    for t in tracks:
        label=' - '.join(x for x in (t.get('artist'),t.get('title')) if x)
        label=' '.join(label.split()) or Path(t['path']).stem
        secs=int(round(t['duration'])) if t.get('duration') else -1
        lines+=[f'#EXTINF:{secs},{label}',os.path.relpath(t['path'],base) if relative else str(t['path'])]
    return '\n'.join(lines)+'\n'

def m3u_plan(db,pids,folder,layout='flat',ext='.m3u',sort=None):
    """[{'pid','file','tracks'}] and how many files exist already and how many tracks are missing."""
    if not pids: raise ValueError('Mindestens eine Playlist wählen.')
    files=m3u_files(db,pids,folder,layout,ext)
    items=[{'pid':pid,'file':f,'tracks':ordered_tracks(db,pid,sort)} for pid,f in files.items()]
    existing=sum(1 for x in items if x['file'].exists())
    missing=len({t['id'] for x in items for t in x['tracks'] if not Path(t['path']).is_file()})
    return items,existing,missing

def export_m3u(db,pids,folder,relative=True,layout='flat',ext='.m3u',sort=None):
    """Writes one M3U file per playlist (with the tracks of its sub-playlists, in export order).
    Files of the same name are replaced; nothing else in the folder is touched."""
    folder=Path(folder).expanduser()
    if not folder.is_dir(): raise ValueError('Zielordner existiert nicht.')
    items,existing,missing=m3u_plan(db,pids,folder,layout,ext,sort)
    for x in items:
        if x['file'].is_symlink() or (x['file'].exists() and not x['file'].is_file()): raise ValueError(f"Kein normales Ziel: {x['file'].name}")
    for x in items:
        x['file'].parent.mkdir(parents=True,exist_ok=True)
        atomic_text(x['file'],m3u_text(x['tracks'],x['file'],relative))
    return {'path':str(folder.resolve()),'playlists':len(items),'entries':sum(len(x['tracks']) for x in items),
            'replaced':existing,'missing':missing,'files':[str(x['file']) for x in items]}
