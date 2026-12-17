"""Copy raw files from a mounted USB stick to the computer.

The module has no Qt dependencies so it can be used by a worker thread and
tested independently from the GUI.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

COPY_CHUNK = 1024 * 1024


def _unique_names(records: list[dict]) -> list[str]:
    """Allocate collision-free flat names (case-insensitive, FAT friendly)."""
    used: set[str] = set()
    names: list[str] = []
    for record in records:
        name = record['name']
        path = Path(name)
        stem, suffix = path.stem, path.suffix
        candidate = name
        number = 2
        while candidate.casefold() in used:
            candidate = f'{stem} ({number}){suffix}'
            number += 1
        used.add(candidate.casefold())
        names.append(candidate)
    return names


def copy_files(records: list[dict], target, source_root, *, preserve_structure: bool = True,
               overwrite: bool = False, progress=None, stop=None) -> dict:
    """Copy ``records`` (dicts from :class:`StickDialog`) to ``target``.

    The relative path below the stick is preserved by default.  Existing files
    are skipped unless ``overwrite`` is true.  Individual file errors are
    collected in the result instead of aborting the whole copy.
    """
    target = Path(target).expanduser()
    source_root = Path(source_root).expanduser().resolve()
    if target.exists() and not target.is_dir():
        raise ValueError('Das Ziel ist kein Ordner.')
    target_resolved = target.resolve()
    if target_resolved == source_root or target_resolved.is_relative_to(source_root):
        raise ValueError('Das Ziel darf nicht im Stick-Ordner liegen.')
    target.mkdir(parents=True, exist_ok=True)

    flat_names = None if preserve_structure else _unique_names(records)
    total = sum(int(record.get('size') or 0) for record in records)
    done = 0
    copied = skipped = bytes_copied = 0
    failed: list[dict] = []
    cancelled = False

    def report(rel=''):
        if progress:
            progress(done, total, rel)

    def stopped():
        return stop is not None and stop.is_set()

    report()
    for index, record in enumerate(records):
        source = Path(record['full'])
        start_done = done
        record_size = int(record.get('size') or 0)
        if preserve_structure:
            relative = Path(record['rel'])
            if relative.is_absolute() or '..' in relative.parts:
                failed.append({'rel': record.get('rel', record.get('name', '')), 'error': 'ungültiger Pfad'})
                done = start_done + record_size
                report(record.get('rel', ''))
                continue
            destination = target / relative
        else:
            destination = target / flat_names[index]
        try:
            destination.resolve().relative_to(target_resolved)
        except ValueError:
            failed.append({'rel': record.get('rel', ''), 'error': 'Zielpfad verlässt den Ausgabeordner'})
            done = start_done + record_size
            report(record.get('rel', ''))
            continue
        if stopped():
            cancelled = True
            break

        if destination.exists():
            if not overwrite:
                skipped += 1
                done = start_done + record_size
                report(record.get('rel', ''))
                continue

        temporary = None
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary_name = tempfile.mkstemp(prefix='.sape-copy-', suffix=destination.suffix,
                                                   dir=destination.parent)
            os.close(fd)
            temporary = Path(temporary_name)
            with source.open('rb') as reader, temporary.open('wb') as writer:
                while True:
                    chunk = reader.read(COPY_CHUNK)
                    if not chunk:
                        break
                    writer.write(chunk)
                    done += len(chunk)
                    report(record.get('rel', ''))
                    if stopped():
                        cancelled = True
                        break
                writer.flush()
                os.fsync(writer.fileno())
            if cancelled:
                temporary.unlink(missing_ok=True)
                break
            try:
                shutil.copystat(source, temporary)
            except OSError:
                pass
            os.replace(temporary, destination)
            copied += 1
            bytes_copied += record_size
        except OSError as exc:
            failed.append({'rel': record.get('rel', record.get('name', '')), 'error': str(exc)})
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            done = start_done + record_size
            report(record.get('rel', ''))

    if done < total and not cancelled:
        done = total
    report()
    return {
        'target': str(target),
        'copied': copied,
        'skipped': skipped,
        'failed': failed,
        'bytes_copied': bytes_copied,
        'total_bytes': total,
        'cancelled': cancelled,
    }
