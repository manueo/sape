"""Write a native Denon MCX8000 (DENONDJ2) library from the SAPE database.

The exporter builds a complete legacy library without Engine Prime:

* ``DENONDJ2/DDJ_MUSIC/...`` audio plus ``.DDJMEMO/*.mmp`` (MP3) or ``*.mwv`` (WAV) performance memos;
* ``DENONDJ2/.PLAYLIST/*.dpl`` playlists;
* ``DENONDJ2/egiWork/{0,1,2,3}.egi`` with the same core page layout as the
  616-track Engine Prime reference.

The search/Ngram index and the optional ``4.egi`` extension are not generated.
The core library (playlists, tracks, sorting and beat grids) is complete.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import sape_analysis as an
import sape_core as c
import mcx8000 as mx
from mcx_templates import PAGES as TEMPLATES

PAGE_SIZE = 16384
SLOT_SIZE = 129
SLOTS_PER_PAGE = 126
POOL_CAPACITY = PAGE_SIZE - 8
BASE_PAGES = 70                      # 0..69 fixed, dynamic leaves start at 70
GROUP_RECORDS_PER_PAGE = 682         # 24-byte records on one 1.egi page
GROUP_RECORDS_SPLIT = 545            # Engine Prime leaves 80 % on a page it splits
MAX_TRACKS = 2046                    # one pointer page per master table
DENONDJ2 = 'DENONDJ2'
DDJ_MUSIC = 'DENONDJ2/DDJ_MUSIC/'

MASTER_ORDER = [
    'MSC_MST', 'MSC_TITLE', 'MSC_MEMO', 'MSC_ISFILE', 'GNR_MST', 'ART_MST',
    'ALB_MST', 'PTH_MST', 'CMM_MST', 'MSK_MST', 'FNM_MST', 'LBL_MST',
]
GROUP_ORDER = [
    'PTH_TBL', 'CMM_TBL', 'MSK_TBL', 'GNR_TBL', 'ART_TBL', 'ALB_TBL', 'BPM_TBL',
    'PBC_TBL', 'RYR_TBL', 'DAD_TBL', 'DRT_TBL', 'TRN_TBL', 'FNM_TBL', 'MEM_TBL',
    'LBL_TBL', 'BTR_TBL',
]
SORT_ORDER = [
    'TTL_SRT', 'TTB_SRT', 'GNRSRT', 'ART_SRT', 'ALB_SRT', 'CMM_SRT', 'MSK_SRT',
    'PTH_SRT', 'LBL_SRT', 'FNM_SRT', 'FPT_SRT', 'TTL_UNQ_SRT', 'GNR_UNQ_SRT',
    'ART_UNQ_SRT', 'ALB_UNQ_SRT', 'CMM_UNQ_SRT', 'MSK_UNQ_SRT', 'PTH_UNQ_SRT',
    'LBL_UNQ_SRT', 'FNM_UNQ_SRT', 'GNR_UNQ_USR_SRT',
]


class NativeExportError(ValueError):
    """The library cannot be written in the supported DENONDJ2 layout."""


@dataclass
class TrackPlan:
    row: dict
    src: Path
    conv: dict | None
    directory: str
    filename: str
    rel: str
    legacy_id: int = 0
    analysis: dict | None = None
    bpm: float | None = None
    bpm_bucket: int = 1
    duration: float | None = None
    dur_field: int = 0
    date_packed: int = 0
    label: str = ''
    pbc: int = 1
    ryr: int = 1
    track_field: int = 1
    btr: int = 1
    memo_group: int = 1
    memo_value: int = 1
    isfile_value: int = 1
    existing: bool = False
    source_legacy_id: int | None = None
    master_ids: dict[str, int] = field(default_factory=dict)
    hot_cues: dict[int, float] = field(default_factory=dict)   # slot 1-8 -> seconds
    cue: float | None = None                                   # main cue set by hand (None: automatic)


def _base_upper(value: str) -> str:
    """Case/accent folding used by the Engine Prime display collation (NFD)."""
    text = unicodedata.normalize('NFD', str(value))
    text = ''.join(ch for ch in text if not unicodedata.combining(ch))
    return text.upper()


def _display_key(value: str) -> str:
    """Sort key of the materialised ``*_SRT`` tables.

    Engine Prime ignores leading/trailing blanks and the leading English
    articles *A*, *An* and *The*.  The base collation is accent-folded and
    case-insensitive.  This reproduces the reference ordering for all SRT
    tables except comment/filename-specific edge cases handled below.
    """
    text = str(value).strip()
    text = re.sub(r'^(?:the|a|an)\s+', '', text, flags=re.IGNORECASE)
    return _base_upper(text)


def _display_group_key(value: str) -> str:
    """Grouping variant of the display collation.

    The reference ignores leading blanks/articles and case, but treats trailing
    blanks as significant (``Oasis`` and ``Oasis `` are two ART_SRT records).
    """
    text = str(value).lstrip()
    text = re.sub(r'^(?:the|a|an)\s+', '', text, flags=re.IGNORECASE)
    return _base_upper(text).casefold()


def _key_raw(value: str) -> str:
    return str(value)


def _key_cmm(value: str) -> str:
    # The reference sorts comments accent-folded and upper-cased, but unlike
    # titles it neither trims whitespace nor strips leading articles.
    return _base_upper(str(value))


def _sorted_keys(value: str, sort_kind: str) -> str:
    if sort_kind == 'display':
        return _display_key(value)
    if sort_kind == 'cmm':
        return _key_cmm(value)
    return _key_raw(value)


_ILLEGAL_COMPONENT = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _bucket(artist: str) -> str:
    text = unicodedata.normalize('NFC', str(artist or ''))
    if text and text[0].isalpha():
        return text[0].upper()
    return '#etc'


def _folder_component(value: str, fallback: str) -> str:
    text = unicodedata.normalize('NFC', str(value if value is not None else ''))
    if not text.strip():
        return fallback
    text = _ILLEGAL_COMPONENT.sub('_', text)
    text = text.replace('.', '_')
    # Windows/FAT cannot end a folder name in a blank.  Engine Prime writes
    # underscores there ("Bodyrockers " -> "Bodyrockers_").
    core = text.rstrip(' ')
    text = core + '_' * (len(text) - len(core))
    text = text[:100]
    return text if text.strip() else fallback


def _file_component(value: str) -> str:
    text = unicodedata.normalize('NFC', str(value or ''))
    text = _ILLEGAL_COMPONENT.sub('_', text)
    return text


def _fit_stem(stem: str, suffix: str, directory: str, max_path: int = 240) -> str:
    """Trim a file stem so the relative path stays in a safe FAT32 range."""
    stem = _file_component(stem)
    room = max_path - len(directory) - len(suffix)
    max_chars = min(180 - len(suffix), room)
    if max_chars < 1:
        raise NativeExportError('Der Zielpfad ist zu lang (über 240 Zeichen). Bitte Album/Künstler kürzen.')
    stem = stem[:max_chars].rstrip(' .')
    if not stem:
        stem = 'Track'
    return stem


def _plan_tracks(rows: list[dict], convert: bool, *, used_names: set[tuple[str, str]] | None = None,
                 used_stems: set[tuple[str, str]] | None = None) -> list[TrackPlan]:
    """Create the final DDJ_MUSIC paths and legacy IDs.

    Engine Prime assigns new legacy IDs in path order and copies source file
    names.  Collisions in a FAT/case-insensitive folder get a `` (n)`` suffix.
    """
    used_names: set[tuple[str, str]] = set(used_names or ())
    used_stems: set[tuple[str, str]] = set(used_stems or ())
    plans: list[TrackPlan] = []
    for row in sorted(rows, key=lambda r: int(r['id'])):
        src = Path(row['path'])
        if not src.is_file():
            raise NativeExportError(f'Datei fehlt: {src}')
        if row.get('mtime_ns') is not None and row.get('bytes') is not None:
            stat = src.stat()
            if stat.st_mtime_ns != row['mtime_ns'] or stat.st_size != row['bytes']:
                raise NativeExportError(f'Quelldatei wurde geändert: {src}')
        conv = c.conversion(row) if convert else None
        artist = row.get('artist') or ''
        album = row.get('album') or ''
        directory = (f'{DDJ_MUSIC}{_bucket(artist)}/{_folder_component(artist, "Unknown")}/'
                     f'{_folder_component(album, "Unknown Album")}/')
        source_name = src.name
        source_suffix = src.suffix
        if conv:
            base_stem, suffix = src.stem, conv['ext']
        else:
            base_stem, suffix = Path(source_name).stem, source_suffix
        suffix = _file_component(suffix)
        keydir = directory.casefold()
        counter = 0
        while True:
            tail = '' if counter == 0 else f' ({counter})'
            stem = _fit_stem(base_stem + tail, suffix, directory)
            filename = stem + suffix
            name_key = (keydir, filename.casefold())
            stem_key = (keydir, stem.casefold())
            if name_key not in used_names and stem_key not in used_stems:
                used_names.add(name_key)
                used_stems.add(stem_key)
                break
            counter += 1
            if counter > 9999:
                raise NativeExportError(f'Zu viele Namenskollisionen für {src.name}')
        plans.append(TrackPlan(row=row, src=src, conv=conv, directory=directory,
                               filename=filename, rel=directory + filename))
    plans.sort(key=lambda p: p.rel)
    for number, plan in enumerate(plans, 1):
        plan.legacy_id = number
    return plans


def _packed_date(iso: str | None) -> int:
    """SAPE import time (UTC ISO) as the DAD field: the local calendar date, month counted from 0."""
    try:
        moment = datetime.fromisoformat(str(iso))
        day = (moment.astimezone() if moment.tzinfo else moment).date()
    except (TypeError, ValueError):
        day = date.today()
    return mx.packed_date(day)


def _fresh_analysis(db, row: dict) -> dict | None:
    found = db.execute('SELECT * FROM analysis WHERE track_id=?', (row['id'],)).fetchone()
    if not found:
        return None
    if found['fingerprint'] != row.get('fingerprint') or (found['version'] or 0) < an.VERSION:
        return None
    return dict(found)


def _prepare_analysis(plans: list[TrackPlan], db) -> None:
    for plan in plans:
        row = plan.row
        analysis = _fresh_analysis(db, row)
        plan.analysis = analysis
        bpm = analysis.get('bpm') if analysis else None
        if not (isinstance(bpm, (int, float)) and 0 < bpm <= 400):
            bpm = row.get('bpm')
        if isinstance(bpm, (int, float)) and 0 < bpm <= 400:
            plan.bpm = float(bpm)
            plan.bpm_bucket = max(1, int(round(float(bpm))) + 1)
        else:
            plan.bpm = None
            plan.bpm_bucket = 1
        duration = row.get('duration')
        if duration is None and analysis:
            duration = analysis.get('duration')
        if isinstance(duration, (int, float)) and duration >= 0:
            plan.duration = float(duration)
            plan.dur_field = int(round(float(duration))) + 1
        else:
            plan.duration = None
            plan.dur_field = 0
        plan.date_packed = _packed_date(row.get('added'))
        plan.hot_cues = c.hot_cues(db, row['id'])
        plan.cue = row.get('cue')



def _safe_text(value) -> str:
    return str(value if value is not None else '').replace('\x00', '')


_PROPERTY_MASTERS = [
    ('GNR_MST', 'genre', 'genre'),
    ('ART_MST', 'artist', 'artist'),
    ('ALB_MST', 'album', 'album'),
    ('PTH_MST', 'path', 'path'),
    ('CMM_MST', 'comment', 'comment'),
    ('MSK_MST', 'key', 'key'),
    ('FNM_MST', 'filename', 'filename'),
    ('LBL_MST', 'label', 'label'),
]


def _assign_masters(plans: list[TrackPlan]) -> tuple[dict[str, dict[int, str]], dict[str, list[tuple[int, bytes]]]]:
    """Assign master IDs and build the twelve master-table payloads.

    IDs of normalized property tables are allocated in first-appearance order
    of the final legacy IDs, matching Engine Prime.  Title/memo/is-file masters
    are per-track and use the legacy ID directly.
    """
    values: dict[str, dict[int, str]] = {name: {} for name, _, _ in _PROPERTY_MASTERS}
    reverse: dict[str, dict[str, int]] = {name: {} for name, _, _ in _PROPERTY_MASTERS}
    next_id = {name: 1 for name, _, _ in _PROPERTY_MASTERS}

    for plan in plans:
        row = plan.row
        raw = {
            'genre': row.get('genre'),
            'artist': row.get('artist'),
            'album': row.get('album'),
            'path': plan.directory,
            'comment': row.get('notes'),
            'key': row.get('musical_key'),
            'filename': plan.filename,
            'label': plan.label or row.get('label') or '',
        }
        for table, field_name, field_key in _PROPERTY_MASTERS:
            text = _safe_text(raw[field_key])
            found = reverse[table].get(text)
            if found is None:
                found = next_id[table]
                next_id[table] += 1
                reverse[table][text] = found
                values[table][found] = text
            plan.master_ids[field_key] = found

    blobs: dict[str, list[tuple[int, bytes]]] = {name: [] for name in MASTER_ORDER}
    for plan in plans:
        row = plan.row
        ids = plan.master_ids
        legacy = plan.legacy_id
        title = _safe_text(row.get('title'))
        fields = (
            ids['genre'], ids['artist'], ids['album'], ids['path'], ids['comment'], ids['key'],
            plan.bpm_bucket, plan.pbc, plan.ryr, plan.date_packed, plan.dur_field,
            plan.track_field, plan.btr, ids['label'], legacy,
        )
        blobs['MSC_MST'].append((legacy, struct.pack('<15I', *fields)))
        blobs['MSC_TITLE'].append((legacy, title.encode('utf-16le')))
        blobs['MSC_MEMO'].append((legacy, struct.pack('<I', plan.memo_value)))
        blobs['MSC_ISFILE'].append((legacy, struct.pack('<I', plan.isfile_value)))
    for table, _, _ in _PROPERTY_MASTERS:
        blobs[table] = sorted(
            # The Engine Prime property master tables store two trailing NUL
            # wchar_t units after the UTF-16 text ("text" + 4 zero bytes).
            # MSC_TITLE is the exception and uses exactly the text bytes.
            ((master_id, text.encode('utf-16le') + b'\0\0\0\0') for master_id, text in values[table].items()),
            key=lambda item: item[0])
    return values, blobs


def _groups(values: dict[int, list[int]]) -> list[tuple[int, list[int]]]:
    return [(value, sorted(ids)) for value, ids in sorted(values.items())]


def _group_tables(plans: list[TrackPlan],
                  masters: dict[str, dict[int, str]]) -> dict[str, list[tuple[int, list[int]]]]:
    by: dict[str, dict[int, list[int]]] = {name: {} for name in GROUP_ORDER}

    def add(table: str, value: int, legacy: int) -> None:
        by[table].setdefault(int(value), []).append(int(legacy))

    for plan in plans:
        ids = plan.master_ids
        add('ART_TBL', ids['artist'], plan.legacy_id)
        add('ALB_TBL', ids['album'], plan.legacy_id)
        add('GNR_TBL', ids['genre'], plan.legacy_id)
        add('PTH_TBL', ids['path'], plan.legacy_id)
        add('CMM_TBL', ids['comment'], plan.legacy_id)
        add('MSK_TBL', ids['key'], plan.legacy_id)
        add('FNM_TBL', ids['filename'], plan.legacy_id)
        add('LBL_TBL', ids['label'], plan.legacy_id)
        add('BPM_TBL', plan.bpm_bucket, plan.legacy_id)
        add('PBC_TBL', plan.pbc, plan.legacy_id)
        add('RYR_TBL', plan.ryr, plan.legacy_id)
        add('DAD_TBL', plan.date_packed, plan.legacy_id)
        add('DRT_TBL', plan.dur_field, plan.legacy_id)
        add('TRN_TBL', plan.track_field, plan.legacy_id)
        add('MEM_TBL', plan.memo_group, plan.legacy_id)
        add('BTR_TBL', plan.btr, plan.legacy_id)
    return {name: _groups(by[name]) for name in GROUP_ORDER}


_SORT_PROPERTY = {
    'GNRSRT': ('GNR_MST', 'genre'),
    'ART_SRT': ('ART_MST', 'artist'),
    'ALB_SRT': ('ALB_MST', 'album'),
    'CMM_SRT': ('CMM_MST', 'comment'),
    'MSK_SRT': ('MSK_MST', 'key'),
    'PTH_SRT': ('PTH_MST', 'path'),
    'LBL_SRT': ('LBL_MST', 'label'),
    'FNM_SRT': ('FNM_MST', 'filename'),
    'GNR_UNQ_SRT': ('GNR_MST', 'genre'),
    'ART_UNQ_SRT': ('ART_MST', 'artist'),
    'ALB_UNQ_SRT': ('ALB_MST', 'album'),
    'CMM_UNQ_SRT': ('CMM_MST', 'comment'),
    'MSK_UNQ_SRT': ('MSK_MST', 'key'),
    'PTH_UNQ_SRT': ('PTH_MST', 'path'),
    'LBL_UNQ_SRT': ('LBL_MST', 'label'),
    'FNM_UNQ_SRT': ('FNM_MST', 'filename'),
}


def _sort_records(name: str, plans: list[TrackPlan], masters: dict[str, dict[int, str]]) -> list[dict]:
    """Build the logical records (key, IDs, match count) of one sorted table."""
    if name == 'TTL_SRT':
        entries = [(_safe_text(p.row.get('title')), p.legacy_id) for p in plans]
        return _group_entries(entries, True, 'display')
    if name == 'TTL_UNQ_SRT':
        entries = [(_safe_text(p.row.get('title')), p.legacy_id) for p in plans]
        return _group_entries(entries, False, 'raw')
    if name == 'TTB_SRT':
        entries = [(f'{p.bpm_bucket - 1:03d}', p.legacy_id) for p in plans]
        return _group_entries(entries, False, 'display')
    if name == 'FPT_SRT':
        entries = [(p.rel, p.legacy_id) for p in plans]
        return _group_entries(entries, False, 'raw')
    if name == 'GNR_UNQ_USR_SRT':
        return []
    if name in _SORT_PROPERTY:
        table, _ = _SORT_PROPERTY[name]
        entries = [(text, master_id) for master_id, text in masters[table].items()]
        case_insensitive = not name.endswith('_UNQ_SRT')
        return _group_entries(entries, case_insensitive, 'cmm' if name == 'CMM_SRT' else
                              ('raw' if name.endswith('_UNQ_SRT') else 'display'))
    raise NativeExportError(f'Unbekannte Sortiertabelle: {name}')


def _group_entries(entries: list[tuple[str, int]], case_insensitive: bool,
                   sort_kind: str) -> list[dict]:
    grouped: dict[str, list[tuple[str, int]]] = {}
    for value, ident in entries:
        if case_insensitive:
            # The catalogued *_SRT tables group on the same display key that
            # orders them: case-insensitive and ignoring leading articles.
            # CMM_SRT deliberately keeps its whitespace/article handling.
            if sort_kind == 'display':
                key = _display_group_key(value)
            elif sort_kind == 'cmm':
                key = _key_cmm(value).casefold()
            else:
                key = value.casefold()
        else:
            key = value
        grouped.setdefault(key, []).append((value, ident))
    records = []
    for items in grouped.values():
        items.sort(key=lambda item: item[1])
        key = items[0][0]
        ids = sorted(item[1] for item in items)
        records.append({'key': key, 'ids': ids, 'matches': len(ids)})
    records.sort(key=lambda r: (_sorted_keys(r['key'], sort_kind), r['key'], r['ids'][0]))
    return records


class _PageAllocator:
    def __init__(self, start: int = BASE_PAGES):
        self.next = start

    def allocate(self) -> int:
        value = self.next
        self.next += 1
        return value


class _Overflow:
    """Slot allocator for the overflow lists of one 2.egi table block.

    A block has one fixed leaf page.  When its 126 slots are used up, Engine Prime
    1.6.1 appends further leaf pages behind the fixed blocks, each pointing back to
    the previous one (1415-track reference, ART_TBL: pages 15 and 233).
    """

    def __init__(self, leaf_index: int, allocator: _PageAllocator):
        self.allocator = allocator
        self.pages = [leaf_index]
        self.used = [0]
        self.lists: list[list[tuple[int, list[int]]]] = [[]]

    def add(self, ids: list[int]) -> tuple[int, int]:
        """Store one list; returns (page index, slot | capacity << 16) for the record."""
        if not ids:
            return 0, 0
        needed = math.ceil((1 + 4 * len(ids)) / SLOT_SIZE)
        capacity = 1
        while capacity < needed:
            capacity *= 3
        if capacity > SLOTS_PER_PAGE:
            raise NativeExportError(
                f'{len(ids) + 2} Tracks mit demselben Wert passen nicht auf eine 2.egi-Seite. '
                'Bitte weniger Tracks exportieren.')
        for at, used in enumerate(self.used):
            if used + capacity <= SLOTS_PER_PAGE:
                break
        else:
            at = len(self.pages)
            self.pages.append(self.allocator.allocate())
            self.used.append(0)
            self.lists.append([])
        start = self.used[at] + 1
        self.lists[at].append((start, list(ids)))
        self.used[at] += capacity
        return self.pages[at], start | (capacity << 16)

    def write(self, system_index: int, out: dict[int, bytes]) -> None:
        """Write the system page and all leaf pages into ``out``.

        The system page lists the free slot ranges by size: range lengths 1, 2, 3-4,
        5-8, 9-16 ... 65-128 have one list head each from 0x18 on.  Further ranges of the
        same size class are chained through the free range itself, behind its 0x66 marker.
        """
        leaves = []
        for i, lists in enumerate(self.lists):
            page = bytearray(PAGE_SIZE)
            struct.pack_into('<II', page, 0, 0x00754321, self.pages[i - 1] if i else 0)
            for start, ids in lists:
                offset = 8 + SLOT_SIZE * (start - 1)
                page[offset] = 0x75
                struct.pack_into(f'<{len(ids)}I', page, offset + 1, *ids)
            leaves.append(page)
        system = bytearray(PAGE_SIZE)
        struct.pack_into('<IIII', system, 0, 0x00812222, 0x0007007E, self.pages[-1], len(self.pages))
        for index, page, used in zip(self.pages, leaves, self.used):
            free = SLOTS_PER_PAGE - used
            if not free:
                continue
            head = 0x18 + 8 * (free - 1).bit_length()
            offset = 8 + SLOT_SIZE * used
            page[offset] = 0x66
            page[offset + 1:offset + 9] = system[head:head + 8]
            struct.pack_into('<IHH', system, head, index, used + 1, free)
        out[system_index] = bytes(system)
        out.update((index, bytes(page)) for index, page in zip(self.pages, leaves))


def _group_pages(records: list[tuple[int, list[int]]], fixed_index: int, pages: dict[int, bytes],
                 allocator: _PageAllocator, overflow: _Overflow) -> None:
    """Write one ``*_TBL``: a single page of up to 682 records, else a root page with leaves.

    Root entries are ``(leaf page index, last value)`` for every leaf but the last, which is
    the tail in the header.  Engine Prime splits a full page after 545 records (80 %).
    """
    built = []
    for value, ids in records:
        overflow_ref, meta = overflow.add(ids[2:])
        first = ids[0] if ids else 0
        second = ids[1] if len(ids) > 1 else 0
        built.append(struct.pack('<6I', len(ids), overflow_ref, meta, first, second, value))

    def page(rows: list[bytes], *header: int) -> bytes:
        data = struct.pack('<4I', *header, len(rows)) + b''.join(rows)
        return data + b'\0' * (PAGE_SIZE - len(data))

    if len(built) <= GROUP_RECORDS_PER_PAGE:
        pages[fixed_index] = page(built, 0, 0, 0)
        return
    bounds = [0]
    while len(built) - bounds[-1] > GROUP_RECORDS_PER_PAGE:
        bounds.append(bounds[-1] + GROUP_RECORDS_SPLIT)
    indices = [allocator.allocate() for _ in bounds]
    ends = bounds[1:] + [len(built)]
    for i, (index, start, end) in enumerate(zip(indices, bounds, ends)):
        prev = indices[i - 1] if i else 0
        nxt = indices[i + 1] if i + 1 < len(indices) else 0
        pages[index] = page(built[start:end], prev, nxt, 0)
    root = [struct.pack('<2I', index, records[end - 1][0]) for index, end in zip(indices[:-1], ends)]
    pages[fixed_index] = page(root, 0, 0, indices[-1])


def _sort_record_bytes(key: str, ids: list[int], overflow_ref: int, meta: int) -> bytes:
    matches = len(ids)
    first = ids[0] if matches >= 1 else 0
    second = ids[1] if matches >= 2 else 0
    text = _safe_text(key).encode('utf-16le') + b'\0\0'
    size = 22 + len(text)
    if size > 0xFFFF:
        raise NativeExportError('Ein Sortierschlüssel ist länger als 65 KB.')
    return struct.pack('<H5I', size, matches, overflow_ref, meta, first, second) + text


def _sort_pages(records: list[dict], fixed_index: int, pages: dict[int, bytes],
                allocator: _PageAllocator, overflow: _Overflow) -> None:
    built: list[tuple[str, bytes]] = []
    for record in records:
        ids = record['ids']
        overflow_ref, meta = overflow.add(ids[2:])
        built.append((record['key'], _sort_record_bytes(record['key'], ids, overflow_ref, meta)))
    total = 16 + sum(len(data) for _, data in built)
    if total <= PAGE_SIZE:
        page = bytearray(PAGE_SIZE)
        struct.pack_into('<I', page, 12, len(built))
        offset = 16
        for _, data in built:
            page[offset:offset + len(data)] = data
            offset += len(data)
        pages[fixed_index] = bytes(page)
        return

    leaves: list[list[tuple[str, bytes]]] = []
    current: list[tuple[str, bytes]] = []
    used = 16
    for key, data in built:
        if len(data) + 16 > PAGE_SIZE:
            raise NativeExportError('Ein Sortierrecord passt nicht auf eine Seite.')
        if current and used + len(data) > PAGE_SIZE:
            leaves.append(current)
            current = []
            used = 16
        current.append((key, data))
        used += len(data)
    if current:
        leaves.append(current)
    if len(leaves) < 2:
        raise NativeExportError('Sortiertabelle konnte nicht in Seiten aufgeteilt werden.')

    indices = [allocator.allocate() for _ in leaves]
    for i, leaf in enumerate(leaves):
        prev = indices[i - 1] if i else 0
        nxt = indices[i + 1] if i + 1 < len(indices) else 0
        page = bytearray(PAGE_SIZE)
        struct.pack_into('<2I', page, 0, prev, nxt)
        struct.pack_into('<I', page, 12, len(leaf))
        offset = 16
        for _, data in leaf:
            page[offset:offset + len(data)] = data
            offset += len(data)
        pages[indices[i]] = bytes(page)

    root = bytearray(PAGE_SIZE)
    tail = indices[-1]
    struct.pack_into('<3I', root, 0, 0, 0, tail)
    entries = [(leaves[i][-1][0], indices[i]) for i in range(len(leaves) - 1)]
    struct.pack_into('<I', root, 12, len(entries))
    offset = 16
    for key, child in entries:
        text = _safe_text(key).encode('utf-16le') + b'\0\0'
        size = 6 + len(text)
        if offset + size > PAGE_SIZE:
            raise NativeExportError('Die Wurzelseite der Sortiertabelle ist zu voll.')
        struct.pack_into('<HI', root, offset, size, child)
        root[offset + 6:offset + size] = text
        offset += size
    pages[fixed_index] = bytes(root)


class _Pool:
    """One 3.egi blob chain."""

    def __init__(self, first_page: int, blobs: list[tuple[int, bytes]]):
        self.first_page = first_page
        self.blobs = blobs
        self.logical: dict[int, int] = {}
        stream = bytearray()
        for ident, payload in blobs:
            if len(payload) > 0xFFFF:
                raise NativeExportError('Ein EGI-String ist länger als 65 KB.')
            self.logical[int(ident)] = len(stream)
            record = bytes((0x74,)) + struct.pack('<H', len(payload)) + payload
            record += b'\0' * ((-len(record)) % 8)
            stream += record
        self.stream = bytes(stream)
        self.chunks = [self.stream[i:i + POOL_CAPACITY]
                       for i in range(0, len(self.stream), POOL_CAPACITY)] or [b'']
        self.chain: list[int] = []

    def bind_chain(self, extras: list[int]) -> None:
        self.chain = [self.first_page] + list(extras)

    @property
    def page_count(self) -> int:
        return len(self.chunks)

    @property
    def last_page(self) -> int:
        return self.chain[-1]

    @property
    def last_used(self) -> int:
        return 8 + len(self.chunks[-1])

    def pointer(self, ident: int) -> int:
        logical = self.logical[int(ident)]
        chunk_index, within = divmod(logical, POOL_CAPACITY)
        page_index = self.chain[chunk_index]
        absolute = page_index * PAGE_SIZE + 8 + within
        if absolute % 8:
            raise NativeExportError('EGI-Blob ist nicht 8-Byte-ausgerichtet.')
        return absolute // 8

    def pages(self) -> dict[int, bytes]:
        out: dict[int, bytes] = {}
        for i, (page_index, chunk) in enumerate(zip(self.chain, self.chunks)):
            prev = self.chain[i - 1] if i else 0
            nxt = self.chain[i + 1] if i + 1 < len(self.chain) else 0
            data = bytearray(PAGE_SIZE)
            struct.pack_into('<2I', data, 0, prev, nxt)
            data[8:8 + len(chunk)] = chunk
            out[page_index] = bytes(data)
        return out
def _pointer_page(rows: list[tuple[int, int]]) -> bytes:
    """Pointer table used by master tables and the INFORMATION playlist table."""
    page = bytearray(PAGE_SIZE)
    if 16 + 8 * len(rows) > PAGE_SIZE:
        raise NativeExportError(f'Pointertabelle hat {len(rows)} Einträge (Maximum 2046).')
    struct.pack_into('<I', page, 12, len(rows))
    for i, (pointer, ident) in enumerate(rows):
        struct.pack_into('<II', page, 16 + 8 * i, pointer, ident)
    return bytes(page)


def _metadata_page(template: bytes, pool: _Pool) -> bytes:
    page = bytearray(template)
    struct.pack_into('<I', page, 0x70, pool.last_page)
    struct.pack_into('<I', page, 0x74, pool.page_count)
    struct.pack_into('<I', page, 0x78, pool.last_used)
    struct.pack_into('<I', page, 0x7C, len(pool.blobs))
    return bytes(page)


def _empty_text_leaf(prev: int, nxt: int) -> bytes:
    page = bytearray(PAGE_SIZE)
    struct.pack_into('<3I', page, 0, prev, nxt, 0)
    struct.pack_into('<I', page, 12, 0)
    return bytes(page)


def build_egi_files(plans: list[TrackPlan],
                    master_blobs: dict[str, list[tuple[int, bytes]]],
                    group_tables: dict[str, list[tuple[int, list[int]]]],
                    sort_records: dict[str, list[dict]],
                    playlist_count: int) -> dict[str, bytes]:
    """Build 0.egi..3.egi from the normalized export data."""
    if not plans:
        raise NativeExportError('Keine Tracks für den Export.')
    if len(plans) > MAX_TRACKS:
        raise NativeExportError(
            f'{len(plans)} Tracks sind zu viel für eine MCX8000-Bibliothek: Pro Stick gehen höchstens '
            f'{MAX_TRACKS}, bereits vorhandene mitgezählt. Bitte auf mehrere Sticks verteilen.')
    if playlist_count < 0:
        raise NativeExportError('Ungültige Playlistanzahl.')
    if playlist_count > 2046:
        raise NativeExportError('Mehr als 2046 Playlists werden von 1.egi nicht unterstützt.')

    # ---- 3.egi: string/blob pools -------------------------------------
    pools: dict[str, _Pool] = {}
    for i, name in enumerate(MASTER_ORDER):
        pools[name] = _Pool(1 + i, sorted(master_blobs[name], key=lambda item: item[0]))
    admin_payload = bytes.fromhex('010000000000000001000000')
    admin = _Pool(13, [(i, admin_payload) for i in range(1, playlist_count + 1)])
    pools['__ADMIN__'] = admin
    next_extra = 14
    for name in list(MASTER_ORDER) + ['__ADMIN__']:
        pool = pools[name]
        count = pool.page_count - 1
        extras = list(range(next_extra, next_extra + count))
        next_extra += count
        pool.bind_chain(extras)
    three_pages: dict[int, bytes] = {0: TEMPLATES['3.egi'][0]}
    for pool in pools.values():
        three_pages.update(pool.pages())
    three_count = next_extra

    # ---- 2.egi: descriptor/system/leaf blocks + table pages -----------
    two_pages: dict[int, bytes] = {0: TEMPLATES['2.egi'][0]}
    for overall in range(37):
        descriptor = 1 + 3 * overall
        two_pages[descriptor] = TEMPLATES['2.egi'][descriptor]
    two_pages[112] = TEMPLATES['2.egi'][112]
    two_pages[113] = TEMPLATES['2.egi'][113]
    two_pages[114] = TEMPLATES['2.egi'][114]

    pages1: dict[int, bytes] = {0: TEMPLATES['1.egi'][0]}
    next_page = _PageAllocator()
    next_leaf = _PageAllocator(115)     # 2.egi: behind the 37 table blocks and the info block

    for pos, name in enumerate(GROUP_ORDER):
        overflow = _Overflow(3 + 3 * pos, next_leaf)
        _group_pages(group_tables[name], 25 + pos, pages1, next_page, overflow)
        overflow.write(2 + 3 * pos, two_pages)

    for pos, name in enumerate(SORT_ORDER):
        overflow = _Overflow(51 + 3 * pos, next_leaf)
        if name == 'GNR_UNQ_USR_SRT':
            # This table is the fixed standard genre tree in 1.egi pages 61..63.
            overflow.write(50 + 3 * pos, two_pages)
            pages1[61] = TEMPLATES['1.egi'][61]
            pages1[62] = TEMPLATES['1.egi'][62]
            pages1[63] = TEMPLATES['1.egi'][63]
            continue
        _sort_pages(sort_records[name], 41 + pos, pages1, next_page, overflow)
        overflow.write(50 + 3 * pos, two_pages)

    # Standard Ngram tree: empty root plus two empty leaves.  The search index
    # itself is not generated; the page numbers match the Engine layout.
    ngram_root = bytearray(PAGE_SIZE)
    struct.pack_into('<3I', ngram_root, 0, 0, 0, 69)
    struct.pack_into('<I', ngram_root, 12, 0)
    pages1[64] = bytes(ngram_root)
    pages1[68] = _empty_text_leaf(0, 69)
    pages1[69] = _empty_text_leaf(68, 0)

    pages1[65] = TEMPLATES['1.egi'][65]
    info_rows = [(admin.pointer(i), i) for i in range(1, playlist_count + 1)]
    pages1[66] = _pointer_page(info_rows)
    pages1[67] = _metadata_page(TEMPLATES['1.egi'][67], admin)

    # ---- 1.egi: master pointer tables and metadata pages ---------------
    for i, name in enumerate(MASTER_ORDER):
        pool = pools[name]
        rows = [(pool.pointer(ident), ident) for ident, _ in pool.blobs]
        pages1[1 + 2 * i] = _pointer_page(rows)
        pages1[2 + 2 * i] = _metadata_page(TEMPLATES['1.egi'][2 + 2 * i], pool)

    # ---- 0.egi: catalog header with the three page counters ------------
    zero_pages = {index: bytearray(data) for index, data in TEMPLATES['0.egi'].items()}
    header = zero_pages[0]
    struct.pack_into('<I', header, 0x4C, 4)               # number of .egi files
    struct.pack_into('<I', header, 0x58, 0)               # no 4.egi
    struct.pack_into('<I', header, 0x94, 0)
    struct.pack_into('<I', header, 0x7C, max(pages1) )
    struct.pack_into('<I', header, 0x88, max(two_pages))
    struct.pack_into('<I', header, 0xAC, three_count - 1)

    def _contiguous(pages: dict[int, bytes], label: str) -> bytes:
        if not pages:
            raise NativeExportError(f'{label} hat keine Seiten.')
        highest = max(pages)
        missing = [i for i in range(highest + 1) if i not in pages]
        if missing:
            raise NativeExportError(f'{label}: Seiten fehlen ({missing[:8]}).')
        return b''.join(bytes(pages[i]) for i in range(highest + 1))

    return {
        '0.egi': _contiguous(zero_pages, '0.egi'),
        '1.egi': _contiguous(pages1, '1.egi'),
        '2.egi': _contiguous(two_pages, '2.egi'),
        '3.egi': _contiguous(three_pages, '3.egi'),
    }


def _waveform_bytes(overview: bytes | None) -> tuple[bytes, bytes]:
    """Return (WAVE, WVCL) from SAPE's 1024x3 interleaved overview waveform."""
    if not overview or len(overview) < 3072:
        return b'\0' * 1024, b'\0' * 3072
    overview = bytes(overview[:3072])
    wvcl = overview[0::3] + overview[1::3] + overview[2::3]
    wave = bytes((overview[i] + overview[i + 1] + overview[i + 2]) // 3
                 for i in range(0, 3072, 3))
    return wave, wvcl


