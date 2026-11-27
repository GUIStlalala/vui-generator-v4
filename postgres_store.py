"""Neon/PostgreSQL适配器；继承V4存储业务，仅适配SQL及事务。"""
import contextvars
import json
from pathlib import Path
import psycopg
from psycopg.conninfo import conninfo_to_dict
from storage import SQLiteStore
from engine_bridge import engine,base

LOCK_ID=410072
SCHEMA='''
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS templates(id TEXT PRIMARY KEY,ordinal INTEGER NOT NULL,payload TEXT NOT NULL,revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS features(id TEXT PRIMARY KEY,payload TEXT NOT NULL,revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS login_attempts(bucket TEXT PRIMARY KEY,failures INTEGER NOT NULL,blocked_until DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS access_events(id TEXT PRIMARY KEY,event_at DOUBLE PRECISION NOT NULL,result TEXT NOT NULL);
'''

class PostgreSQLStore(SQLiteStore):
    def __init__(self,url):
        self.url=url
        self._active=contextvars.ContextVar('pg_transaction_'+str(id(self)),default=None)
        try:params=conninfo_to_dict(url)
        except psycopg.Error:raise ValueError('DATABASE_URL格式不正确，请使用Neon提供的连接串') from None
        if params.get('sslmode') not in ('require','verify-ca','verify-full'):
            raise ValueError('PostgreSQL连接必须显式开启sslmode=require或证书验证')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            for ddl in SCHEMA.split(';'):
                if ddl.strip():c.execute(ddl)
            row=c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if row and row[0] not in ('4.0.0','4.1.0'):raise ValueError('数据库版本不受支持')
            if not row:
                for i,t in enumerate(base.read_json(Path(__file__).parent/'vendor/seed_templates.json')['templates']):
                    errors=engine.template_errors(t)
                    if errors:raise ValueError('种子模板校验失败')
                    c.execute('INSERT INTO templates VALUES(?,?,?,?)',(t['id'],i,json.dumps(t,ensure_ascii=False),t['revision']))
                c.execute("INSERT INTO meta VALUES('schema_version','4.1.0')")
            elif row[0]=='4.0.0':c.execute("UPDATE meta SET value='4.1.0' WHERE key='schema_version'")

    def connect(self):
        try:
            # 不使用session锁或session预处理语句，兼容Neon事务池。
            return PGConnection(psycopg.connect(self.url,autocommit=True,connect_timeout=15,prepare_threshold=None))
        except psycopg.Error:
            raise ValueError('PostgreSQL连接失败，请检查Neon状态、连接串及网络；未写入本地回退库') from None

    def features(self):
        with self.connect() as c:
            return [dict(json.loads(r[0]),_revision=r[1]) for r in c.execute('SELECT payload,revision FROM features ORDER BY id')]

    def backup(self,destination):
        raise ValueError('PostgreSQL请使用Neon备份/分支或pg_dump；SQLite备份命令不适用')

class PGConnection:
    def __init__(self,c):self.c=c
    def __enter__(self):return self
    def execute(self,sql,params=None):
        if sql.strip().upper()=='BEGIN IMMEDIATE':
            self.c.execute('BEGIN')
            self.c.execute("SET LOCAL statement_timeout='30s'")
            self.c.execute("SET LOCAL lock_timeout='20s'")
            # 所有写事务（含登录限流和初始化）共用事务级锁，跨进程有效。
            return self.c.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK_ID,))
        return self.c.execute(sql.replace('?','%s'),params)
    def __exit__(self,typ,value,tb):
        try:
            if typ:self.c.rollback()
            else:self.c.commit()
        except psycopg.Error:
            raise ValueError('数据库事务失败，请刷新后重试') from None
        finally:self.c.close()
        if typ and issubclass(typ,psycopg.Error):
            raise ValueError('数据库操作失败，请检查连接及数据库权限后重试') from None
