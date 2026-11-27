import os
from pathlib import Path
import secrets
import tempfile
import unittest
import sys
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from storage import SQLiteStore

ROOT=Path(__file__).resolve().parents[1]

def button(at,label):return next(w for w in at.button if w.label==label)
def select(at,label):return next(w for w in at.selectbox if w.label==label)
def radio(at,key):return next(w for w in at.radio if w.key==key)

class WebAcceptance(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'db.sqlite3';self.code=secrets.token_urlsafe(18)
        p=patch.dict(os.environ,{'VUI_ACCESS_CODE':self.code,'VUI_DB_PATH':str(self.path),'VUI_ENV':'test'})
        p.start();self.addCleanup(p.stop)

    def visitor(self):
        at=AppTest.from_file(str(ROOT/'app.py'),default_timeout=20).run()
        self.assertFalse(at.exception)
        at.text_input(key='access_input').set_value(self.code);button(at,'进入工具').click().run()
        self.assertFalse(at.exception);return at

    def page(self,at,name):radio(at,'page').set_value(name).run();self.assertFalse(at.exception)

    def test_auth_no_business_before_login_and_logout(self):
        at=AppTest.from_file(str(ROOT/'app.py')).run()
        self.assertEqual([i.label for i in at.text_input],['访问码']);self.assertFalse(at.dataframe)
        at.text_input[0].set_value('invalid');button(at,'进入工具').click().run();self.assertTrue(at.error)
        at.text_input[0].set_value(self.code);button(at,'进入工具').click().run()
        self.assertTrue(at.text_input(key='f_name').value)
        button(at,'退出访问').click().run();self.assertEqual([i.label for i in at.text_input],['访问码'])

    def test_T01_T02_T10_generate_save_result_and_download(self):
        at=self.visitor();at.text_input(key='f_name').set_value('网页新功能（模拟）')
        button(at,'保存功能配置').click().run();self.assertFalse(at.error)
        self.assertEqual(SQLiteStore(self.path).features()[0]['feature_name'],'网页新功能（模拟）')
        button(at,'生成全部适用句式').click().run();self.assertFalse(at.exception)
        self.page(at,'生成结果展示');r=at.session_state['generation']['result']
        self.assertEqual(r['summary']['generated'],8)
        self.assertTrue(all(row['template_id'] for row in r['results']))
        self.assertEqual(len(at.get('download_button')),2);self.assertTrue(at.code)
        self.page(at,'新增功能并生成');self.assertEqual(at.text_input(key='f_name').value,'网页新功能（模拟）')

    def test_dynamic_required_and_specific_errors(self):
        at=self.visitor();at.checkbox(key='op_ABS_SET').uncheck().run()
        self.assertFalse(any(w.key=='f_value_slot' for w in at.text_input))
        at.checkbox(key='op_DELTA_UP').check().run()
        self.assertIn(':red[*]',at.text_input(key='f_delta_slot').label)
        at.text_input(key='f_delta_terms').set_value('');button(at,'生成全部适用句式').click().run()
        self.assertTrue(any('变化量' in x.value for x in at.error))

    def test_T03_T04_manual_add_preview_status(self):
        at=self.visitor();self.page(at,'句式模板管理');self.assertTrue(at.dataframe)
        radio(at,'template_mode').set_value('手动新增').run()
        at.text_input(key='new_name').set_value('网页模拟模板')
        at.text_area(key='new_pattern').set_value('(请){{OBJECT}}{{ACTION}}')
        button(at,'校验并新增为待审核').click().run();self.assertFalse(at.exception)
        t=next(t for t in SQLiteStore(self.path).all() if t['name']=='网页模拟模板')
        self.assertEqual(t['status'],'待审核')
        radio(at,'template_mode').set_value('Excel批量导入').run()
        self.assertTrue(at.get('file_uploader'));self.assertTrue(at.get('download_button'))

    def test_T05_T06_T08_template_enable_new_generation_disable(self):
        at=self.visitor();store=SQLiteStore(self.path)
        tid=store.add(dict(name='模拟联动',pattern='(请){{OBJECT}}{{ACTION}}',operation='REL_UP',parameter_type='档位',scope='通用',scope_value='',required_slots=[],note='模拟'))
        self.page(at,'句式模板管理');select(at,'选择模板').set_value(tid).run()
        at.selectbox(key='target_state_'+tid).set_value('已启用').run()
        at.checkbox(key='review_'+tid).check().run();button(at,'更新模板状态').click().run()
        self.assertEqual(store.get(tid)['status'],'已启用')
        self.page(at,'新增功能并生成');at.text_input(key='f_object').set_value('模拟新照明灯');button(at,'生成全部适用句式').click().run()
        self.assertIn(tid,at.session_state['generation']['result']['summary']['template_ids'])
        self.page(at,'句式模板管理');select(at,'选择模板').set_value(tid).run()
        at.selectbox(key='target_state_'+tid).set_value('已停用').run();button(at,'更新模板状态').click().run()
        self.page(at,'新增功能并生成');button(at,'生成全部适用句式').click().run()
        self.assertNotIn(tid,at.session_state['generation']['result']['summary']['template_ids'])

    def test_T11_two_web_sessions_share_db_isolate_drafts(self):
        a=self.visitor();b=self.visitor()
        a.text_input(key='f_name').set_value('体验者甲（模拟）');button(a,'保存功能配置').click().run()
        b.text_input(key='f_name').set_value('体验者乙（模拟）');button(b,'保存功能配置').click().run()
        self.assertEqual(len(SQLiteStore(self.path).features()),2)
        button(a,'生成全部适用句式').click().run();button(b,'生成全部适用句式').click().run()
        self.assertEqual(a.session_state['generation']['feature']['feature_name'],'体验者甲（模拟）')
        self.assertEqual(b.session_state['generation']['feature']['feature_name'],'体验者乙（模拟）')

    def test_T11_stale_web_status_does_not_overwrite(self):
        a=self.visitor();self.page(a,'句式模板管理')
        store=SQLiteStore(self.path);tid=store.all()[0]['id']
        old=store.get(tid);store.update(tid,{'name':'其他体验者的新编辑'},old['revision'])
        a.selectbox(key='target_state_'+tid).set_value('已停用').run()
        button(a,'更新模板状态').click().run()
        self.assertTrue(any('其他体验者' in x.value for x in a.error))
        self.assertEqual(store.get(tid)['status'],'待审核')

if __name__=='__main__':unittest.main(verbosity=2)