def grid_layout(bpm: float, downbeat: float, duration: float) -> tuple[list[int], int, int]:
    """Beat ticks (900 Hz), BGPF origin in ms and BGPF beat count, laid out like Engine Prime:
    the ticks start at the first beat at or after 0 s, the origin lies one bar before the first
    downbeat at or after 0 s, and the count includes the beats between origin and first tick.
    The grid is only extended, never moved: a downbeat before 0 s keeps its phase."""
    period = 60.0 / bpm
    bar = 4.0 * period
    first_downbeat = downbeat + math.ceil(-downbeat / bar - 1e-9) * bar
    first_beat = first_downbeat - math.floor(first_downbeat / period + 1e-9) * period
    origin = first_downbeat - bar
    lead = int(round((first_beat - origin) / period))
    ticks: list[int] = []
    index = 0
    while True:
        at = first_beat + index * period
        if at > duration + 1e-6:
            break
        ticks.append(max(0, int(round(at * 900))))
        index += 1
        if index > 2_000_000:
            raise NativeExportError('Beatgrid ist unplausibel lang.')
    return ticks, int(round(origin * 1000)), len(ticks) + lead


def build_performance(plan: TrackPlan) -> bytes | None:
    """Translate a SAPE analysis row into one legacy MEMO file (``.mmp``/``.mwv``)."""
    if plan.bpm is None:
        return None
    bpm = float(plan.bpm)
    downbeat = 0.0
    cue_seconds = 0.0
    overview = b''
    if plan.analysis:
        if plan.analysis.get('grid_start') is not None:
            downbeat = float(plan.analysis['grid_start'])
        if plan.analysis.get('cue') is not None:
            cue_seconds = max(0.0, float(plan.analysis['cue']))
        overview = plan.analysis.get('overview') or b''
    if plan.cue is not None:
        cue_seconds = max(0.0, float(plan.cue))
    duration = float(plan.duration or 0.0)
    ticks, origin_ms, beat_count = grid_layout(bpm, downbeat, duration)
    duration_ms = max(0, int(round(duration * 1000)))
    bpm_x10 = int(round(bpm * 10))
    wave, wvcl = _waveform_bytes(overview)
    # Engine Prime: legacy_tick = floor(frame_position * 900 / sample_rate), see analytic.md
    hot = tuple(int(math.floor(plan.hot_cues[slot] * 900 + 1e-9)) if slot in plan.hot_cues else -1
                for slot in range(1, 9))
    return mx.build_mmp(
        cue=max(0, int(round(cue_seconds * 900))),
        hot_cues=hot,
        cueb=bpm_x10,
        bpm=bpm,
        beat_ticks=ticks,
        bpm_x10=bpm_x10,
        bgpf=(2, origin_ms, beat_count, duration_ms, 0),
        wave=wave,
        wvcl=wvcl,
    )


