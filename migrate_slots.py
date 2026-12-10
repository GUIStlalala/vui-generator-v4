"""Explicit local migration: backup, verify a disposable copy, then optionally apply."""
from contextlib import closing
import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from slot_library import migrate_database

ROOT=Path(__file__).resolve().parent


def records(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as c:
        return {t:c.execute('SELECT * FROM '+t+' ORDER BY 1').fetchall() for t in ('templates','features')}


def verified_migration(path, apply=False):
    from local_preview import git
    if git('branch','--show-current').strip()!='dev-v5':
        raise ValueError('仅允许在dev-v5执行本地迁移')
    path=Path(path).resolve()
    if not path.is_relative_to(ROOT) or not path.is_file() or path.suffix!='.sqlite3':
        raise ValueError('仅支持仓库内明确存在的本地.sqlite3数据库')
    folder=ROOT/'.venv/b-backups'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    folder.mkdir(parents=True)
    backup=folder/'before.sqlite3'
    copy=folder/'validation-copy.sqlite3'
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as source:
        for target in (backup,copy):
            with closing(sqlite3.connect(target)) as c:source.backup(c)
    before=records(backup)
    checked=migrate_database(copy,folder/'copy-before.sqlite3')
    if records(copy)!=before:raise ValueError('副本迁移改变了旧配置或模板，原库未迁移')
    with closing(sqlite3.connect(copy)) as c:
        if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('副本完整性检查失败')
    report=dict(copy_verified=True,original_records_preserved=True,backup=str(backup),
                templates=len(before['templates']),features=len(before['features']),applied=False,
                resources=checked['resources'])
    if apply:
        current=records(path)
        if current!=before:raise ValueError('副本验证期间原库已有更新，请重新验证；原库未迁移')
        result=migrate_database(path,folder/'apply-before.sqlite3')
        if records(path)!=before:raise ValueError('迁移后旧数据比较失败，请停止使用并检查备份')
        report.update(applied=True,migrated=result['migrated'],database=str(path),schema_version='4.2.0')
    (folder/'migration-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description='备份并验证本地B01/B02槽位库迁移')
    p.add_argument('--database',default=str(ROOT/'data/local-preview.sqlite3'))
    p.add_argument('--apply',action='store_true',help='副本通过后迁移原本地库；默认仅验证副本')
    args=p.parse_args()
    print(json.dumps(verified_migration(args.database,args.apply),ensure_ascii=False,indent=2))
