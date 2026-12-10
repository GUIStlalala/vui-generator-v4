import unittest
import tests.test_slots_web as web
from engine_bridge import generate
from tests.test_business_validation import feature

class C2Sources(unittest.TestCase):
    setUp=web.SlotsWeb.setUp
    visitor=web.SlotsWeb.visitor
    page=web.SlotsWeb.page

    def test_exclusive_sources_and_legacy_actions(self):
        at=self.visitor()
        self.assertFalse(any(w.key in ('f_up','f_down') for w in at.text_input))
        self.assertFalse(any('沿用现有配置' in w.options for w in at.selectbox))
        web.button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.exception);self.assertFalse(at.error)
        self.assertEqual(at.session_state['generation']['result']['summary']['generated'],8)
        self.assertEqual(at.radio(key='sb_LOCATION_source').value,'自定义')
        self.assertEqual(at.radio(key='sb_ATTRIBUTE_source').value,'自定义')
        original=at.text_input(key='f_object').value
        at.radio(key='sb_OBJECT_source').set_value('通用槽位').run()
        self.assertFalse(any(w.key=='f_object' for w in at.text_input))
        at.radio(key='sb_OBJECT_source').set_value('自定义').run()
        self.assertEqual(at.text_input(key='f_object').value,original)
        at.radio(key='sb_ATTRIBUTE_source').set_value('无').run()
        self.assertFalse(any(w.key=='f_attr' for w in at.text_input))
        at.radio(key='sb_ATTRIBUTE_source').set_value('自定义').run()
        self.assertEqual(at.text_input(key='f_attr').value,'挡位')

    def test_cancel_operation_and_clear_do_not_submit_hidden_fields(self):
        at=self.visitor()
        at.checkbox(key='op_DELTA_UP').check().run()
        at.radio(key='sb_DELTA_source').set_value('通用槽位').run()
        at.checkbox(key='op_DELTA_UP').uncheck().run()
        web.button(at,'生成全部适用句式').click().run();self.assertFalse(at.error)
        at.radio(key='sb_LOCATION_source').set_value('无').run()
        self.assertFalse(at.session_state['draft_feature']['with_location'])
        self.assertEqual(at.session_state['draft_feature']['location_terms'],'')
        web.button(at,'清空配置').click().run()
        if any(b.label=='确认清空' for b in at.button):web.button(at,'确认清空').click().run()
        self.assertEqual(at.session_state['f_slot_bindings'],[])
        self.assertEqual(at.session_state['draft_feature']['verbs'],{})

    def test_historical_preset_and_explicit_manual_words_are_preserved(self):
        f=feature(feature_name='历史手填',verbs={'up':'增大|调高'})
        fid,_=self.store.save_feature(f)
        at=self.visitor(load_sample=False)
        web.select(at,'选择保存配置').set_value(fid).run();web.button(at,'加载保存配置').click().run()
        self.assertEqual(at.text_input(key='sb_ACTION:REL_UP_words').value,'增大|调高')
        web.button(at,'生成全部适用句式').click().run();self.assertFalse(at.error)
        self.assertEqual(at.session_state['generation']['result'],generate(f,self.store))

if __name__=='__main__':unittest.main()