def _playlist_entries(playlists: list[dict]) -> list[dict]:
    """Name .dpl files, resolve collisions and return the admin order."""
    used: set[str] = set()
    entries = []
    for playlist in playlists:
        base = c.clean(playlist['name'], 95)
        candidate = base
        number = 2
        while (candidate + '.dpl').casefold() in used:
            candidate = c.clean(f'{base[:86]} ({number})', 100)
            number += 1
        used.add((candidate + '.dpl').casefold())
        entries.append({'stem': candidate, 'name': playlist['name'],
                        'id': playlist['id'], 'tracks': playlist['tracks']})
    entries.sort(key=lambda entry: entry['stem'].casefold())
    return entries


def _check_stop(stop) -> None:
    if stop is not None and stop.is_set():
        raise NativeExportError('Export abgebrochen.')


def _inside_denondj2(rel: str) -> Path:
    if not rel.startswith('DENONDJ2/'):
        raise NativeExportError(f'Ungültiger DENONDJ2-Pfad: {rel}')
    return Path(rel[len('DENONDJ2/'):])


def _mount_point(path: Path) -> Path:
    current = path.resolve()
    while current != current.parent and not os.path.ismount(current):
        current = current.parent
    return current


def _move_old_library_to_trash(backup: Path, target: Path) -> Path | None:
    """Move an old DENONDJ2 tree into the same volume's trash.

    Recursively deleting hundreds of audio files from a USB stick can take
    minutes.  Moving the already-renamed tree into the volume trash is a
    same-filesystem rename, so replacing a library stays fast and the old
    library remains recoverable.  Returns the new path, or None if the volume
    has no usable trash (the hidden backup then stays where it is).
    """
    override = os.environ.get('SAPE_TRASH_DIR')
    if override:
        trash = Path(override).expanduser()
        try:
            trash.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
    elif sys.platform == 'darwin':
        mount = _mount_point(target)
        trash = Path.home() / '.Trash' if mount == Path('/') else mount / '.Trashes' / str(os.getuid())
        try:
            trash.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
    else:
        return None
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    base = f'SAPE-alte-Bibliothek-{stamp}'
    for number in range(1000):
        destination = trash / (base if number == 0 else f'{base}-{number}')
        if destination.exists():
            continue
        try:
            backup.rename(destination)
            return destination
        except OSError:
            return None
    return None


