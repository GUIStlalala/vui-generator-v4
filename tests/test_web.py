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

def button(at,label):
    if label=='生成全部适用句式':label='生成全部通用句式'
    return next(w for w in at.button if w.label==label)
def select(at,label):return next(w for w in at.selectbox if w.label==label)
def radio(at,key):return next(w for w in at.radio if w.key==key)

class WebAcceptance(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'db.sqlite3';self.code=secrets.token_urlsafe(18)
        p=patch.dict(os.environ,{'VUI_ACCESS_CODE':self.code,'VUI_DB_PATH':str(self.path),'VUI_ENV':'test','VUI_STORAGE':'sqlite'})
        p.start();self.addCleanup(p.stop)

    def visitor(self,load_sample=True):
        at=AppTest.from_file(str(ROOT/'app.py'),default_timeout=20).run()
        self.assertFalse(at.exception)
        at.text_input(key='access_input').set_value(self.code);button(at,'进入工具').click().run()
        self.assertFalse(at.exception)
        if load_sample:button(at,'加载模拟示例').click().run()
        self.assertFalse(at.exception);return at

    def page(self,at,name):radio(at,'page').set_value(name).run();self.assertFalse(at.exception)

    def test_auth_no_business_before_login_and_logout(self):
        at=AppTest.from_file(str(ROOT/'app.py')).run()
        self.assertEqual([i.label for i in at.text_input],['访问码']);self.assertFalse(at.dataframe)
        at.text_input[0].set_value('invalid');button(at,'进入工具').click().run();self.assertTrue(at.error)
        at.text_input[0].set_value(self.code);button(at,'进入工具').click().run()
        self.assertEqual(at.text_input(key='f_name').value,'')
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


    def test_UX01_UX02_clear_confirm_cancel_and_data_safety(self):
        import copy
        at=self.visitor()
        button(at,'保存功能配置').click().run()
        button(at,'生成全部适用句式').click().run()
        result=copy.deepcopy(at.session_state['generation'])
        store=SQLiteStore(self.path)
        saved=store.features();templates=store.all()
        at.text_input(key='f_name').set_value('尚未保存的新输入')
        at.checkbox(key='op_DELTA_UP').check().run()
        button(at,'清空配置').click().run()
        self.assertTrue(at.warning)
        self.assertEqual(at.text_input(key='f_name').value,'尚未保存的新输入')
        button(at,'继续编辑').click().run()
        self.assertFalse(any(w.label=='确认清空' for w in at.button))
        self.assertEqual(at.text_input(key='f_name').value,'尚未保存的新输入')
        button(at,'清空配置').click().run()
        button(at,'确认清空').click().run()
        self.assertFalse(at.exception)
        for key in ('f_name','f_object','f_category','f_note'):
            self.assertEqual(at.text_input(key=key).value,'')
        self.assertIsNone(at.selectbox(key='f_parameter').value)
        self.assertIsNone(at.selectbox(key='f_profile').value)
        self.assertFalse(any(w.value for w in at.checkbox if w.key and w.key.startswith(('op_','f_'))))
        for key in ('location_slot','location_terms','value_slot','value_terms','delta_slot','delta_terms','up','down'):
            self.assertEqual(at.session_state['_draft_widget_values']['f_'+key],'')
        self.assertIsNone(at.session_state['loaded_feature_id'])
        self.assertIsNone(at.session_state['loaded_feature_revision'])
        self.assertEqual(at.session_state['generation'],result)
        self.assertEqual(store.features(),saved);self.assertEqual(store.all(),templates)
        self.page(at,'生成结果展示')
        self.assertEqual(at.session_state['generation'],result)
        self.page(at,'新增功能并生成')
        self.assertEqual(at.text_input(key='f_name').value,'')
        at.radio(key='sb_LOCATION_source').set_value('自定义').run()
        at.checkbox(key='op_ABS_SET').check().run()
        at.checkbox(key='op_DELTA_UP').check().run()
        at.checkbox(key='op_REL_UP').check().run()
        for key in ('location_slot','location_terms','value_slot','value_terms','delta_slot','delta_terms','up'):
            self.assertEqual(at.text_input(key='sb_ACTION:REL_UP_words' if key=='up' else 'f_'+key).value,'')
            self.assertTrue(at.text_input(key='sb_ACTION:REL_UP_words' if key=='up' else 'f_'+key).placeholder)

    def test_UX03_UX04_UX05_initial_layout_and_placeholders(self):
        at=self.visitor(load_sample=False)
        guide=next(e for e in at.expander if e.label=='使用说明与填写示例')
        self.assertFalse(guide.proto.expanded)
        for name in ('操作配置','对象配置','属性与参数配置'):
            self.assertTrue(any(m.value=='#### '+name for m in at.markdown))
        self.assertEqual(button(at,'清空配置').proto.type,'secondary')
        for key in ('f_name','f_object','f_category','f_note'):
            self.assertEqual(at.text_input(key=key).value,'')
            self.assertTrue(at.text_input(key=key).placeholder)
        self.assertIsNone(at.selectbox(key='f_parameter').value)
        self.assertIsNone(at.selectbox(key='f_profile').value)
        button(at,'清空配置').click().run()
        self.assertFalse(any(w.label=='确认清空' for w in at.button))

    def test_UX06_placeholders_are_not_submitted(self):
        at=self.visitor(load_sample=False)
        button(at,'保存功能配置').click().run()
        self.assertTrue(at.error);self.assertEqual(SQLiteStore(self.path).features(),[])
        button(at,'生成全部适用句式').click().run()
        self.assertTrue(at.error);self.assertNotIn('generation',at.session_state)
        self.assertEqual(at.session_state['draft_feature']['feature_name'],'')
        at.text_input(key='f_name').set_value('只填名称').run()
        self.assertEqual(at.session_state['draft_feature']['object_text'],'')
        self.assertEqual(SQLiteStore(self.path).features(),[])

    def test_UX01_saved_checkpoint_and_reload_after_clear(self):
        at=self.visitor()
        button(at,'保存功能配置').click().run()
        before=SQLiteStore(self.path).features()
        button(at,'清空配置').click().run()
        self.assertFalse(any(w.label=='确认清空' for w in at.button))
        self.assertEqual(at.text_input(key='f_name').value,'')
        button(at,'加载保存配置').click().run()
        self.assertEqual(at.text_input(key='f_name').value,before[0]['feature_name'])
        self.page(at,'生成结果展示');self.page(at,'新增功能并生成')
        self.assertEqual(at.text_input(key='f_location_terms').value,before[0]['location_terms'])
        button(at,'保存功能配置').click().run()
        self.assertFalse(at.error)
        self.assertEqual(SQLiteStore(self.path).features()[0]['_revision'],2)

    def test_UX01_confirmation_survives_module_navigation(self):
        at=self.visitor()
        at.text_input(key='f_note').set_value('未保存的来源说明').run()
        button(at,'清空配置').click().run()
        self.page(at,'句式模板管理');self.page(at,'新增功能并生成')
        self.assertEqual(at.text_input(key='f_note').value,'未保存的来源说明')
        button(at,'继续编辑').click().run()
        button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.error)
        self.assertEqual(at.session_state['generation']['result']['summary']['generated'],8)


    def test_A_generation_blocked_keeps_old_result_and_marks_it(self):
        import copy
        at=self.visitor()
        button(at,'生成全部适用句式').click().run()
        previous=copy.deepcopy(at.session_state['generation'])
        at.text_input(key='f_object').set_value('空调')
        at.text_input(key='f_attr').set_value('')
        at.selectbox(key='f_parameter').set_value('温度')
        at.selectbox(key='f_profile').set_value('温度调节').run()
        button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any('A01_MISSING_SEMANTICS' in e.value for e in at.error))
        self.assertTrue(any('并非本次生成' in e.value for e in at.warning))
        self.assertEqual(at.session_state['generation'],previous)
        self.page(at,'生成结果展示')
        self.assertTrue(any('并非本次生成' in e.value for e in at.warning))
        self.page(at,'新增功能并生成')
        at.text_input(key='f_attr').set_value('温度')
        at.text_input(key='f_value_slot').set_value('<温度值>')
        at.text_input(key='f_value_terms').set_value('24度')
        button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.error)
        self.page(at,'生成结果展示')
        self.assertFalse(any('并非本次生成' in e.value for e in at.warning))

    def test_A_save_validation_and_nonblocking_warning(self):
        at=self.visitor()
        at.selectbox(key='f_parameter').set_value('开关').run()
        button(at,'保存功能配置').click().run()
        self.assertTrue(any('A02_OPERATION_CONFLICT' in e.value for e in at.error))
        self.assertFalse(SQLiteStore(self.path).features())
        button(at,'加载模拟示例').click().run()
        at.selectbox(key='f_profile').set_value('通用开关').run()
        button(at,'保存功能配置').click().run()
        self.assertFalse(at.error)
        self.assertTrue(any('A03_PROFILE_CHECK' in w.value for w in at.warning))
        button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.error)
        self.assertTrue(at.session_state['generation']['result']['results'])


    def test_local_preview_no_login_requires_loopback_sqlite_development(self):
        from security import local_preview_without_login
        base={'VUI_LOCAL_NO_AUTH':'1','VUI_ENV':'development','VUI_STORAGE':'sqlite'}
        with patch.dict(os.environ,base),patch('streamlit.get_option',return_value='127.0.0.1'):
            self.assertTrue(local_preview_without_login())
        for change in ({'VUI_ENV':'production'},{'VUI_STORAGE':'postgresql'},{'VUI_LOCAL_NO_AUTH':'0'}):
            with self.subTest(change=change),patch.dict(os.environ,{**base,**change}),patch('streamlit.get_option',return_value='127.0.0.1'):
                self.assertFalse(local_preview_without_login())
        with patch.dict(os.environ,base),patch('streamlit.get_option',return_value='0.0.0.0'):
            self.assertFalse(local_preview_without_login())

    def test_local_preview_opens_without_code_and_hides_logout(self):
        import streamlit as st
        original=st.get_option
        with patch.dict(os.environ,{'VUI_LOCAL_NO_AUTH':'1','VUI_ENV':'development','VUI_STORAGE':'sqlite','VUI_ACCESS_CODE':''}),patch('streamlit.get_option',side_effect=lambda key:'127.0.0.1' if key=='server.address' else original(key)):
            at=AppTest.from_file(str(ROOT/'app.py'),default_timeout=20).run()
            self.assertFalse(at.exception)
            self.assertFalse(at.error)
            self.assertTrue(any(w.label=='清空配置' for w in at.button))
            self.assertFalse(any(w.key=='access_input' for w in at.text_input))
            self.assertFalse(any(w.label=='退出访问' for w in at.button))

    def test_A03_wind_speed_blocks_save_generate_and_retains_previous_result(self):
        import copy
        at=self.visitor()
        button(at,'保存功能配置').click().run()
        button(at,'生成全部适用句式').click().run()
        previous=copy.deepcopy(at.session_state['generation'])
        store=SQLiteStore(self.path);saved=store.features();templates=store.all()
        at.checkbox(key='op_ABS_SET').uncheck().run()
        at.checkbox(key='op_REL_DOWN').uncheck().run()
        at.text_input(key='f_name').set_value('提高空调风速')
        at.text_input(key='f_object').set_value('空调风速')
        at.text_input(key='f_attr').set_value('')
        at.selectbox(key='f_parameter').set_value('温度')
        at.selectbox(key='f_profile').set_value('温度调节').run()
        button(at,'保存功能配置').click().run()
        self.assertTrue(any('A03_PARAMETER_CONFLICT' in e.value and '风速' in e.value for e in at.error))
        self.assertEqual(store.features(),saved);self.assertEqual(store.all(),templates)
        button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any('A03_PARAMETER_CONFLICT' in e.value for e in at.error))
        self.assertEqual(at.session_state['generation'],previous)
        self.assertTrue(any('并非本次生成' in w.value for w in at.warning))
        self.page(at,'生成结果展示')
        self.assertTrue(any('并非本次生成' in w.value for w in at.warning))
        self.page(at,'新增功能并生成')
        at.selectbox(key='f_parameter').set_value('数值').run()
        button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.error);self.assertFalse(at.exception)
        self.assertNotIn('generation_blocked',at.session_state)
        self.assertEqual(at.session_state['generation']['feature']['parameter_type'],'数值')
        self.page(at,'生成结果展示')
        self.assertFalse(any('并非本次生成' in w.value for w in at.warning))

if __name__=='__main__':unittest.main(verbosity=2)
