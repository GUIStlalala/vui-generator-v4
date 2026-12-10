"""SQLite事务适配器，复用V3.1模板校验、去重、版本及状态流转。"""
import contextvars
from contextlib import closing
import copy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid
from config import setting
from engine_bridge import engine,base

ROOT=Path(__file__).resolve().parent

def database_path():
    path=setting('VUI_DB_PATH')
    if setting('VUI_ENV')=='production':
        if not path or not Path(path).is_absolute():raise ValueError('生产环境必须指定持久磁盘上的绝对路径 VUI_DB_PATH')
        if setting('VUI_PERSISTENT_STORAGE_CONFIRMED')!='yes':
            raise ValueError('请先挂载持久磁盘并设置 VUI_PERSISTENT_STORAGE_CONFIRMED=yes')
    return Path(path) if path else ROOT/'data/vui.sqlite3'

class SQLiteStore(engine.TemplateStore):
    def __init__(self,path=None):
        self.path=Path(path or database_path());self.path.parent.mkdir(parents=True,exist_ok=True)
        self._active=contextvars.ContextVar('sqlite_transaction_'+str(id(self)),default=None)
        with self.connect() as c:
            c.execute('PRAGMA journal_mode=WAL')
            c.executescript('''
              CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS templates(id TEXT PRIMARY KEY,ordinal INTEGER NOT NULL,payload TEXT NOT NULL,revision INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS features(id TEXT PRIMARY KEY,payload TEXT NOT NULL,revision INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS login_attempts(bucket TEXT PRIMARY KEY, failures INTEGER NOT NULL, blocked_until REAL NOT NULL);
              CREATE TABLE IF NOT EXISTS access_events(id TEXT PRIMARY KEY,event_at REAL NOT NULL,result TEXT NOT NULL);
            ''')
            c.execute('BEGIN IMMEDIATE')
            version=c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if version and version[0] not in ('4.0.0','4.1.0','4.2.0'):raise ValueError('不支持的数据库版本，请先备份再迁移')
            if not version:
                seed=base.read_json(ROOT/'vendor/seed_templates.json')['templates']
                for i,t in enumerate(seed):
                    errors=engine.template_errors(t)
                    if errors:raise ValueError('初始化模板错误：'+'；'.join(errors))
                    c.execute('INSERT INTO templates VALUES(?,?,?,?)',(t['id'],i,json.dumps(t,ensure_ascii=False),t['revision']))
                c.execute("INSERT INTO meta VALUES('schema_version','4.1.0')")
            elif version[0]=='4.0.0':c.execute("UPDATE meta SET value='4.1.0' WHERE key='schema_version'")

    def slot_library(self):
        # PostgreSQL uses a separate schema and is not migrated by local B-module work.
        if hasattr(self,'url'):return None
        with self.connect() as c:
            row=c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if not row or row[0]!='4.2.0':return None
        from slot_library import SlotLibrary
        return SlotLibrary(self.path)

    def connect(self):
        c=sqlite3.connect(self.path,timeout=20,isolation_level=None)
        c.execute('PRAGMA busy_timeout=20000');c.execute('PRAGMA synchronous=FULL')
        # sqlite3连接上下文仅提交不关闭，调用方通过包装上下文显式关闭。
        return Connection(c)

    def all(self,operation='',status=''):
        def read(c):
            items=[json.loads(r[0]) for r in c.execute('SELECT payload FROM templates ORDER BY ordinal')]
            return [t for t in items if (not operation or t['operation']==operation) and (not status or t['status']==status)]
        active=self._active.get()
        if active is not None:return read(active)
        with self.connect() as c:return read(c)

    def _write(self,items):
        c=self._active.get()
        if c is None:raise RuntimeError('写入模板必须在事务内')
        for i,t in enumerate(items):
            c.execute('INSERT INTO templates VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET ordinal=excluded.ordinal,payload=excluded.payload,revision=excluded.revision',
                (t['id'],i,json.dumps(t,ensure_ascii=False),t['revision']))

    def mutate(self,method,*args,**kwargs):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE');token=self._active.set(c)
            try:return method(self,*args,**kwargs)
            finally:self._active.reset(token)

    def validate(self,t,items=None,exclude=None):
        errors=super().validate(t,items,exclude)
        library=self.slot_library()
        for b in t.get('slot_bindings',[]):
            try:
                if library is None:raise ValueError('当前库不支持通用槽位引用')
                d=library.version(b['slot_id'],b['revision'])
                if d['status']!='已启用':raise ValueError('模板引用的固定版本尚未启用')
                token=b.get('token',d['name'])
                if token not in t['pattern']:raise ValueError('绑定槽位未出现在模板中：'+token)
                if b.get('role','').startswith('ACTION:') and b['role'][7:]!=t['operation']:
                    raise ValueError('动作槽位引用与模板操作不一致')
            except (ValueError,KeyError,TypeError) as exc:errors.append(str(exc))
        return list(dict.fromkeys(errors))

    def add_many(self,templates):
        return self.mutate(engine.TemplateStore.add_many,templates)

    def update(self,tid,changes,expected_revision=None):
        if expected_revision is None:raise ValueError('编辑必须提供读取时版本，请刷新后重试')
        return self.mutate(engine.TemplateStore.update,tid,changes,expected_revision)

    def set_status(self,tid,status,expected_revision=None):
        def change(s):
            old=s.get(tid)
            if expected_revision is not None and old['revision']!=expected_revision:
                raise ValueError('模板已由其他体验者修改，请刷新后重试')
            if status=='已启用':
                errors=s.validate(old,exclude=tid)
                if errors:raise ValueError('；'.join(errors))
            return engine.TemplateStore.set_status(s,tid,status)
        return self.mutate(change)

    def features(self):
        with self.connect() as c:
            return [dict(json.loads(r[0]),_revision=r[1]) for r in c.execute('SELECT payload,revision FROM features ORDER BY rowid')]

    def save_feature(self,feature,expected_revision=None):
        errors=engine.feature_errors(feature,engine.load_rules(),templates=self.all(),library=self.slot_library())
        if errors:raise ValueError('；'.join(errors))
        f=copy.deepcopy(feature);f.pop('_revision',None)
        fid=base.feature_fingerprint(f);f['feature_id']=fid
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            old=c.execute('SELECT revision FROM features WHERE id=?',(fid,)).fetchone()
            if old and expected_revision!=old[0]:raise ValueError('功能配置已存在或已更新，请先加载最新配置再保存')
            if not old and expected_revision is not None:raise ValueError('原功能身份字段已更改，请作为新配置保存')
            rev=old[0]+1 if old else 1
            c.execute('INSERT INTO features VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,revision=excluded.revision',
                (fid,json.dumps(f,ensure_ascii=False),rev))
        return fid,rev

    def delete_feature(self,fid,revision):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('DELETE FROM features WHERE id=? AND revision=?',(fid,revision)).rowcount!=1:
                raise ValueError('配置已改变，请重新加载后删除')

    def record_access(self,c,result):
        c.execute('INSERT INTO access_events VALUES(?,?,?)',(uuid.uuid4().hex,time.time(),result))

    def access_records(self):
        with self.connect() as c:
            return list(c.execute('SELECT event_at,result FROM access_events ORDER BY event_at'))

    def backup(self,destination):
        destination=Path(destination)
        if destination.resolve()==self.path.resolve():raise ValueError('备份路径不能等于数据库路径')
        with self.connect() as c,closing(sqlite3.connect(destination)) as out:c.backup(out)

class Connection:
    def __init__(self,c):self.c=c
    def __enter__(self):return self.c
    def __exit__(self,typ,value,tb):
        try:
            if self.c.in_transaction:self.c.rollback() if typ else self.c.commit()
        finally:self.c.close()
