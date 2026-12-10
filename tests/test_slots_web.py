"""B module page checks use migrated temporary databases only."""
import copy
import unittest
import tests.test_web as web
button=web.button
select=web.select
from slot_library import migrate_database
from pathlib import Path
from storage import SQLiteStore

class SlotsWeb(unittest.TestCase):
    visitor=web.WebAcceptance.visitor
    page=web.WebAcceptance.page

    def setUp(self):
        web.WebAcceptance.setUp(self)
        self.store=SQLiteStore(self.path)
        migrate_database(self.path,Path(self.temp.name)/'before.sqlite3')
        self.lib=self.store.slot_library()

    def test_resource_page_enables_draft_with_explicit_mapping(self):
        at=self.visitor(load_sample=False);self.page(at,'通用槽位管理')
        d=next(d for d in self.lib.all() if d['name']=='<打开1>')
        select(at,'选择槽位').set_value(d['id']).run()
        select(at,'保存状态').set_value('已启用')
        next(w for w in at.text_input if w.label=='统一标准值（可选）').set_value('开启')
        button(at,'保存槽位').click().run()
        self.assertFalse(at.exception);self.assertFalse(at.error)
        new=self.lib.version(d['id'],2)
        self.assertEqual(new['status'],'已启用');self.assertEqual({r['standard'] for r in new['rows']},{'开启'})
        self.assertEqual(self.lib.version(d['id'],1)['status'],'草稿')
        button(at,'停用槽位').click().run()
        self.assertEqual(self.lib.version(d['id'],3)['status'],'已停用')

    def test_feature_restriction_survives_navigation_save_and_clear(self):
        at=self.visitor();d=next(d for d in self.lib.all() if d['name']=='<方位>')
        at.radio(key='sb_LOCATION_source').set_value('通用槽位').run()
        at.selectbox(key='sb_LOCATION_resource').set_value(d['id']).run()
        at.radio(key='sb_LOCATION_mode_'+d['id']+'_1').set_value('仅使用所选标准值').run()
        sid=next(r['standard_id'] for r in d['rows'] if r['standard']=='主驾座椅')
        at.multiselect(key='sb_LOCATION_values_'+d['id']+'_1').set_value([sid]).run()
        button(at,'保存功能配置').click().run();self.assertFalse(at.error)
        button(at,'生成全部适用句式').click().run();self.assertFalse(at.error);self.assertFalse(at.exception)
        r=copy.deepcopy(at.session_state['generation'])
        position=next(m for m in r['result']['slot_manifest'] if m['source_name']=='<方位>')
        self.assertEqual(len(position['rows']),5);self.assertTrue(position['derived'])
        self.page(at,'生成结果展示');self.assertGreaterEqual(len(at.dataframe),2)
        self.assertEqual(len(at.get('download_button')),2)
        self.page(at,'新增功能并生成')
        self.assertEqual(at.multiselect(key='sb_LOCATION_values_'+d['id']+'_1').value,[sid])
        button(at,'清空配置').click().run()
        self.assertEqual(at.session_state['f_slot_bindings'],[])
        self.assertEqual(at.session_state['generation'],r)
        button(at,'加载保存配置').click().run()
        self.assertEqual(at.multiselect(key='sb_LOCATION_values_'+d['id']+'_1').value,[sid])

    def test_action_reference_reuses_wordlist_and_shows_A_errors(self):
        d=next(d for d in self.lib.all() if d['name']=='<打开1>')
        d['rows']=[dict(r,standard='开启') for r in d['rows']]
        d=self.lib.save(dict(d,status='已启用'),1)
        at=self.visitor(load_sample=False)
        at.text_input(key='f_name').set_value('开启蓝牙')
        at.text_input(key='f_object').set_value('蓝牙')
        at.selectbox(key='f_parameter').set_value('开关')
        at.selectbox(key='f_profile').set_value('通用开关').run()
        at.checkbox(key='op_SWITCH_ON').check().run()
        at.selectbox(key='sb_ACTION:SWITCH_ON_source').set_value('通用槽位').run()
        at.selectbox(key='sb_ACTION:SWITCH_ON_resource').set_value(d['id']).run()
        button(at,'生成全部适用句式').click().run();self.assertFalse(at.exception);self.assertFalse(at.error)
        self.assertIn('<打开1>',at.session_state['generation']['result']['results'][0]['vui_sentence'])
        at.checkbox(key='op_REL_UP').check().run()
        button(at,'生成全部适用句式').click().run()
        self.assertTrue(at.error)

    def test_pinned_reference_explicit_upgrade(self):
        at=self.visitor();d=next(d for d in self.lib.all() if d['name']=='<方位>')
        at.radio(key='sb_LOCATION_source').set_value('通用槽位').run()
        at.selectbox(key='sb_LOCATION_resource').set_value(d['id']).run()
        button(at,'保存功能配置').click().run()
        d['rows'].append(dict(term='模拟新名称',standard='主驾座椅'));self.lib.save(d,1)
        at.run();self.assertFalse(at.exception)
        self.assertEqual(at.session_state['draft_feature']['slot_bindings'][0]['revision'],1)
        button(at,'升级到最新版本').click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state['draft_feature']['slot_bindings'][0]['revision'],2)


    def test_template_page_inserts_and_pins_resource(self):
        at=self.visitor();self.page(at,'句式模板管理')
        at.radio(key='template_mode').set_value('手动新增').run()
        at.text_input(key='new_name').set_value('模拟通用方位模板')
        at.text_area(key='new_pattern').set_value('{{ACTION}}{{OBJECT}}').run()
        d=next(d for d in self.lib.all() if d['name']=='<方位>')
        at.multiselect(key='new_slot_choices').set_value([d['id']]).run()
        button(at,'插入<方位>').click().run()
        self.assertIn('<方位>',at.text_area(key='new_pattern').value)
        button(at,'校验并新增为待审核').click().run()
        self.assertFalse(at.exception);self.assertFalse(at.error)
        saved=next(t for t in self.store.all() if t['name']=='模拟通用方位模板')
        self.assertEqual(saved['slot_bindings'][0]['revision'],1)
        self.assertEqual(saved['status'],'待审核')
        self.store.set_status(saved['id'],'已启用',saved['revision'])
        self.page(at,'新增功能并生成')
        at.radio(key='sb_LOCATION_source').set_value('通用槽位').run()
        at.selectbox(key='sb_LOCATION_resource').set_value(d['id']).run()
        button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.exception);self.assertFalse(at.error)
        self.assertIn(saved['id'],at.session_state['generation']['result']['summary']['template_ids'])


    def test_relative_action_source_hides_unused_input_and_restores_it(self):
        d=next(d for d in self.lib.all() if d['name']=='<增大>')
        d['rows']=[dict(r,standard='增大') for r in d['rows']]
        d=self.lib.save(dict(d,status='已启用'),1)
        at=self.visitor()
        at.selectbox(key='sb_ACTION:REL_UP_source').set_value('通用槽位').run()
        at.selectbox(key='sb_ACTION:REL_UP_resource').set_value(d['id']).run()
        self.assertFalse(any(w.key=='f_up' for w in at.text_input))
        button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.error);self.assertFalse(at.exception)
        at.selectbox(key='sb_ACTION:REL_UP_source').set_value('自定义').run()
        self.assertTrue(any(w.key=='sb_ACTION:REL_UP_words' for w in at.text_input))
        self.assertEqual(at.text_input(key='sb_ACTION:REL_UP_words').value,'调高|提高')

if __name__=='__main__':unittest.main()