def _existing_track_plan(track: dict) -> TrackPlan:
    """Convert a reader track into a plan that keeps its original file/data."""
    fields = track.get('fields') or ()

    def number(index, default=0):
        return int(fields[index]) if index < len(fields) else default

    full_path = track.get('full_path')
    row = {
        'id': -int(track.get('legacy_id') or 0),
        'title': track.get('title') or '',
        'artist': track.get('artist') or '',
        'album': track.get('album') or '',
        'genre': track.get('genre') or '',
        'notes': track.get('comment') or '',
        'musical_key': track.get('key') or '',
        'label': track.get('label') or '',
        'path': str(full_path or ''),
        'duration': track.get('duration'),
    }
    memo_value = track.get('memo_value')
    isfile_value = track.get('isfile')
    return TrackPlan(
        row=row, src=Path(full_path) if full_path else Path(), conv=None,
        directory=track.get('directory') or '', filename=track.get('filename') or '',
        rel=track.get('path') or '', bpm_bucket=number(6, 1), duration=track.get('duration'),
        dur_field=number(10), date_packed=number(9), label=track.get('label') or '',
        pbc=number(7, 1), ryr=number(8, 1), track_field=number(11, 1), btr=number(12, 1),
        memo_group=int(track.get('memo_id') or 1),
        memo_value=int(memo_value if memo_value is not None else 1),
        isfile_value=int(isfile_value if isfile_value is not None else 1),
        existing=True, source_legacy_id=int(track.get('legacy_id') or 0),
    )


