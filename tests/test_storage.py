import concurrent.futures
import copy
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from openpyxl import load_workbook
from engine_bridge import engine,base,generate,preview_import,commit_import,diagnostics
from storage import SQLiteStore,database_path
from security import authenticate,code_tag
from exports import csv_bytes,excel_bytes
from migrate import migrate

ROOT=Path(__file__).resolve().parents[1]

class StorageAcceptance(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'data.sqlite3';self.store=SQLiteStore(self.path)
        self.f=base.read_json(ROOT/'vendor/演示输入_仅模拟.json')[0]
        self.f.update(parameter_type='档位',feature_category='座椅')
        self.t=dict(name='模拟新模板',pattern='(请){{LOCATION}}{{OBJECT}}{{ATTRIBUTE}}{{ACTION}}[一点]',operation='REL_UP',
            parameter_type='档位',scope='功能类别',scope_value='座椅',required_slots=['LOCATION'],note='模拟测试')

    def test_T01_feature_save_reload_and_conflict(self):
        fid,rev=self.store.save_feature(self.f)
        saved=SQLiteStore(self.path).features()[0]
        self.assertEqual(saved['feature_name'],self.f['feature_name'])
        self.assertEqual(saved['parameter_type'],'档位')
        with self.assertRaisesRegex(ValueError,'已存在'):self.store.save_feature(self.f)
        self.assertEqual(self.store.save_feature(self.f,rev),(fid,2))
        with self.assertRaises(ValueError):self.store.delete_feature(fid,rev)

    def test_T02_web_engine_exactly_equal_json_desktop_route(self):
        for f in base.read_json(ROOT/'vendor/演示输入_仅模拟.json'):
            expected=engine.generate_feature(f,store_path=Path(self.temp.name)/'v31.json')
            self.assertEqual(generate(f,self.store),expected)

    def test_T03_template_fields_filters_history(self):
        rows=self.store.all();self.assertEqual(len(rows),20)
        self.assertTrue(all(k in rows[0] for k in ('id','name','pattern','operation','parameter_type','scope','required_slots','status')))
        self.assertEqual(len(self.store.all('REL_UP','已启用')),3)

    def test_T04_T05_T06_T08_template_lifecycle_linkage(self):
        tid=self.store.add(self.t);self.assertEqual(self.store.get(tid)['status'],'待审核')
        f={**self.f,'feature_name':'座椅通风（模拟新功能）','object_text':'座椅通风'}
        ids=lambda:generate(f,self.store)['summary']['template_ids']
        self.assertNotIn(tid,ids());self.store.set_status(tid,'已启用',1);self.assertIn(tid,ids())
        self.store.set_status(tid,'已停用',2);self.assertNotIn(tid,ids())
        self.assertEqual(len(self.store.get(tid)['history']),2)

    def test_T07_excel_preview_commit_duplicate_and_atomicity(self):
        rows=preview_import(ROOT/'样表/模板导入样表.xlsx',self.store)
        self.assertEqual(len(rows),2);self.assertFalse(any(r['errors'] for r in rows))
        self.assertEqual(len(self.store.all()),20)
        ids=commit_import(rows,self.store);self.assertEqual(len(ids),2)
        self.assertTrue(all(self.store.get(t)['status']=='待审核' for t in ids))
        with self.assertRaisesRegex(ValueError,'重复'):commit_import(rows,self.store)
        self.assertEqual(len(self.store.all()),22)
        # 同一批前面合法、后面重复时整批回滚。
        new={**self.t,'name':'同批测试'}
        with self.assertRaises(ValueError):self.store.add_many([new,new])
        self.assertEqual(len(self.store.all()),22)

    def test_T09_new_process_persistence_and_enabled_read(self):
        tid=self.store.add(self.t);self.store.set_status(tid,'已启用');self.store.save_feature(self.f)
        code='import sys,json;from storage import SQLiteStore;from engine_bridge import generate;s=SQLiteStore(sys.argv[1]);f=s.features()[0];print(json.dumps(generate(f,s)["summary"]["template_ids"]))'
        for status,present in [('已启用',True),('已停用',False)]:
            self.store.set_status(tid,status)
            out=subprocess.check_output([sys.executable,'-B','-c',code,str(self.path)],cwd=ROOT,text=True,encoding='utf8')
            self.assertEqual(tid in json.loads(out),present)

    def test_T10_export_trace_xlsx_and_formula_text(self):
        tid=self.store.add(self.t);self.store.set_status(tid,'已启用');r=generate(self.f,self.store)
        self.assertIn(tid,csv_bytes(r).decode('utf-8-sig'))
        wb=load_workbook(io.BytesIO(excel_bytes(r,self.f)))
        self.assertEqual(wb['候选句式'].max_row,len(r['results'])+1)
        self.assertIn(tid,[row[3].value for row in wb['候选句式'].iter_rows(min_row=2)])
        danger=copy.deepcopy(r);danger['results'][0]['vui_sentence']='=1+1'
        wb=load_workbook(io.BytesIO(excel_bytes(danger,self.f)),data_only=False)
        self.assertEqual(wb['候选句式']['F2'].data_type,'s')
        self.assertIn("'=1+1",csv_bytes(danger).decode('utf-8-sig'))

    def test_T11_two_writers_no_lost_templates(self):
        def add(i):return SQLiteStore(self.path).add({**self.t,'name':'模拟'+str(i),'pattern':'(模拟'+str(i)+'){{LOCATION}}{{OBJECT}}{{ACTION}}'})
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:ids=list(pool.map(add,range(8)))
        self.assertEqual(len(set(ids)),8);self.assertEqual(len(self.store.all()),28)

    def test_T11_stale_template_edits_and_status_rejected(self):
        tid=self.store.add(self.t);a=SQLiteStore(self.path);b=SQLiteStore(self.path)
        old=a.get(tid);b.update(tid,{'name':'其他体验者已编辑'},old['revision'])
        with self.assertRaisesRegex(ValueError,'已变更'):a.update(tid,{'name':'过时编辑'},old['revision'])
        with self.assertRaisesRegex(ValueError,'其他体验者'):a.set_status(tid,'已启用',old['revision'])
        self.assertEqual(b.get(tid)['name'],'其他体验者已编辑')

    def test_conditions_and_no_fallback(self):
        tid=self.store.add(self.t);self.store.set_status(tid,'已启用')
        for change in [{'parameter_type':'温度'},{'feature_category':'空调'},{'with_location':False},{'operations':['REL_DOWN']}]:
            f={**self.f,**change};self.assertNotIn(tid,generate(f,self.store)['summary']['template_ids'])
            self.assertFalse(next(row for row in diagnostics(f,self.store.all()) if row['模板ID']==tid)['匹配'])
        for t in self.store.all('REL_UP'):self.store.set_status(t['id'],'已停用')
        r=generate({**self.f,'operations':['REL_UP']},self.store)
        self.assertFalse(r['results']);self.assertEqual(r['summary']['unmatched_operations'],['REL_UP'])

    def test_bad_template_and_edit_requeue(self):
        with self.assertRaises(ValueError):self.store.add({**self.t,'pattern':'(把|){{OBJECT}}'})
        with self.assertRaises(ValueError):self.store.add({**self.t,'pattern':'${对象}'})
        tid=self.store.add(self.t);self.store.set_status(tid,'已启用')
        self.store.update(tid,{'name':'编辑后'},2)
        self.assertEqual(self.store.get(tid)['status'],'待审核')
        self.assertEqual(self.store.get(tid)['history'][-1]['status'],'已启用')

    def test_auth_fail_closed_rotation_and_throttle(self):
        password=secrets.token_urlsafe(18)
        with patch.dict(os.environ,{'VUI_ACCESS_CODE':password}):
            self.assertTrue(authenticate(password,self.store)[0]);tag=code_tag()
            for i in range(5):self.assertFalse(authenticate('wrong',self.store)[0])
            self.assertFalse(authenticate(password,self.store)[0])
        with patch.dict(os.environ,{'VUI_ACCESS_CODE':password+'rotated'}):self.assertNotEqual(tag,code_tag())
        with patch.dict(os.environ,{'VUI_ACCESS_CODE':''}):
            with self.assertRaises(ValueError):authenticate('',self.store)

    def test_production_persistent_config_required(self):
        with patch.dict(os.environ,{'VUI_ENV':'production','VUI_DB_PATH':'','VUI_PERSISTENT_STORAGE_CONFIRMED':''}):
            with self.assertRaises(ValueError):database_path()
        with patch.dict(os.environ,{'VUI_ENV':'production','VUI_DB_PATH':str(self.path.resolve()),'VUI_PERSISTENT_STORAGE_CONFIRMED':'yes'}):self.assertEqual(database_path(),self.path)

    def test_migrate_existing_v31_and_backup(self):
        source=Path(self.temp.name)/'source';source.mkdir()
        items=self.store.all();items[0]['status']='已停用'
        (source/'V3.1_统一模板库.json').write_text(json.dumps({'templates':items}),encoding='utf8')
        (source/'用户新增功能配置.json').write_text(json.dumps([self.f]),encoding='utf8')
        self.assertEqual(migrate(source,self.store),(20,1));self.assertEqual(self.store.all()[0]['status'],'已停用')
        with self.assertRaises(ValueError):migrate(source,self.store)
        dest=Path(self.temp.name)/'backup.sqlite3';self.store.backup(dest)
        self.assertEqual(SQLiteStore(dest).features()[0]['feature_name'],self.f['feature_name'])

if __name__=='__main__':unittest.main(verbosity=2)
