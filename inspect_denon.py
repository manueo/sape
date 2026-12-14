#!/usr/bin/env python3
"""Collect a read-only reference of an Engine Prime legacy export (no audio)."""
import argparse, hashlib, json, sqlite3, zipfile
from pathlib import Path
from datetime import datetime,timezone
AUDIO={'.mp3','.wav','.aiff','.aif','.aac','.m4a','.flac','.ogg','.opus','.alac','.mp4','.wma','.m4p'}
def scan(root,out):
    root=root.expanduser().resolve()
    if not root.is_dir(): raise ValueError('USB-Ordner nicht gefunden')
    if root.name.lower()=='denondj2':
        groups=[root]; anchor=root.parent
    else:
        groups=[x for x in root.iterdir() if x.is_dir() and x.name.lower() in ('denondj2','engine library')]
        if not groups: raise ValueError('Kein DENONDJ2 / Engine Library gefunden. Zuerst echten MCX8000-Export erstellen.')
        anchor=root
    listing=[]; schemas={}; skipped=[]; max_file=25*1024*1024; budget=100*1024*1024
    out=out.expanduser().resolve()
    if out.exists(): raise ValueError('ZIP existiert bereits; bitte neuen Namen wählen.')
    if any(out.is_relative_to(g) for g in groups): raise ValueError('ZIP bitte außerhalb der Quelldaten erstellen.')
    with zipfile.ZipFile(out,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for folder in groups:
            for p in sorted(folder.rglob('*')):
                if not p.is_file() or p.is_symlink(): continue
                rel=str(p.relative_to(anchor)); n=p.stat().st_size
                row={'path':rel,'bytes':n}; listing.append(row)
                if p.suffix.lower() in AUDIO: row['kind']='audio (excluded)'; continue
                with p.open('rb') as f: head=f.read(32)
                row['header_hex']=head.hex()
                # Audio files without conventional extensions: recognize common signatures.
                if head.startswith((b'ID3',b'fLaC',b'OggS')) or (head.startswith(b'RIFF') and head[8:12]==b'WAVE') or (head.startswith(b'FORM') and head[8:12] in (b'AIFF',b'AIFC')) or head[4:8]==b'ftyp':
                    row['kind']='audio signature (excluded)'; continue
                if n>max_file or n>budget: skipped.append(rel); continue
                if head.startswith(b'SQLite format 3\x00'):
                    try:
                        with sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True) as db:
                            schemas[rel]=[dict(name=x[0],type=x[1],sql=x[2]) for x in db.execute('SELECT name,type,sql FROM sqlite_master ORDER BY name')]
                    except sqlite3.Error as e: schemas[rel]=str(e)
                payload=p.read_bytes(); row['sha256']=hashlib.sha256(payload).hexdigest(); z.writestr('reference/'+rel,payload); budget-=len(payload)
        z.writestr('inventory.json',json.dumps({'date':datetime.now(timezone.utc).isoformat(),'files':listing,'schemas':schemas,'size_skipped':skipped},ensure_ascii=False,indent=2))
    print(f'{out} — {len(listing)} Dateieinträge, {len(schemas)} SQLite-Schemata. Prüfe ZIP vor Upload; Metadaten können Tracknamen/Pfade enthalten.')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('--out',type=Path,default=Path.home()/'Desktop'/'MCX8000-reference.zip');a=p.parse_args();scan(a.source,a.out)