def _identity_text(value) -> str:
    return unicodedata.normalize('NFC', _safe_text(value)).strip().casefold()


def _track_identity(title, artist, album, duration, filename=''):
    duration = None if duration is None else int(round(float(duration)))
    title = _identity_text(title)
    if title:
        return ('meta', title, _identity_text(artist), _identity_text(album), duration)
    return ('file', _identity_text(filename), duration)


def _plan_identity(plan: TrackPlan):
    return _track_identity(plan.row.get('title'), plan.row.get('artist'), plan.row.get('album'),
                           plan.duration, plan.filename)


def _used_name_sets(active_library: Path, existing_plans: list[TrackPlan]) -> tuple[set, set]:
    """Collect every name/stem already present in an active DENONDJ2 tree."""
    names: set[tuple[str, str]] = set()
    stems: set[tuple[str, str]] = set()
    for plan in existing_plans:
        if not plan.filename:
            continue
        directory = (plan.directory or '').casefold()
        names.add((directory, plan.filename.casefold()))
        stems.add((directory, Path(plan.filename).stem.casefold()))
    music = active_library / 'DDJ_MUSIC'
    if music.is_dir():
        for dirpath, _dirnames, filenames in os.walk(music):
            parent = Path(dirpath).relative_to(active_library).as_posix().rstrip('/')
            directory = f'DENONDJ2/{parent}/'.casefold()
            for name in filenames:
                if name == '.DS_Store' or name.startswith('._'):
                    continue
                names.add((directory, name.casefold()))
                stems.add((directory, Path(name).stem.casefold()))
    return names, stems


