"""V4 SQLite到PostgreSQL的一次性全量迁移；目标须为未使用的新库。"""
import json
from engine_bridge import engine

def transfer(source,target):
    # 一致性读取源；源连接支持SQLite backup/schema兼容4.0。
    with source.connect() as c:
        version=c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if version and version[0]=='4.2.0':raise ValueError('本地B模块库包含槽位版本，当前转库命令不支持；未迁移或覆盖目标数据')
        c.execute('BEGIN')
        data={table:list(c.execute('SELECT * FROM '+table)) for table in ('templates','features','login_attempts','access_events')}
    for row in data['templates']:
        t=json.loads(row[2])
        if engine.template_errors(t) or t['status'] not in engine.STATES:raise ValueError('源模板校验失败')
    for row in data['features']:
        if engine.feature_errors(json.loads(row[1]),engine.load_rules()):raise ValueError('源功能校验失败')
    with target.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute("SELECT 1 FROM meta WHERE key='sqlite_migration'").fetchone():raise ValueError('已迁移，拒绝重复覆盖')
        if c.execute('SELECT COUNT(*) FROM features').fetchone()[0] or c.execute('SELECT COUNT(*) FROM login_attempts').fetchone()[0] or c.execute('SELECT COUNT(*) FROM access_events').fetchone()[0]:
            raise ValueError('目标库已有用户记录，请使用新库迁移')
        rows=list(c.execute('SELECT payload FROM templates'))
        if len(rows)!=20 or any(json.loads(r[0])['revision']!=1 for r in rows):raise ValueError('目标模板已修改，拒绝覆盖')
        for table in data:c.execute('DELETE FROM '+table)
        widths={'templates':4,'features':3,'login_attempts':3,'access_events':3}
        for table,rows in data.items():
            for row in rows:c.execute('INSERT INTO '+table+' VALUES('+','.join('?' for _ in range(widths[table]))+')',row)
        c.execute("INSERT INTO meta VALUES('sqlite_migration','complete')")
    return {table:len(rows) for table,rows in data.items()}
