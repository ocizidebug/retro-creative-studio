"""Read-only project inventory with a per-project cache outside the project."""
import argparse
import collections
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unicodedata

SKILL = Path(__file__).resolve().parents[1]
GROUPS = {
    'video': 'mp4 mov m4v mkv webm mts avi mxf mpg ts 3gp flv ogv',
    'audio': 'mp3 wav aiff aif flac ogg opus m4a aac caf wma',
    'text': 'md txt pdf docx rtf srt vtt ass pages odt csv',
    'image': 'png jpg jpeg webp heic tiff tif bmp svg psd avif ai gif ico',
    'font': 'ttf otf woff woff2 ttc',
    'project': 'prproj drp fcpxml aep html tsx jsx json'
}
EXT = {s: k for k, v in GROUPS.items() for s in v.split()}
SKIP = {'.git', '.venv', 'node_modules', '__pycache__', '.cache'}
HINTS = ('voice', 'narrat', 'озвуч', 'диктор', 'голос', 'дубль', 'начит', 'речь', 'vo.')
def is_studio(folder):
    if folder == SKILL:
        return True
    marker = folder / 'SKILL.md'
    if marker.is_symlink() or not marker.is_file():
        return False
    with marker.open('rb') as f:
        header = f.read(1024).split(b'---', 2)
    return len(header) >= 2 and bool(re.search(
        rb"""(?m)^name:[ \t]*['"]?retro-creative-studio['"]?[ \t\r]*$""", header[1]))


def cache_path(root):
    base = (Path.home() / 'Library/Caches' if sys.platform == 'darwin'
            else Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache'))
    key = hashlib.sha256(os.fsencode(root)).hexdigest()
    return base / 'retro-creative-studio' / f'inventory-v1-{key}.json'


def load_cache(path):
    try:
        data = json.loads(path.read_text(encoding='utf8'))
        if isinstance(data, dict) and all(isinstance(v, dict) for v in data.values()):
            return data
    except (OSError, ValueError):
        pass
    return None


def save_cache(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
        try:
            tmp.write(json.dumps(data).encode())
            tmp.close()
            tmp_path.replace(path)
        finally:
            tmp_path.unlink(missing_ok=True)


def stamp(s):
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def reference_roles(root):
    path = root / 'studio-sources.csv'
    if path.is_symlink() or not path.is_file():
        return {}
    known = {}
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not {'sha256', 'id', 'role'}.issubset(reader.fieldnames or []):
            raise ValueError(f'{path} — нужны поля sha256,id,role')
        for row in reader:
            digest, key, role = ((row[k] or '').strip() for k in ('sha256', 'id', 'role'))
            digest = digest.lower()
            if not (re.fullmatch('[a-f0-9]{64}', digest) and key and role) or digest in known:
                raise ValueError(f'{path}, строка {reader.line_num} — проверьте хеш, дубли, ID и роль')
            known[digest] = dict(id=key, role=role)
    return known


def read_inventory(root, full, changes=False, refresh=False):
    cache = cache_path(root)
    previous = load_cache(cache)
    delta = changes and previous is not None
    old = previous or {}
    current = {}
    hashed = reused = 0
    known = reference_roles(root)
    counts = collections.Counter()
    records, errors = [], []
    def visit(folder):
        try:
            if is_studio(folder):
                return
            entries = sorted(folder.iterdir(),key=lambda p:p.name.casefold())
        except OSError as err:
            errors.append(str(err))
            return
        for path in entries:
            if path.name in SKIP or path.is_symlink() or path == cache.parent:
                continue
            if path.is_dir():
                yield from visit(path)
            elif path.is_file() and path.suffix.lower()[1:] in EXT:
                yield path
    for path in visit(root):
        group = EXT[path.suffix.lower()[1:]]
        counts[group] += 1
        rel = str(path.relative_to(root))
        name = unicodedata.normalize('NFC', rel.casefold())
        row = dict(path=rel,kind=group)
        prior = old.get(rel, {})
        try:
            entry = dict(stamp=stamp(path.stat()))
        except OSError as err:
            errors.append(str(err))
            continue
        if group == 'video':
            try:
                digest = prior.get('sha256')
                if (not refresh and prior.get('stamp') == entry['stamp']
                        and isinstance(digest, str) and re.fullmatch('[a-f0-9]{64}', digest)):
                    reused += 1
                else:
                    with path.open('rb') as stream:
                        digest = hashlib.file_digest(stream,'sha256').hexdigest()
                    if stamp(path.stat()) != entry['stamp']:
                        raise OSError(f'Видео изменилось при чтении: {path}')
                    hashed += 1
                entry['sha256'] = digest
                row['sha256'] = digest
                if digest in known:
                    source = known[digest]
                    row.update(id=source['id'],role=source['role'])
                    entry.update(id=row['id'], role=row['role'])
            except OSError as err:
                errors.append(str(err))
                continue
        if group == 'audio' and any(k in name for k in HINTS):
            row['check'] = 'Возможная озвучка'
        current[rel] = entry
        if delta:
            if prior != entry:
                row['change'] = 'modified' if rel in old else 'added'
                records.append(row)
        elif full or group in ('video','text') or 'check' in row or counts[group] <= 4:
            records.append(row)
    removed = sorted(old.keys() - current.keys()) if delta and not errors else []
    warning = None
    if not errors:
        try:
            if previous != current:
                save_cache(cache, current)
        except OSError as err:
            warning = str(err)
    return dict(root=str(root), python=sys.version.split()[0],
                mode='changes' if delta else ('all' if full else 'summary'),
                videos_hashed=hashed, videos_reused=reused, removed=removed, cache_warning=warning,
                cli={x:shutil.which(x) for x in ('ffmpeg','ffprobe','node','hyperframes')},
                counts=counts, shown=len(records), files=records, errors=errors)
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Обзор входов и опознание известных видео по SHA-256.')
    parser.add_argument('project',type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--all',action='store_true',help='Все найденные материалы поддерживаемых типов')
    mode.add_argument('--changes',action='store_true',help='Изменения с последнего обхода, при первом запуске — сводка')
    parser.add_argument('--refresh',action='store_true',help='Заново вычислить хеши всех видео')
    args=parser.parse_args()
    if not args.project.is_dir():
        parser.error('Нужна существующая папка выпуска.')
    try:
        result=read_inventory(args.project.resolve(),args.all,args.changes,args.refresh)
    except (OSError, ValueError, csv.Error) as err:
        parser.error(str(err))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    sys.exit(1 if result['errors'] else 0)