def _merge_playlist_entries(existing_playlists: list[dict], playlist_rows: list[dict],
                            old_to_plan: dict[int, TrackPlan], row_to_plan: dict[int, TrackPlan]) -> list[dict]:
    """Keep existing playlists and add the selected SAPE playlists to them."""
    entries: list[dict] = []
    used_stems: set[str] = set()
    by_name: dict[str, dict] = {}
    for old in existing_playlists:
        path = old.get('path')
        stem = Path(path).stem if path else c.clean(old.get('name') or 'Playlist', 95)
        used_stems.add(stem.casefold())
        ids = [old_to_plan[int(track_id)].legacy_id for track_id in old.get('track_ids', [])
               if int(track_id) in old_to_plan]
        entry = {'stem': stem, 'name': old.get('name') or stem, 'track_ids': ids}
        entries.append(entry)
        by_name.setdefault(entry['name'].casefold(), entry)

    for playlist in playlist_rows:
        name = playlist['name']
        ids = [int(row_to_plan[int(track['id'])].legacy_id) for track in playlist['tracks']
               if int(track['id']) in row_to_plan]
        entry = by_name.get(name.casefold())
        if entry is not None:
            if playlist.get('sorted'):
                # sorted in SAPE: the playlist on the stick takes that order; tracks only the
                # stick knows stay, at the end
                own = list(dict.fromkeys(ids))
                mine = set(own)
                entry['track_ids'] = own + [x for x in entry['track_ids'] if x not in mine]
                continue
            known = set(entry['track_ids'])
            for legacy_id in ids:
                if legacy_id not in known:
                    entry['track_ids'].append(legacy_id)
                    known.add(legacy_id)
            continue
        base = c.clean(name, 95)
        stem = base
        number = 2
        while stem.casefold() in used_stems:
            stem = c.clean(f'{base[:86]} ({number})', 100)
            number += 1
        used_stems.add(stem.casefold())
        entry = {'stem': stem, 'name': name, 'track_ids': ids}
        entries.append(entry)
        by_name[name.casefold()] = entry
    entries.sort(key=lambda item: item['stem'].casefold())
    return entries


