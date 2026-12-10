"""Versioned local semantic resources. No network access or inferred business values."""
from __future__ import annotations
from contextlib import closing, contextmanager
import copy
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent
CATEGORIES = ('动作类', '方位类', '数值类', '界面类', '特定业务类')
STATES = ('草稿', '已启用', '已停用')


def canonical(value):
    return unicodedata.normalize('NFKC', str(value)).strip()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def resource(data):
    d = copy.deepcopy(data)
    d['name'] = canonical(d.get('name', ''))
    if not re.fullmatch(r'<[^<>\[\](){}|\s]+>', d['name']):
        raise ValueError('槽位名称应为 <方位>，不能包含空格或结构符号')
    if d.get('category') not in CATEGORIES or d.get('status') not in STATES:
        raise ValueError('请选择合法的槽位类别和状态')
    rows = d.get('rows', [])
    if not rows:
        raise ValueError('槽位至少需要一个候选词')
    seen = {}
    clean = []
    for row in rows:
        term = '' if row.get('term') is None else str(row['term']).strip()
        std = '' if row.get('standard') is None else str(row['standard']).strip()
        if not term or any(c in term for c in '<>[](){}|\n\r'):
            raise ValueError('候选词不能为空或包含句式结构符号')
        key = canonical(term)
        if key in seen:
            raise ValueError('候选词重复或标准值映射冲突：' + term)
        seen[key] = std
        clean.append(dict(row, term=term, standard=std,
                          standard_id='S_' + digest(std)[:20] if std else None))
    if d['status'] == '已启用' and any(not r['standard'] for r in clean):
        raise ValueError('启用前请补全全部候选词的标准值映射；可以先保存草稿')
    scope=d.get('scope_type','通用')
    if scope not in ('通用','功能类别','指定功能') or (scope!='通用' and not str(d.get('scope_value','')).strip()):
        raise ValueError('非通用槽位请填写明确的适用范围值')
    d['scope_type']=scope
    d['rows'] = clean
    for key in ('scope', 'description'):
        d[key] = str(d.get(key, '')).strip()
    return d


def migrate_database(database, backup):
    """Explicit additive migration; caller validates a copy before migrating the live local DB."""
    database, backup = Path(database).resolve(), Path(backup).resolve()
    if database == backup or backup.exists():
        raise ValueError('请使用新的、与数据库不同的备份路径')
    backup.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as source:
        with closing(sqlite3.connect(backup)) as target:
            source.backup(target)
    seed = json.loads((ROOT/'rules/slot_seed.json').read_text(encoding='utf-8'))['resources']
    with closing(sqlite3.connect(database)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        version = c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if not version or version[0] not in ('4.1.0', '4.2.0'):
            raise ValueError('请先使用现有程序将本地库升级到4.1.0')
        if version[0] == '4.2.0':
            return dict(migrated=False, backup=str(backup), resources=c.execute('SELECT COUNT(*) FROM slots').fetchone()[0])
        c.execute('CREATE TABLE slots(id TEXT PRIMARY KEY,name TEXT UNIQUE NOT NULL,payload TEXT NOT NULL,revision INTEGER NOT NULL)')
        c.execute('CREATE TABLE slot_versions(slot_id TEXT NOT NULL,revision INTEGER NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(slot_id,revision))')
        for incoming in seed:
            d = resource(incoming)
            d.update(id='SLOT_'+digest(d['name'])[:20], revision=1,
                     updated_at=datetime.now(timezone.utc).isoformat())
            payload = json.dumps(d, ensure_ascii=False)
            c.execute('INSERT INTO slots VALUES(?,?,?,?)', (d['id'], d['name'], payload, 1))
            c.execute('INSERT INTO slot_versions VALUES(?,?,?)', (d['id'], 1, payload))
        c.execute("UPDATE meta SET value='4.2.0' WHERE key='schema_version'")
    return dict(migrated=True, backup=str(backup), resources=len(seed))


class SlotLibrary:
    def __init__(self, database):
        self.path = Path(database)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=20)) as c, c:
            yield c

    def all(self):
        with self.connect() as c:
            return [json.loads(r[0]) for r in c.execute('SELECT payload FROM slots ORDER BY name')]

    def version(self, sid, revision):
        with self.connect() as c:
            row = c.execute('SELECT payload FROM slot_versions WHERE slot_id=? AND revision=?', (sid, revision)).fetchone()
        if not row:
            raise ValueError(f'槽位资源或固定版本不存在：资源ID={sid}，固定版本={revision}；请重新选择')
        return json.loads(row[0])

    def save(self, incoming, expected=None):
        d = resource(incoming)
        sid = d.get('id') or 'SLOT_'+digest(d['name'])[:20]
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            old = c.execute('SELECT name,revision FROM slots WHERE id=?', (sid,)).fetchone()
            if old and expected != old[1]:
                raise ValueError('槽位已更新，请刷新后再保存')
            if not old and expected is not None:
                raise ValueError('原槽位不存在')
            if old and old[0] != d['name']:
                raise ValueError('引用名不可直接更改，请创建新资源并显式替换引用')
            revision = old[1]+1 if old else 1
            d.update(id=sid, revision=revision, updated_at=datetime.now(timezone.utc).isoformat())
            payload = json.dumps(d, ensure_ascii=False)
            try:
                c.execute('INSERT INTO slots VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,revision=excluded.revision',
                          (sid, d['name'], payload, revision))
                c.execute('INSERT INTO slot_versions VALUES(?,?,?)', (sid, revision, payload))
            except sqlite3.IntegrityError:
                raise ValueError('同名槽位已存在，不能静默合并或覆盖') from None
        return d

    def references(self, sid):
        result = []
        with self.connect() as c:
            for table in ('features', 'templates'):
                for rid, payload in c.execute('SELECT id,payload FROM '+table):
                    d = json.loads(payload)
                    versions = [d] + d.get('history', [])
                    for index, version in enumerate(versions):
                        for binding in version.get('slot_bindings', []):
                            if binding.get('slot_id') == sid:
                                result.append(dict(kind=table, id=rid, name=d.get('feature_name', d.get('name', rid)),
                                                   history=index > 0, revision=binding['revision'], role=binding['role']))
        return result
