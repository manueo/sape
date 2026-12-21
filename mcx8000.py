"""Native Denon MCX8000 / DENONDJ2 legacy files.

Engine Prime 1.6.1 writes a legacy library for the MCX8000 next to the modern
Engine Library:

    DENONDJ2/.PLAYLIST/*.dpl                  playlist order (CRC-32/MPEG-2)
    DENONDJ2/DDJ_MUSIC/**/<audio>             audio files
    DENONDJ2/DDJ_MUSIC/**/.DDJMEMO/*.mmp      performance memo of an MP3 (cues, beatgrid, waves)
    DENONDJ2/DDJ_MUSIC/**/.DDJMEMO/*.mwv      the same for a WAV
    DENONDJ2/egiWork/{0,1,2,3}.egi            legacy database

Only formats that were checked against real Engine Prime exports are implemented
here.  The details are documented in ``analytic.md``; page numbers in that file
are zero-based page indices, while :class:`EgiFile` accepts 1-based file pages
and :class:`CatalogEntry` keeps the on-disk zero-based values.

This module contains the format readers and the ``.dpl``/``.mmp`` writers.  The
whole-library DENONDJ2 writer lives in :mod:`sape_mcx_export`; the public
:class:`MCX8000Exporter` delegates to it.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable, Sequence

PAGE_SIZE = 16384
TICKS = 900
# Overflow lists in 2.egi use 129-byte slots: one marker byte and up to 32
# unaligned uint32 legacy track IDs.  Large lists span several slots.
SLOT_SIZE = 129
SLOT_IDS = 32
MASTER_TABLES = {
    'MSC_MST', 'MSC_TITLE', 'MSC_MEMO', 'MSC_ISFILE',
    'GNR_MST', 'ART_MST', 'ALB_MST', 'PTH_MST', 'CMM_MST', 'MSK_MST', 'FNM_MST', 'LBL_MST',
}
GROUP_TABLES = {
    'PTH_TBL', 'CMM_TBL', 'MSK_TBL', 'GNR_TBL', 'ART_TBL', 'ALB_TBL', 'BPM_TBL', 'PBC_TBL',
    'RYR_TBL', 'DAD_TBL', 'DRT_TBL', 'TRN_TBL', 'FNM_TBL', 'MEM_TBL', 'LBL_TBL', 'BTR_TBL',
}
SORT_TABLES = {
    'TTL_SRT', 'TTB_SRT', 'GNRSRT', 'ART_SRT', 'ALB_SRT', 'CMM_SRT', 'MSK_SRT', 'PTH_SRT',
    'LBL_SRT', 'FNM_SRT', 'FPT_SRT', 'TTL_UNQ_SRT', 'GNR_UNQ_SRT', 'ART_UNQ_SRT', 'ALB_UNQ_SRT',
    'CMM_UNQ_SRT', 'MSK_UNQ_SRT', 'PTH_UNQ_SRT', 'LBL_UNQ_SRT', 'FNM_UNQ_SRT', 'GNR_UNQ_USR_SRT',
}


class LegacyFormatError(ValueError):
    """The file does not follow the documented Engine Prime legacy layout."""


# ---------------------------------------------------------------------------
# .dpl: legacy playlist
# ---------------------------------------------------------------------------

def _crc32_table():
    table = []
    for i in range(256):
        c = i << 24
        for _ in range(8):
            c = ((c << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if c & 0x80000000 else (c << 1) & 0xFFFFFFFF
        table.append(c)
    return table


_CRC_TABLE = _crc32_table()


def crc32_mpeg2(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for b in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _CRC_TABLE[((crc >> 24) ^ b) & 0xFF]
    return crc


def read_dpl(path: Path | str) -> list[int]:
    """Read a legacy playlist and verify its CRC."""
    data = Path(path).read_bytes()
    if len(data) < 8:
        raise LegacyFormatError(f'{path}: .dpl zu kurz')
    count = struct.unpack_from('<I', data, 0)[0]
    if len(data) != 4 + 4 * count + 4:
        raise LegacyFormatError(f'{path}: .dpl-Länge passt nicht zu {count} Tracks')
    ids = list(struct.unpack_from(f'<{count}I', data, 4))
    expected = struct.unpack_from('<I', data, 4 + 4 * count)[0]
    actual = crc32_mpeg2(data[:4 + 4 * count])
    if expected != actual:
        raise LegacyFormatError(f'{path}: .dpl-CRC falsch (erwartet {actual:08X}, gefunden {expected:08X})')
    return ids


def build_dpl(ids: Iterable[int]) -> bytes:
    ids = [int(x) for x in ids]
    if any(x < 0 or x > 0xFFFFFFFF for x in ids):
        raise ValueError('Track-ID außerhalb von uint32')
    body = struct.pack(f'<I{len(ids)}I', len(ids), *ids)
    return body + struct.pack('<I', crc32_mpeg2(body))


def write_dpl(path: Path | str, ids: Iterable[int]) -> None:
    Path(path).write_bytes(build_dpl(ids))


# ---------------------------------------------------------------------------
# .mmp: legacy performance memo
# ---------------------------------------------------------------------------

_MMP_SPECIAL = {b'BGPF': 20}   # the length field says 24, payload is 20 bytes

# The memo file is named after the audio file, with an extension per audio format: Engine Prime 1.6.1
# writes <stem>.mmp next to an MP3 and <stem>.mwv next to a WAV, same MEMO content. The MCX8000 reads
# only that name: with a WAV it ignores a .mmp, draws the waveform while playing and writes its own
# .mwv (device test 2026-12-16). The names for AIFF and AAC are unknown; .mmp is the fallback.
MEMO_SUFFIX = {'.mp3': '.mmp', '.wav': '.mwv'}


def memo_suffix(audio: Path | str) -> str:
    return MEMO_SUFFIX.get(Path(audio).suffix.lower(), '.mmp')


def memo_path(audio: Path | str) -> Path:
    """``.DDJMEMO/<stem>.mmp`` (MP3) or ``.mwv`` (WAV) next to an audio file."""
    audio = Path(audio)
    return audio.parent / '.DDJMEMO' / (audio.stem + memo_suffix(audio))


def _mmp_records(data: bytes) -> list[tuple[bytes, bytes]]:
    if len(data) < 8 or data[:4] != b'MEMO':
        raise LegacyFormatError('Keine MEMO-Datei (Header fehlt)')
    root_length = struct.unpack_from('<I', data, 4)[0]
    # Engine Prime and SAPE write size - 16; the MCX8000 writes its own .mwv with size - 8 (new) or
    # size - 4 (rewritten after play).
    if root_length not in (len(data) - 16, len(data) - 8, len(data) - 4):
        raise LegacyFormatError(f'MEMO root_length {root_length} passt nicht zu {len(data)} Bytes')
    records, offset = [], 8
    while offset < len(data):
        if offset + 8 > len(data):
            raise LegacyFormatError('MEMO: abgeschnittener Record-Kopf')
        tag = data[offset:offset + 4]
        length = struct.unpack_from('<I', data, offset + 4)[0]
        payload_length = _MMP_SPECIAL.get(tag, length) if tag == b'BGPF' and length == 24 else length
        if offset + 8 + payload_length > len(data):
            raise LegacyFormatError(f'MEMO: Record {tag!r} ragt über das Dateiende')
        records.append((tag, data[offset + 8:offset + 8 + payload_length]))
        offset += 8 + payload_length
    if offset != len(data):
        raise LegacyFormatError('MEMO: Records enden nicht am Dateiende')
    if not records:
        raise LegacyFormatError('MEMO ohne Records')
    return records


def _int32(payload: bytes, what: str) -> int:
    if len(payload) != 4:
        raise LegacyFormatError(f'{what}: erwartet 4 Bytes, gefunden {len(payload)}')
    return struct.unpack('<i', payload)[0]


def read_mmp(path: Path | str) -> dict:
    """Read a ``.mmp`` and decode the records understood so far."""
    data = Path(path).read_bytes()
    records = _mmp_records(data)
    payloads = {tag.decode('ascii', 'replace'): payload for tag, payload in records}
    out = {'records': records, 'root_length': struct.unpack_from('<I', data, 4)[0]}
    if 'CUEP' in payloads:
        out['cue'] = _int32(payloads['CUEP'], 'CUEP')
    hot = []
    for i in range(1, 9):
        key = f'H{i}PT'
        if key in payloads:
            hot.append(_int32(payloads[key], key))
    if hot:
        out['hot_cues'] = hot
    if 'CUEB' in payloads:
        p = payloads['CUEB']
        if len(p) != 4:
            raise LegacyFormatError('CUEB: erwartet 4 Bytes')
        out['cueb'] = struct.unpack('<I', p)[0]
    if 'BEAT' in payloads:
        p = payloads['BEAT']
        if len(p) < 8:
            raise LegacyFormatError('BEAT: zu kurz')
        bpm, count = struct.unpack_from('<fI', p, 0)
        if len(p) != 8 + 8 * count:
            raise LegacyFormatError(f'BEAT: {count} Beats, aber {len(p)} Bytes')
        out['beat'] = {
            'bpm': bpm,
            'ticks': list(struct.unpack_from(f'<{count}I', p, 8)),
            'bpm_x10': list(struct.unpack_from(f'<{count}I', p, 8 + 4 * count)),
        }
    if 'BGPF' in payloads:
        p = payloads['BGPF']
        if len(p) != 20:
            raise LegacyFormatError('BGPF: erwartet 20 Nutzbytes')
        constant, grid_start, beat_count, duration_ms, tail = struct.unpack('<IiIII', p)
        out['bgpf'] = {'constant': constant, 'grid_start_ms': grid_start, 'beat_count': beat_count,
                       'duration_ms': duration_ms, 'tail': tail}
    for tag in ('WAVE', 'WVCL', 'SSID'):
        if tag in payloads:
            out[tag.lower()] = payloads[tag]
    return out


def _mmp_pack(records: Sequence[tuple[bytes, bytes]]) -> bytes:
    out = bytearray(b'MEMO\0\0\0\0')
    for tag, payload in records:
        if len(tag) != 4:
            raise ValueError('MEMO-Tag muss 4 Bytes lang sein')
        length = 24 if tag == b'BGPF' and len(payload) == 20 else len(payload)
        out += tag + struct.pack('<I', length) + payload
    struct.pack_into('<I', out, 4, len(out) - 16)
    return bytes(out)


def build_mmp(*, cue: int = 0, hot_cues: Sequence[int] = (-1,) * 8,
              cueb: int, bpm: float, beat_ticks: Sequence[int], bpm_x10: int | Sequence[int] | None = None,
              bgpf: Sequence[int], wave: bytes, wvcl: bytes, ssid: bytes = b'\0' * 16) -> bytes:
    """Build a ``.mmp`` in the record order of Engine Prime 1.6.1.

    ``bgpf`` holds (constant, grid_start_ms, beat_count, duration_ms, tail).
    ``wave`` is the 1024-byte mono waveform and ``wvcl`` the 3072-byte
    channel-planar overview waveform.  ``bpm_x10`` may be one value for all
    beats or one value per beat.
    """
    if len(hot_cues) != 8:
        raise ValueError('Genau acht Hot-Cue-Positionen angeben')
    if len(wave) != 1024:
        raise ValueError('WAVE muss 1024 Bytes lang sein')
    if len(wvcl) != 3072:
        raise ValueError('WVCL muss 3072 Bytes lang sein')
    if len(ssid) != 16:
        raise ValueError('SSID muss 16 Bytes lang sein')
    if len(bgpf) != 5:
        raise ValueError('BGPF braucht fünf Werte')
    if bpm_x10 is None:
        bpm_x10 = math.floor(bpm * 10 + 0.5)
    if isinstance(bpm_x10, int):
        bpm_x10 = [bpm_x10] * len(beat_ticks)
    bpm_x10 = list(bpm_x10)
    if len(bpm_x10) != len(beat_ticks):
        raise ValueError('bpm_x10 muss einen Wert pro Beat enthalten')
    records: list[tuple[bytes, bytes]] = [
        (b'CUEP', struct.pack('<i', int(cue))),
        *[(f'H{i}PT'.encode(), struct.pack('<i', int(p))) for i, p in enumerate(hot_cues, 1)],
        (b'CUEB', struct.pack('<I', int(cueb))),
        (b'WAVE', bytes(wave)),
        (b'BEAT', struct.pack('<fI', float(bpm), len(beat_ticks)) +
         struct.pack(f'<{len(beat_ticks)}I', *map(int, beat_ticks)) +
         struct.pack(f'<{len(bpm_x10)}I', *bpm_x10)),
        (b'BGPF', struct.pack('<IiIII', int(bgpf[0]), int(bgpf[1]), int(bgpf[2]), int(bgpf[3]), int(bgpf[4]))),
        (b'WVCL', bytes(wvcl)),
        (b'SSID', bytes(ssid)),
    ]
    return _mmp_pack(records)


def write_mmp(path: Path | str, **fields) -> None:
    Path(path).write_bytes(build_mmp(**fields))


# ---------------------------------------------------------------------------
# .egi: legacy database
# ---------------------------------------------------------------------------

@dataclass
class EgiFile:
    """A page-addressed ``.egi`` file.  Methods take 1-based file page numbers."""

    path: Path
    data: bytes
    header: bytes = field(init=False)
    page_count: int = field(init=False)

    def __post_init__(self):
        if len(self.data) < PAGE_SIZE or len(self.data) % PAGE_SIZE:
            raise LegacyFormatError(f'{self.path}: Größe ist kein Vielfaches von {PAGE_SIZE}')
        if self.data[:2] != b'55':
            raise LegacyFormatError(f'{self.path}: kein EGI-Header')
        self.header = self.data[:8]
        self.page_count = len(self.data) // PAGE_SIZE

    @classmethod
    def load(cls, path: Path | str) -> 'EgiFile':
        path = Path(path)
        return cls(path, path.read_bytes())

    @property
    def type(self) -> int:
        return struct.unpack_from('<H', self.header, 2)[0]

    def page(self, number: int) -> bytes:
        if not 1 <= number <= self.page_count:
            raise LegacyFormatError(f'{self.path}: Seite {number} existiert nicht (1..{self.page_count})')
        return self.data[(number - 1) * PAGE_SIZE:number * PAGE_SIZE]


@dataclass(frozen=True)
class CatalogEntry:
    """One entry of the 51-entry table catalog in ``0.egi``.

    The on-disk values are zero-based page indices:

    * ``content_index``: for master tables the zero-based index of the
      ``*_sysmt`` page; otherwise the zero-based index of the page holding the
      table (pointer table for tables, text records for sort tables).
    * ``index_index``: zero-based 2.egi page index of the block descriptor,
      or 0 if the entry has no 2.egi block.
    * ``descriptor_id``: table descriptor number (1..12 master tables,
      13..28 group tables, 29..49 sort tables, 0 information block).
    """

    name: str
    content_index: int
    index_index: int
    descriptor_id: int
    raw: bytes

    @property
    def is_master(self) -> bool:
        return self.name in MASTER_TABLES

    @property
    def data_page(self) -> int:
        """1-based file page of the pointer table (master) or data/text page."""
        return self.content_index if self.is_master else self.content_index + 1

    @property
    def index_page(self) -> int:
        """1-based file page of the 2.egi block descriptor (0 if none)."""
        return self.index_index + 1 if self.index_index else 0


def read_catalog(path: Path | str) -> dict[str, CatalogEntry]:
    """Parse the table catalog in ``0.egi`` (51 entries, 140 bytes each)."""
    egi = EgiFile.load(path)
    if egi.page_count < 4:
        raise LegacyFormatError(f'{path}: Katalogseite fehlt')
    page = egi.page(4)
    count = struct.unpack_from('<I', page, 12)[0]
    if count != 51:
        raise LegacyFormatError(f'{path}: unerwartete Katalogzahl {count}')
    entries = {}
    for i in range(count):
        raw = page[0x10 + i * 0x8C:0x10 + (i + 1) * 0x8C]
        name = raw[0x12:].split(b'\0', 1)[0].decode('ascii')
        entries[name] = CatalogEntry(
            name=name,
            content_index=struct.unpack_from('<I', raw, 0x34)[0],
            index_index=struct.unpack_from('<I', raw, 0x38)[0],
            descriptor_id=struct.unpack_from('<I', raw, 0x3C)[0],
            raw=raw,
        )
    return entries


def _text(payload: bytes) -> str:
    return payload.decode('utf-16le', 'replace').split('\0', 1)[0]


def _pointer_table(page: bytes) -> list[tuple[int, int]]:
    count = struct.unpack_from('<I', page, 12)[0]
    if 16 + 8 * count > PAGE_SIZE:
        raise LegacyFormatError(f'Pointertabelle zu groß ({count} Einträge)')
    return [struct.unpack_from('<II', page, 16 + 8 * i) for i in range(count)]


@dataclass
class _Library:
    catalog: dict[str, CatalogEntry]
    egi0: EgiFile
    egi1: EgiFile
    egi2: EgiFile
    egi3: EgiFile

    def blob(self, offset: int) -> bytes:
        """Read a 0x74 blob from 3.egi, following pool pages across boundaries.

        The first 8 bytes of every 3.egi data page are ``[prev, next]`` page
        indices (0-based).  Blob payloads may continue on the next page of the
        pool chain after that 8-byte header.
        """
        data = self.egi3.data
        position = offset

        def read(length: int) -> bytes:
            nonlocal position
            out = bytearray()
            while length:
                page = position // PAGE_SIZE
                within = position % PAGE_SIZE
                if page <= 0 or page >= self.egi3.page_count or within < 8:
                    raise LegacyFormatError(f'{self.egi3.path}: ungültiger Blob-Offset 0x{position:x}')
                take = min(length, PAGE_SIZE - within)
                out += data[page * PAGE_SIZE + within:page * PAGE_SIZE + within + take]
                position += take
                length -= take
                if length:
                    next_page = struct.unpack_from('<I', data, page * PAGE_SIZE + 4)[0]
                    if not next_page:
                        raise LegacyFormatError(f'{self.egi3.path}: Blob endet ohne Folgezeile bei 0x{offset:x}')
                    position = next_page * PAGE_SIZE + 8
            return bytes(out)

        head = read(3)
        if head[0] != 0x74:
            raise LegacyFormatError(f'{self.egi3.path}: kein 0x74-Blob bei 0x{offset:x}')
        length = struct.unpack_from('<H', head, 1)[0]
        return read(length)

    def master_blobs(self, name: str) -> dict[int, bytes]:
        entry = self.catalog[name]
        if not entry.is_master:
            raise LegacyFormatError(f'{name} ist keine Mastertabelle')
        out = {}
        for pointer, master_id in _pointer_table(self.egi1.page(entry.data_page)):
            out[master_id] = self.blob(pointer * 8)
        return out

    def master_text(self, name: str) -> dict[int, str]:
        return {i: _text(blob) for i, blob in self.master_blobs(name).items()}

    def master_u32(self, name: str) -> dict[int, int]:
        out = {}
        for i, blob in self.master_blobs(name).items():
            if len(blob) < 4:
                raise LegacyFormatError(f'{name}[{i}]: erwartet uint32')
            out[i] = struct.unpack_from('<I', blob, 0)[0]
        return out

    def overflow(self, page_index: int, needed: int, meta: int) -> list[int]:
        """Read the overflow continuation of one group.

        ``page_index`` is the zero-based 2.egi page index stored in a record.
        ``meta`` holds the one-based slot index in its low 16 bits; each slot
        starts 129 bytes apart and holds up to 32 unaligned uint32 track IDs.
        A list longer than one slot continues contiguously across slots.
        """
        page = self.egi2.page(page_index + 1)
        if not needed:
            return []
        slot = meta & 0xffff
        if not slot:
            raise LegacyFormatError(f'Overflow-Seite {page_index}: Slot 0 in meta 0x{meta:08x}')
        start = 8 + SLOT_SIZE * (slot - 1)
        if start + 1 + 4 * needed > PAGE_SIZE:
            raise LegacyFormatError(f'Overflow-Liste auf Seite {page_index} ragt über die Seite')
        if page[start] != 0x75:
            raise LegacyFormatError(
                f'Overflow-Seite {page_index}, Slot {slot}: Marker 0x{page[start]:02x} statt 0x75')
        return list(struct.unpack_from(f'<{needed}I', page, start + 1))

    def group_records(self, name: str) -> list[dict]:
        """Read a 24-byte group table (``*_TBL``) including overflow IDs.

        Above 682 records the catalog page is a root of ``(leaf page index, last value)``
        entries; the header's third value is the last leaf.
        """
        page = self.egi1.page(self.catalog[name].data_page)
        tail, count = struct.unpack_from('<2I', page, 8)
        if not tail:
            return self._group_leaf(page, name)
        if 16 + 8 * count > PAGE_SIZE:
            raise LegacyFormatError(f'{name}: zu viele Blattseiten ({count})')
        leaves = [struct.unpack_from('<I', page, 16 + 8 * i)[0] for i in range(count)] + [tail]
        out = []
        for i, index in enumerate(leaves):
            leaf = self.egi1.page(index + 1)
            links = (leaves[i - 1] if i else 0, leaves[i + 1] if i + 1 < len(leaves) else 0)
            if struct.unpack_from('<2I', leaf, 0) != links:
                raise LegacyFormatError(f'{name}: Blattkette ist beschädigt (Seite {index})')
            out += self._group_leaf(leaf, name)
        return out

    def _group_leaf(self, page: bytes, name: str) -> list[dict]:
        count = struct.unpack_from('<I', page, 12)[0]
        if 16 + 24 * count > PAGE_SIZE:
            raise LegacyFormatError(f'{name}: zu viele Records ({count})')
        out = []
        for i in range(count):
            matches, overflow, meta, first, second, value = struct.unpack_from('<6I', page, 16 + 24 * i)
            ids = [first, second][:min(matches, 2)]
            if matches > 2:
                ids += self.overflow(overflow, matches - 2, meta)
            out.append({'value': value, 'matches': matches, 'overflow': overflow, 'meta': meta,
                        'ids': ids})
        return out

    def _text_records(self, page: bytes, name: str) -> list[dict]:
        """Read one leaf page of a materialised text table (22-byte headers)."""
        count = struct.unpack_from('<I', page, 12)[0]
        out, offset = [], 16
        for _ in range(count):
            if offset + 22 > PAGE_SIZE:
                raise LegacyFormatError(f'{name}: Record ragt über die Seite')
            size = struct.unpack_from('<H', page, offset)[0]
            if size < 22 or offset + size > PAGE_SIZE:
                raise LegacyFormatError(f'{name}: ungültige Recordgröße {size}')
            matches, overflow, meta, first, second = struct.unpack_from('<5I', page, offset + 2)
            ids = [first, second][:min(matches, 2)]
            if matches > 2:
                ids += self.overflow(overflow, matches - 2, meta)
            key = _text(page[offset + 22:offset + size])
            out.append({'key': key, 'matches': matches, 'overflow': overflow, 'meta': meta, 'ids': ids})
            offset += size
        return out

    def _text_root(self, page: bytes) -> list[tuple[str, int]]:
        """Read compact ``(last key, child page index)`` directory entries of a root page."""
        count = struct.unpack_from('<I', page, 12)[0]
        out, offset = [], 16
        for _ in range(count):
            if offset + 6 > PAGE_SIZE:
                raise LegacyFormatError('Text-Wurzelseite: Verzeichniseintrag ragt über die Seite')
            size = struct.unpack_from('<H', page, offset)[0]
            child = struct.unpack_from('<I', page, offset + 2)[0]
            if size < 6 or offset + size > PAGE_SIZE:
                raise LegacyFormatError('Text-Wurzelseite: ungültige Eintragsgröße')
            out.append((_text(page[offset + 6:offset + size]), child))
            offset += size
        return out

    def sort_records(self, name: str) -> list[dict]:
        """Read a materialised sorted table with UTF-16LE keys.

        Small tables are a single leaf page with 22-byte record headers.  Once
        a table exceeds one page, its catalog page becomes a compact directory
        of ``(last key, child page index)`` entries and its records live on
        leaf pages linked by the two leading u32 values ``[prev, next]``.
        """
        entry = self.catalog[name]
        page = self.egi1.page(entry.data_page)
        header = struct.unpack_from('<3I', page, 0)
        if header[2] == 0:
            return self._text_records(page, name)
        entries = self._text_root(page)
        tail = header[2]
        children = [child for _, child in entries]
        if tail not in children:
            children.append(tail)
        links = {}
        for child in children:
            leaf = self.egi1.page(child + 1)
            prev, next_page = struct.unpack_from('<2I', leaf, 0)
            links[child] = (prev, next_page)
        starts = [child for child, (prev, _) in links.items() if prev == 0]
        if len(starts) != 1:
            raise LegacyFormatError(f'{name}: Textkette hat {len(starts)} Startseiten')
        out, child, seen = [], starts[0], set()
        while child:
            if child in seen or child not in links:
                raise LegacyFormatError(f'{name}: Textkette ist beschädigt/zyklisch')
            seen.add(child)
            out += self._text_records(self.egi1.page(child + 1), name)
            child = links[child][1]
        return out


def _date_from_packed(value: int) -> str | None:
    """DAD field: (year << 16) | ((month - 1) << 8) | day, local calendar date (Engine Prime 1.6.1).

    Checked against ``Engine Library/m.db`` (MetaDataInteger type 3, local midnight): 0x07EA0B10 is
    2026-12-16, 0x07E90A0B is 2025-11-11.
    """
    if not value:
        return None
    year, month0, day = value >> 16, (value >> 8) & 0xFF, value & 0xFF
    try:
        return date(year, month0 + 1, day).isoformat()
    except ValueError:
        return None


def packed_date(day: date) -> int:
    """Inverse of the DAD field decoding."""
    return (day.year << 16) | ((day.month - 1) << 8) | day.day


def _find_denondj2(path: Path) -> Path:
    path = Path(path)
    if path.name == 'egiWork' and (path / '0.egi').is_file():
        return path.parent
    for candidate in (path, path / 'DENONDJ2', path.parent / 'DENONDJ2'):
        if (candidate / 'egiWork' / '0.egi').is_file():
            return candidate
    raise FileNotFoundError(f'Kein DENONDJ2/egiWork unter {path}')


def read_legacy_library(path: Path | str) -> dict:
    """Read a ``DENONDJ2`` directory or a USB root containing one.

    Returns a dict with ``tracks`` in legacy-ID order, ``playlists`` from
    ``.PLAYLIST/*.dpl`` and the raw table contents.  Exact BPM and cues come
    from the matching ``.mmp``/``.mwv`` when it is present.
    """
    denondj2 = _find_denondj2(Path(path))
    root = denondj2.parent
    egi_dir = denondj2 / 'egiWork'
    egi0, egi1, egi2, egi3 = (EgiFile.load(egi_dir / f'{i}.egi') for i in range(4))
    egi4 = EgiFile.load(egi_dir / '4.egi') if (egi_dir / '4.egi').is_file() else None
    catalog = read_catalog(egi_dir / '0.egi')
    lib = _Library(catalog, egi0, egi1, egi2, egi3)

    titles = lib.master_text('MSC_TITLE')
    artists = lib.master_text('ART_MST')
    albums = lib.master_text('ALB_MST')
    directories = lib.master_text('PTH_MST')
    keys = lib.master_text('MSK_MST')
    filenames = lib.master_text('FNM_MST')
    genres = lib.master_text('GNR_MST')
    comments = lib.master_text('CMM_MST')
    labels = lib.master_text('LBL_MST')
    memos = lib.master_u32('MSC_MEMO')
    is_files = lib.master_u32('MSC_ISFILE')

    # FNM_TBL and MEM_TBL are indirect: grouped_value is the master ID and the
    # IDs are the legacy track IDs.
    def track_master_ids(table: str) -> dict[int, int]:
        out = {}
        for record in lib.group_records(table):
            for track_id in record['ids']:
                out[track_id] = record['value']
        return out

    fnm_for_track = track_master_ids('FNM_TBL')
    memo_for_track = track_master_ids('MEM_TBL')

    tracks = []
    for track_id, blob in sorted(lib.master_blobs('MSC_MST').items()):
        if len(blob) != 60:
            raise LegacyFormatError(f'MSC_MST[{track_id}]: erwartet 60 Nutzbytes, gefunden {len(blob)}')
        f = struct.unpack('<15I', blob)
        fnm_id = fnm_for_track.get(track_id)
        directory = directories.get(f[3], '')
        filename = filenames.get(fnm_id, '') if fnm_id else ''
        relative = (directory + filename) if directory else filename
        full = root / relative if relative else None
        performance = None
        if full is not None:
            mmp_path = memo_path(full)
            if mmp_path.is_file():
                performance = read_mmp(mmp_path)
        tracks.append({
            'legacy_id': track_id,
            'fields': f,
            'title': titles.get(track_id, ''),
            'artist': artists.get(f[1], ''),
            'album': albums.get(f[2], ''),
            'directory': directory,
            'filename': filename,
            'path': relative,
            'full_path': full,
            'genre_id': f[0], 'genre': genres.get(f[0], ''),
            'comment_id': f[4], 'comment': comments.get(f[4], ''),
            'key_id': f[5], 'key': keys.get(f[5], ''),
            'bpm_bucket': f[6],
            'pbc': f[7], 'ryr': f[8],
            'date_added': _date_from_packed(f[9]),
            'duration': f[10] - 1 if f[10] else None,
            'play_order': f[11] - 1 if f[11] else None,
            'btr': f[12], 'label_id': f[13], 'label': labels.get(f[13], ''),
            'fnm_id': fnm_id, 'memo_id': memo_for_track.get(track_id),
            'memo_value': memos.get(track_id),
            'isfile': is_files.get(track_id),
            'performance': performance,
        })

    playlists = []
    playlist_dir = denondj2 / '.PLAYLIST'
    if playlist_dir.is_dir():
        for path in sorted(playlist_dir.glob('*.dpl')):
            # macOS stores extended attributes on FAT32 as AppleDouble files
            # ("._name.dpl"); they are not playlists.
            if path.name.startswith('._'):
                continue
            playlists.append({'name': path.stem, 'track_ids': read_dpl(path), 'path': path})

    tables = {name: lib.group_records(name) for name in GROUP_TABLES}
    # GNR_UNQ_USR_SRT is the preloaded, user-visible genre catalogue on 1.egi
    # page 62 (0-based 61).  It is not a regular text table and is left out.
    sorts = {name: lib.sort_records(name) for name in SORT_TABLES - {'GNR_UNQ_USR_SRT'}}
    # Sorted tables with the same on-disk records (SRT vs UNQ_SRT) verify the
    # catalog mapping, but the validated reader paths only need the titles.
    return {
        'denondj2': denondj2,
        'egi_pages': {str(i): egi.page_count for i, egi in enumerate((egi0, egi1, egi2, egi3))},
        'egi4_pages': egi4.page_count if egi4 else 0,
        'tracks': tracks,
        'playlists': playlists,
        'tables': tables,
        'sorts': sorts,
    }


# ---------------------------------------------------------------------------
# Native export boundary
# ---------------------------------------------------------------------------

class MCX8000Exporter:
    """Public entry point for the native DENONDJ2 writer.

    The implementation lives in :mod:`sape_mcx_export` because it also needs
    SAPE's audio helpers.  The search/Ngram index and ``4.egi`` are currently
    not emitted; playback data, sorting and playlists are complete.
    """

    available = True

    def export(self, db, target, playlist_ids, **options):
        from sape_mcx_export import export_native
        return export_native(db, target, playlist_ids, **options)


def _print_library(library: dict) -> None:
    playlists = library['playlists']
    print(f"{library['denondj2']}: {len(library['tracks'])} Tracks")
    pages = ', '.join(f'{name}.egi {count}' for name, count in library['egi_pages'].items())
    if library.get('egi4_pages'):
        pages += f", 4.egi {library['egi4_pages']}"
    print(f'Seiten: {pages}')
    for playlist in playlists:
        ids = playlist['track_ids']
        preview = ', '.join(str(x) for x in ids[:12]) + (' …' if len(ids) > 12 else '')
        print(f"Playlist {playlist['name']}: {len(ids)} Tracks [{preview}]")
    print()
    print(f"{'ID':>3}  {'BPM':>8}  {'Bucket':>6}  {'Dauer':>6}  {'Key':<4}  Titel")
    for track in library['tracks']:
        perf = track['performance'] or {}
        beat = perf.get('beat') or {}
        bpm = f"{beat['bpm']:.3f}" if beat else ''
        print(f"{track['legacy_id']:>3}  {bpm:>8}  {track['bpm_bucket']:>6}  {str(track['duration']):>6}  "
              f"{track['key']:<4}  {track['title']}")
        print(f"     {track['artist']} — {track['album']}")
        if perf:
            cues = [x for x in perf.get('hot_cues', []) if x >= 0]
            print(f"     Cue {perf.get('cue')} Ticks, Hot Cues {cues or '—'}")


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import json
    parser = argparse.ArgumentParser(description='DENONDJ2-Bibliothek lesen und prüfen')
    parser.add_argument('path', help='USB-Wurzel, DENONDJ2-Ordner oder egiWork-Ordner')
    parser.add_argument('--json', action='store_true', help='maschinenlesbare Zusammenfassung')
    args = parser.parse_args(argv)
    library = read_legacy_library(args.path)
    if args.json:
        tracks = []
        for track in library['tracks']:
            perf = track['performance'] or {}
            beat = perf.get('beat') or {}
            tracks.append({
                'legacy_id': track['legacy_id'], 'title': track['title'], 'artist': track['artist'],
                'album': track['album'], 'key': track['key'], 'bpm_bucket': track['bpm_bucket'],
                'bpm': beat.get('bpm'), 'duration': track['duration'], 'play_order': track['play_order'],
                'date_added': track['date_added'], 'path': track['path'],
                'cue_ticks': perf.get('cue'), 'hot_cue_ticks': perf.get('hot_cues'),
            })
        print(json.dumps({
            'denondj2': str(library['denondj2']), 'egi_pages': library['egi_pages'],
            'egi4_pages': library.get('egi4_pages', 0), 'tracks': tracks,
            'playlists': [{'name': p['name'], 'track_ids': p['track_ids']} for p in library['playlists']],
        }, ensure_ascii=False, indent=2))
    else:
        _print_library(library)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