def export_native(db, target, playlist_ids, *, convert: bool = True, replace: bool = False,
                  merge: bool = False, progress=None, stop=None, sort=None) -> dict:
    """Export selected playlists as a native MCX8000 ``DENONDJ2`` library.

    With ``merge=True`` an existing library is kept and the selected tracks and
    playlists are added.  With ``replace=True`` the complete existing library is
    replaced (the old tree goes to the volume trash).  A target with an existing
    library requires one of the two modes.

    ``sort``: order of the tracks in each playlist; None = as set for the playlist in SAPE
    (``sape_core.effective_sort``), 0 = playlist order, else a sort logic id for all.
    """
    target = Path(target).expanduser()
    if not target.is_dir():
        raise NativeExportError('Zielordner existiert nicht.')
    if target.is_symlink():
        raise NativeExportError('Zielordner ist ein Symlink.')
    playlist_ids = list(dict.fromkeys(int(pid) for pid in playlist_ids))
    if not playlist_ids:
        raise NativeExportError('Mindestens eine Playlist wählen.')
    if merge and replace:
        raise NativeExportError('„Ergänzen“ und „Ersetzen“ schließen sich gegenseitig aus.')

    old_library = target / DENONDJ2
    had_old_library = old_library.exists()
    if old_library.exists() or old_library.is_symlink():
        if old_library.is_symlink() or not old_library.is_dir():
            raise NativeExportError('Am Ziel liegt DENONDJ2, aber es ist kein Verzeichnis.')
        if not (replace or merge):
            raise NativeExportError(
                'Am Ziel existiert bereits DENONDJ2. Bitte „zur Bibliothek hinzufügen“ '
                'oder „ersetzen“ wählen.')
    merge_existing = bool(merge and had_old_library)
    existing_library = None
    if merge_existing:
        try:
            existing_library = mx.read_legacy_library(old_library)
        except Exception as exc:
            raise NativeExportError(
                f'Die vorhandene DENONDJ2-Bibliothek konnte nicht gelesen werden: {exc}') from exc

    playlist_rows: list[dict] = []
    all_tracks: dict[int, dict] = {}
    for pid in playlist_ids:
        playlist = db.execute('SELECT * FROM playlists WHERE id=?', (pid,)).fetchone()
        if not playlist:
            raise NativeExportError(f'Playlist {pid} existiert nicht.')
        tracks = c.ordered_tracks(db, pid, sort)
        sorted_ = bool((c.effective_sort(db, pid) if sort is None else c._logic(db, sort))['keys'])
        # The MCX8000 knows flat playlists only: a sub-playlist is named by its path, "Techno - Raw".
        playlist_rows.append({'id': pid, 'name': ' - '.join(c.playlist_path(db, pid)), 'tracks': tracks,
                              'sorted': sorted_})
        for track in tracks:
            all_tracks.setdefault(int(track['id']), track)
    if not all_tracks:
        raise NativeExportError('Die gewählten Playlists enthalten keine Tracks.')

    # Analyses from SAPE <= 0.6.5 need a new beat phase check and cue; do that now instead of exporting without analysis.
    an.upgrade_analyses(db, list(all_tracks), stop=stop)
    _check_stop(stop)
    preliminary = _plan_tracks(list(all_tracks.values()), convert)
    _prepare_analysis(preliminary, db)
    existing_plans: list[TrackPlan] = []
    final_new: list[TrackPlan] = []
    duplicate_by_row: dict[int, TrackPlan] = {}
    if merge_existing:
        existing_plans = [_existing_track_plan(track) for track in existing_library['tracks']]
        old_to_plan = {plan.source_legacy_id: plan for plan in existing_plans
                       if plan.source_legacy_id is not None}
        identity_index = {}
        for plan in existing_plans:
            if plan.src.is_file():
                identity_index.setdefault(_plan_identity(plan), plan)
        for plan in preliminary:
            match = identity_index.get(_plan_identity(plan))
            if match is not None:
                duplicate_by_row[int(plan.row['id'])] = match
        keep_rows = [row for row in all_tracks.values() if int(row['id']) not in duplicate_by_row]
        used_names, used_stems = _used_name_sets(old_library, existing_plans)
        final_new = _plan_tracks(keep_rows, convert, used_names=used_names, used_stems=used_stems)
        _prepare_analysis(final_new, db)
        row_to_plan = {int(plan.row['id']): plan for plan in final_new}
        row_to_plan.update(duplicate_by_row)
        plans = existing_plans + final_new
        plans.sort(key=lambda plan: (
            plan.rel, 0 if plan.existing else 1,
            plan.source_legacy_id if plan.existing else int(plan.row.get('id') or 0)))
        for number, plan in enumerate(plans, 1):
            plan.legacy_id = number
        entries = _merge_playlist_entries(existing_library['playlists'], playlist_rows, old_to_plan, row_to_plan)
        for entry in entries:
            entry['legacy_ids'] = list(entry['track_ids'])
        existing_count = len(existing_plans)
        added_count = len(final_new)
        already_present = len(duplicate_by_row)
        to_copy = list(final_new)
    else:
        plans = preliminary
        entries = _playlist_entries(playlist_rows)
        legacy_by_track = {int(plan.row['id']): plan.legacy_id for plan in plans}
        for entry in entries:
            entry['legacy_ids'] = [legacy_by_track[int(track['id'])] for track in entry['tracks']]
        existing_count = 0
        added_count = len(plans)
        already_present = 0
        to_copy = list(plans)

    masters, master_blobs = _assign_masters(plans)
    groups = _group_tables(plans, masters)
    sorts = {name: _sort_records(name, plans, masters) for name in SORT_ORDER}
    egi = build_egi_files(plans, master_blobs, groups, sorts, len(entries))

    if any(plan.conv for plan in to_copy) and not shutil.which('ffmpeg'):
        raise NativeExportError('FFmpeg fehlt für die Konvertierung nicht kompatibler Tracks.')
    if any(plan.conv and plan.conv['kind'] == 'mp3' for plan in to_copy) and not c.mp3_encoder():
        raise NativeExportError(c.MP3_MISSING)

    needed = sum(c.estimated_bytes({'duration': plan.duration}, plan.conv)
                 if plan.conv else plan.src.stat().st_size for plan in to_copy)
    needed += sum(8192 for plan in to_copy if plan.bpm is not None)
    needed += sum(len(data) for data in egi.values())
    needed += 32 * 1024 * 1024
    free = shutil.disk_usage(target).free
    if free < needed:
        raise NativeExportError(
            f'Nicht genügend freier Speicher am Ziel: benötigt etwa {needed / 1e9:.1f} GB, '
            f'frei {free / 1e9:.1f} GB.')
    for plan in to_copy:
        if not plan.conv and plan.src.stat().st_size >= 2 ** 32:
            raise NativeExportError(f'Datei überschreitet das FAT32-Limit: {plan.src.name}')
        if plan.conv and c.estimated_bytes({'duration': plan.duration}, plan.conv) >= 2 ** 32:
            raise NativeExportError(f'Konvertierte Datei überschreitet das FAT32-Limit: {plan.src.name}')

    temp_root = target / f'.DENONDJ2-sape-{uuid.uuid4().hex}'
    if temp_root.exists():
        raise NativeExportError('Temporärer Exportordner existiert bereits.')
    temp_root.mkdir()
    total = len(to_copy) + 2
    done = 0
    copied = converted = 0
    try:
        if progress:
            progress(0, total)
        for plan in to_copy:
            _check_stop(stop)
            dest = temp_root / _inside_denondj2(plan.rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            suffix = Path(plan.filename).suffix
            fd, temp_name = tempfile.mkstemp(prefix='.sape-', suffix=suffix, dir=dest.parent)
            os.close(fd)
            temp_file = Path(temp_name)
            try:
                if plan.conv:
                    run = subprocess.run(c.ffmpeg_args(plan.src, temp_file, plan.row, plan.conv),
                                         capture_output=True, text=True)
                    if run.returncode:
                        raise NativeExportError('FFmpeg: ' + (run.stderr or '').strip()[-500:])
                    converted += 1
                else:
                    shutil.copy2(plan.src, temp_file)
                    copied += 1
                if temp_file.stat().st_size >= 2 ** 32:
                    raise NativeExportError(f'Exportdatei überschreitet das FAT32-Limit: {plan.filename}')
                with temp_file.open('rb') as handle:
                    os.fsync(handle.fileno())
                os.replace(temp_file, dest)
            finally:
                if temp_file.exists():
                    temp_file.unlink()

            performance = build_performance(plan)
            if performance is not None:
                memo = mx.memo_path(dest)
                memo.parent.mkdir(parents=True, exist_ok=True)
                memo.write_bytes(performance)

            done += 1
            if progress:
                progress(done, total)

        playlist_dir = temp_root / '.PLAYLIST'
        playlist_dir.mkdir()
        for entry in entries:
            mx.write_dpl(playlist_dir / (entry['stem'] + '.dpl'), entry['legacy_ids'])
        done += 1
        if progress:
            progress(done, total)

        egi_dir = temp_root / 'egiWork'
        egi_dir.mkdir()
        for filename, data in egi.items():
            (egi_dir / filename).write_bytes(data)
        done += 1
        if progress:
            progress(done, total)

        backup = None
        retired = None
        if merge_existing:
            moved_new = []
            try:
                # Preflight: never overwrite anything that is already on the stick.
                for plan in to_copy:
                    inside = _inside_denondj2(plan.rel)
                    source_audio = temp_root / inside
                    destination_audio = old_library / inside
                    if destination_audio.exists():
                        raise NativeExportError(
                            f'Ziel existiert bereits und wird nicht überschrieben: {plan.rel}')
                    source_memo = mx.memo_path(source_audio)
                    destination_memo = mx.memo_path(destination_audio)
                    if source_memo.exists() and destination_memo.exists():
                        raise NativeExportError(
                            f'Performance-Datei existiert bereits: {destination_memo}')

                # Add the staged audio/performance files to the existing tree.
                for plan in to_copy:
                    inside = _inside_denondj2(plan.rel)
                    source_audio = temp_root / inside
                    destination_audio = old_library / inside
                    if not source_audio.exists():
                        raise NativeExportError(f'Staging-Datei fehlt: {plan.rel}')
                    destination_audio.parent.mkdir(parents=True, exist_ok=True)
                    source_audio.rename(destination_audio)
                    moved_new.append(destination_audio)
                    source_memo = mx.memo_path(source_audio)
                    if source_memo.exists():
                        destination_memo = destination_audio.parent / '.DDJMEMO' / source_memo.name
                        destination_memo.parent.mkdir(parents=True, exist_ok=True)
                        source_memo.rename(destination_memo)
                        moved_new.append(destination_memo)

                # Swap the EGI/playlist metadata directories.  The existing
                # audio and .mmp files stay where they are.
                new_egi = temp_root / 'egiWork'
                new_playlist = temp_root / '.PLAYLIST'
                old_egi = temp_root / 'old-egiWork'
                old_playlist = temp_root / 'old-PLAYLIST'
                active_egi = old_library / 'egiWork'
                active_playlist = old_library / '.PLAYLIST'
                moved_old = []
                placed_new = []
                try:
                    if active_egi.exists():
                        active_egi.rename(old_egi)
                        moved_old.append((old_egi, active_egi))
                    if active_playlist.exists():
                        active_playlist.rename(old_playlist)
                        moved_old.append((old_playlist, active_playlist))
                    new_egi.rename(active_egi)
                    placed_new.append((active_egi, new_egi))
                    new_playlist.rename(active_playlist)
                    placed_new.append((active_playlist, new_playlist))
                except Exception:
                    for active_dir, stage_dir in reversed(placed_new):
                        try:
                            if active_dir.exists() and not stage_dir.exists():
                                active_dir.rename(stage_dir)
                        except OSError:
                            pass
                    for stage_dir, active_dir in reversed(moved_old):
                        try:
                            if stage_dir.exists() and not active_dir.exists():
                                stage_dir.rename(active_dir)
                        except OSError:
                            pass
                    raise
            except Exception:
                for path in reversed(moved_new):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
                raise
            shutil.rmtree(temp_root, ignore_errors=True)
            temp_root = None
        elif old_library.exists():
            backup = target / f'.DENONDJ2-sape-old-{uuid.uuid4().hex}'
            old_library.rename(backup)
            try:
                temp_root.rename(old_library)
            except Exception:
                backup.rename(old_library)
                raise
            # The old tree is already off the active path. Deleting hundreds
            # of audio files from a slow USB stick takes minutes; move it to
            # the volume trash instead (a same-filesystem rename).
            retired = _move_old_library_to_trash(backup, target)
        else:
            temp_root.rename(old_library)
        temp_root = None
    finally:
        if temp_root is not None and temp_root.exists():
            shutil.rmtree(temp_root, ignore_errors=True)

    # On FAT32 macOS leaves "._" AppleDouble files next to everything written
    # above. The MCX8000 would list ._name.dpl as a broken playlist.
    c.remove_appledouble(old_library)

    if merge_existing:
        message = (f'DENONDJ2 ergänzt: {added_count} neue Tracks hinzugefügt, '
                   f'{existing_count} bestehende behalten, {already_present} bereits vorhandene übersprungen. '
                   'Der Ngram-Suchindex und 4.egi werden noch nicht erzeugt; ein vorhandener Suchindex bleibt nicht erhalten.')
    else:
        message = 'DENONDJ2 geschrieben. Der Ngram-Suchindex und 4.egi werden noch nicht erzeugt.'
        if retired is not None:
            message += ' Die alte Bibliothek liegt im Papierkorb des Laufwerks; Papierkorb leeren schafft Platz.'
        elif backup is not None:
            message += ' Die alte Bibliothek bleibt als versteckter Backup-Ordner auf dem Stick.'
    result = {
        'path': str(old_library), 'native': True, 'tracks': len(plans),
        'playlists': len(entries), 'copied': copied, 'converted': converted, 'skipped': 0,
        'replaced': bool(replace and had_old_library),
        'old_library': str(retired or backup) if (retired is not None or backup is not None) else None,
        'old_library_in_trash': retired is not None,
        'egi_pages': {name: len(data) // PAGE_SIZE for name, data in egi.items()},
        'warnings': [],
        'message': message,
    }
    if merge_existing:
        result.update({'added': added_count, 'existing_tracks': existing_count,
                       'already_present': already_present})
    return result
