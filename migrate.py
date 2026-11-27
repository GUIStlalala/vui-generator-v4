"""初始化SQLite、可选迁移本地V3.1配置、在线备份；不读取原始72条语义单。"""
import argparse
import json
from pathlib import Path
from engine_bridge import engine
from storage import SQLiteStore
from config import create_store

def migrate(source,store):
    source=Path(source)
    templates=json.loads((source/'V3.1_统一模板库.json').read_text(encoding='utf8'))['templates']
    features=json.loads((source/'用户新增功能配置.json').read_text(encoding='utf8'))
    ids=[t['id'] for t in templates]
    if len(ids)!=len(set(ids)):raise ValueError('迁移源模板ID重复')
    for t in templates:
        errors=engine.template_errors(t)
        if t.get('status') not in engine.STATES:errors.append('模板状态不合法')
        if errors:raise ValueError('；'.join(errors))
    for f in features:
        errors=engine.feature_errors(f,engine.load_rules())
        if errors:raise ValueError('；'.join(errors))
    with store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute("SELECT 1 FROM meta WHERE key='migration_complete'").fetchone():raise ValueError('已迁移过，不重复覆盖')
        if c.execute('SELECT COUNT(*) FROM features').fetchone()[0] or any(t['source']!='V3.0内置迁移' or t['revision']!=1 for t in store.all()):
            raise ValueError('目标库已有用户数据，请使用新空库迁移')
        c.execute('DELETE FROM templates')
        for i,t in enumerate(templates):
            c.execute('INSERT INTO templates VALUES(?,?,?,?)',(t['id'],i,json.dumps(t,ensure_ascii=False),t['revision']))
        from engine_bridge import base
        for f in features:
            fid=base.feature_fingerprint(f);f=dict(f,feature_id=fid)
            c.execute('INSERT INTO features VALUES(?,?,?)',(fid,json.dumps(f,ensure_ascii=False),1))
        c.execute("INSERT INTO meta VALUES('migration_complete','yes')")
    return len(templates),len(features)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--database');p.add_argument('--from-v31');p.add_argument('--from-sqlite');p.add_argument('--backup');args=p.parse_args()
    store=SQLiteStore(args.database) if args.database else create_store()
    if args.from_sqlite:
        from transfer import transfer
        # 在备份副本上执行：SQLiteStore会为旧库补充4.1表。
        print('迁移数量：',transfer(SQLiteStore(args.from_sqlite),store))
    if args.from_v31:print('迁移模板/功能数量：',migrate(args.from_v31,store))
    if args.backup:store.backup(args.backup);print('备份已完成')
    print('数据库初始化成功，模板数量：',len(store.all()))
