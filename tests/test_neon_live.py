"""真实数据库测试；无凭证时明确跳过，不会将模拟当成Neon实测。
使用专用Neon测试分支的直连URL，每项在独立随机schema内写入并清理。
"""
import os,sys,json,uuid,tempfile,subprocess,concurrent.futures,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from postgres_store import PostgreSQLStore
from storage import SQLiteStore
from engine_bridge import generate,base,engine,preview_import,commit_import
from transfer import transfer

@unittest.skipUnless(os.environ.get('VUI_TEST_DATABASE_URL') and os.environ.get('VUI_TEST_ALLOW_WRITES')=='yes','未配置专用数据库测试凭证及写入确认：真实Neon测试未执行')
class NeonLive(unittest.TestCase):
    def setUp(self):
        self.original=os.environ['VUI_TEST_DATABASE_URL'];self.schema='vui_test_'+uuid.uuid4().hex
        with psycopg.connect(self.original,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        self.addCleanup(self.cleanup)
        self.url=make_conninfo(self.original,options='-c search_path='+self.schema)
        self.s=PostgreSQLStore(self.url)
        self.f=base.read_json(Path(__file__).resolve().parents[1]/'vendor/演示输入_仅模拟.json')[0]
        self.t=dict(name='模拟云端新模板',pattern='(请){{OBJECT}}{{ACTION}}',operation='REL_UP',parameter_type='通用',scope='通用',scope_value='',required_slots=[],note='模拟云端验证')
    def cleanup(self):
        with psycopg.connect(self.original,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
    def test_connection_seed_idempotent_and_desktop_parity(self):
        self.assertEqual(len(PostgreSQLStore(self.url).all()),20)
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(generate(self.f,self.s),engine.generate_feature(self.f,store_path=Path(td)/'json'))
    def test_template_lifecycle_and_restart_process_persistence(self):
        tid=self.s.add(self.t);self.s.set_status(tid,'已启用');self.s.save_feature(self.f)
        script='from postgres_store import PostgreSQLStore;from engine_bridge import generate;import os,json;s=PostgreSQLStore(os.environ["VUI_CHILD_DATABASE_URL"]);print(json.dumps(generate(s.features()[0],s)["summary"]["template_ids"]))'
        env=dict(os.environ,VUI_CHILD_DATABASE_URL=self.url)
        out=subprocess.check_output([sys.executable,'-B','-c',script],cwd=Path(__file__).resolve().parents[1],env=env,text=True)
        self.assertIn(tid,json.loads(out));self.s.set_status(tid,'已停用');self.assertNotIn(tid,generate(self.f,self.s)['summary']['template_ids'])
    def test_two_sessions_concurrent_writers_and_stale_edits(self):
        def add(i):return PostgreSQLStore(self.url).add({**self.t,'pattern':'(模拟'+str(i)+'){{OBJECT}}{{ACTION}}'})
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(add,range(4)))
        self.assertEqual(len(self.s.all()),24)
        t=self.s.all()[0];self.s.update(t['id'],{'name':'新版本'},t['revision'])
        with self.assertRaises(ValueError):self.s.update(t['id'],{'name':'过时版本'},t['revision'])
    def test_excel_import_and_atomic_rollback(self):
        preview=preview_import(Path(__file__).resolve().parents[1]/'样表/模板导入样表.xlsx',self.s)
        self.assertEqual(len(commit_import(preview,self.s)),2)
        with self.assertRaises(ValueError):self.s.add_many([self.t,self.t])
        self.assertEqual(len(self.s.all()),22)
    def test_sqlite_transfer_preserves_records(self):
        with tempfile.TemporaryDirectory() as td:
            local=SQLiteStore(Path(td)/'db');local.save_feature(self.f);tid=local.add(self.t)
            local.set_status(tid,'已停用');transfer(local,self.s)
            self.assertEqual(local.all(),self.s.all());self.assertEqual(len(self.s.features()),1)
