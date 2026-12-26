"""Validate a standalone skill, without access to project files."""
import csv
import json
from pathlib import Path
import re
from urllib.parse import unquote

root = Path(__file__).resolve().parents[1]
ref = root/'references'
def require(ok, msg):
    if not ok:
        raise ValueError(msg)
def local(base, name):
    file = (base/name).resolve()
    require(file.is_relative_to(root) and file.is_file() and file.stat().st_size, str(file))
    return file

def main():
    for path in root.rglob('*.json'):
        json.loads(path.read_text(encoding='utf8'))
    for path in root.rglob('*.csv'):
        with path.open(encoding='utf-8-sig',newline='') as stream:
            it=csv.reader(stream)
            cols=len(next(it))
            for line, row in enumerate(it,2):
                require(len(row)==cols, f'{path}:{line}')
    seen=set()
    todo=[root/'SKILL.md']
    links=0
    while todo:
        path=todo.pop()
        if path in seen:
            continue
        seen.add(path)
        for raw in re.findall(r'\]\(([^)]+)\)',path.read_text(encoding='utf8')):
            if raw.startswith(('https://','http://','#')):
                continue
            links+=1
            other=local(path.parent,unquote(raw.split('#')[0].strip('<>')))
            if other.suffix=='.md':
                todo.append(other)
    orphan=set(ref.rglob('*.md'))-seen
    require(not orphan, f'Недостижимые разделы {orphan}')
    print(f'OK · {len(seen)} разделов · {links} ссылок')

if __name__ == '__main__':
    main()
