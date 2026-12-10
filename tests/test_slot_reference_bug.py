"""Acceptance regressions: pending/stale references must not be mistaken for valid V2 actions."""
import copy
from pathlib import Path
import unittest
import tests.test_slots as slots
import tests.test_slots_web as web
from engine_bridge import validate,generate,engine
from slot_resolver import effective
from tests.test_business_validation import feature

class ReferenceErrors(unittest.TestCase):
    setUp=slots.SlotStorage.setUp
    binding=slots.SlotResolution.binding
    enable_action=slots.SlotEngine.enable_action

    def test_valid_v2_and_unrelated_pending_reference_are_distinguished(self):
        d=self.enable_action();good=self.binding('<打开1>','ACTION:SWITCH_ON')
        f=feature(object_text='蓝牙',attribute_text='',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON'],slot_bindings=[good])
        preview=effective(good,self.lib,f)
        self.assertEqual(len(preview['rows']),8)
        self.store.save_feature(f)
        r=generate(f,self.store);self.assertFalse(r['errors']);self.assertEqual(r['slot_manifest'][0]['revision'],2)
        self.assertEqual(r['slot_manifest'][0]['rows'],preview['rows'])
        for pending in (dict(role='ATTRIBUTE',slot_id='',revision=0,mode='include',allowed_standard_ids=[]),dict(role='ATTRIBUTE',selection_pending=True)):
            with self.subTest(pending=pending):
                bad=dict(f,slot_bindings=[good,pending])
                issue=validate(bad,self.store)['errors'][0]
                self.assertIn('attribute_text',issue['fields'])
                self.assertIn('控制属性',issue['message'])
                self.assertNotIn(d['id'],issue['message'])
                self.assertEqual(issue['reference']['role'],'ATTRIBUTE')
                self.assertFalse(generate(bad,self.store)['results'])
                with self.assertRaises(ValueError):self.store.save_feature(bad)

    def test_missing_resource_version_and_values_remain_errors_with_evidence(self):
        self.enable_action();good=self.binding('<打开1>','ACTION:SWITCH_ON')
        for b in (dict(good,revision=999),dict(good,slot_id='SLOT_DOES_NOT_EXIST'),dict(good,mode='include',allowed_standard_ids=['missing'])):
            with self.subTest(b=b):
                f=feature(object_text='蓝牙',attribute_text='',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON'],slot_bindings=[b])
                issue=validate(f,self.store)['errors'][0]
                self.assertEqual(issue['reference']['slot_id'],b['slot_id'])
                self.assertEqual(issue['reference']['revision'],b['revision'])
                self.assertIn('verbs.switch_on',issue['fields'])
                self.assertIn('开启动作',issue['message'])
                self.assertFalse(generate(f,self.store)['results'])
                with self.assertRaises(ValueError):self.store.save_feature(f)

    def test_inactive_fields_do_not_interfere_and_pending_required_field_blocks(self):
        self.enable_action();good=self.binding('<打开1>','ACTION:SWITCH_ON')
        inactive=[dict(role=role,slot_id='missing',revision=999,mode='all') for role in ('LOCATION','VALUE','DELTA','ACTION:SWITCH_OFF')]
        f=feature(object_text='蓝牙',attribute_text='',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON'],with_location=False,slot_bindings=[good]+inactive)
        self.assertFalse(generate(f,self.store)['errors'])
        issue=validate(dict(f,with_location=True),self.store)['errors'][0]
        self.assertEqual(issue['reference']['role'],'LOCATION')
        self.assertIn('location_slot',issue['fields'])

    def test_template_missing_reference_has_template_identity(self):
        t=copy.deepcopy(self.store.all()[0]);t['slot_bindings']=[dict(role='TEXT',slot_id='missing-template-resource',revision=9,mode='all',token='<未定义>')]
        t['pattern']+=' <未定义>'
        issue=engine.validate_feature(feature(),templates=[t],library=self.lib)['errors'][0]
        self.assertIn(t['id'],issue['reference']['source'])
        self.assertEqual(issue['reference']['revision'],9)

class ReferenceWeb(unittest.TestCase):
    setUp=web.SlotsWeb.setUp
    visitor=web.SlotsWeb.visitor
    page=web.SlotsWeb.page

    def basic(self):
        d=next(s for s in self.lib.all() if s['name']=='<打开1>')
        d['rows']=[dict(r,standard='开启') for r in d['rows']]
        d=self.lib.save(dict(d,status='已启用'),1)
        at=self.visitor(load_sample=False)
        self.fill(at,d)
        return at,d

    def fill(self,at,d):
        at.text_input(key='f_name').set_value('打开蓝牙')
        at.text_input(key='f_object').set_value('蓝牙')
        at.selectbox(key='f_parameter').set_value('开关')
        at.selectbox(key='f_profile').set_value('通用开关').run()
        at.checkbox(key='op_SWITCH_ON').check().run()
        at.selectbox(key='sb_ACTION:SWITCH_ON_source').set_value('通用槽位').run()
        at.selectbox(key='sb_ACTION:SWITCH_ON_resource').set_value(d['id']).run()

    def test_v2_save_generate_clear_reselect_and_navigation(self):
        at,d=self.basic()
        b=at.session_state['draft_feature']['slot_bindings']
        self.assertEqual([(x['role'],x['slot_id'],x['revision'],x['mode']) for x in b],[('ACTION:SWITCH_ON',d['id'],2,'all')])
        web.button(at,'保存功能配置').click().run();self.assertFalse(at.error)
        self.assertEqual(self.store.features()[0]['slot_bindings'],b)
        web.button(at,'生成全部适用句式').click().run();self.assertFalse(at.error)
        r=at.session_state['generation']['result'];self.assertEqual(r['summary']['generated'],2)
        self.assertEqual(len(r['slot_manifest'][0]['rows']),8)
        self.page(at,'通用槽位管理');self.page(at,'新增功能并生成')
        self.assertEqual(at.session_state['draft_feature']['slot_bindings'],b)
        web.button(at,'生成全部适用句式').click().run();self.assertFalse(at.error)
        web.button(at,'清空配置').click().run()
        self.assertEqual(at.session_state['f_slot_bindings'],[])
        self.fill(at,d)
        web.button(at,'生成全部适用句式').click().run();self.assertFalse(at.error)
        self.assertEqual(at.session_state['generation']['result']['summary']['generated'],2)

    def test_no_resource_selected_is_pending_not_fake_resource_version_zero(self):
        at,d=self.basic()
        at.selectbox(key='sb_ACTION:SWITCH_ON_resource').set_value(None).run()
        pending=at.session_state['draft_feature']['slot_bindings'][0]
        self.assertTrue(pending['selection_pending']);self.assertNotIn('slot_id',pending);self.assertNotIn('revision',pending)
        web.button(at,'保存功能配置').click().run()
        self.assertTrue(any('开启动作' in e.value and '尚未完成' in e.value for e in at.error))
        self.assertEqual(self.store.features(),[])
        at.selectbox(key='sb_ACTION:SWITCH_ON_resource').set_value(d['id']).run()
        web.button(at,'保存功能配置').click().run();self.assertFalse(at.error)
        web.button(at,'生成全部适用句式').click().run();self.assertFalse(at.error)

    def test_unused_location_reference_is_not_submitted(self):
        at,d=self.basic()
        at.radio(key='sb_LOCATION_source').set_value('自定义').run()
        at.radio(key='sb_LOCATION_source').set_value('通用槽位').run()
        at.radio(key='sb_LOCATION_source').set_value('无').run()
        self.assertEqual([b['role'] for b in at.session_state['draft_feature']['slot_bindings']],['ACTION:SWITCH_ON'])
        web.button(at,'生成全部适用句式').click().run();self.assertFalse(at.error)

if __name__=='__main__':unittest.main()
