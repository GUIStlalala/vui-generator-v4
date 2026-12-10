import copy
import unittest
import tests.test_slots as fixture
import tests.test_c2_sources as ui
from action_matching import match_actions
from tests.test_business_validation import feature
from slot_resolver import effective

class Matching(unittest.TestCase):
    setUp=fixture.SlotStorage.setUp
    def enable(self,name,standard):
        d=next(d for d in self.lib.all() if d['name']==name)
        d['rows']=[dict(r,standard=standard) for r in d['rows']]
        return self.lib.save(dict(d,status='已启用'),d['revision'])
    def test_unique_ambiguous_draft_missing_scope_and_protection(self):
        self.enable('<增大>','增大');self.enable('<打开1>','开启');self.enable('<打开2>','开启')
        f=feature(operations=['REL_UP','REL_DOWN','SWITCH_ON','MAX'])
        before=self.lib.all()
        refs,sources,summary=match_actions(f,self.lib,[],{}, {},[])
        self.assertEqual(len(refs),2)
        self.assertEqual(next(b for b in refs if b['role']=='ACTION:REL_UP')['revision'],2)
        self.assertTrue(next(b for b in refs if b['role']=='ACTION:SWITCH_ON')['selection_pending'])
        self.assertEqual(sources['ACTION:REL_DOWN'],'自定义')
        self.assertEqual(sources['ACTION:MAX'],'自定义')
        self.assertEqual(self.lib.all(),before)
        original=next(b for b in refs if b['role']=='ACTION:REL_UP')
        kept,_,report=match_actions(f,self.lib,[original],{'ACTION:REL_DOWN':'自定义'},{'down':'调低|降低'},['down'])
        self.assertEqual(kept[0],original)
        self.assertTrue(any('保留已完成' in r['status'] for r in report))
        d=self.enable('<减小>','减小');d['scope_type']='指定功能';d['scope_value']='别的功能';self.lib.save(d,d['revision'])
        refs,_,_=match_actions(feature(operations=['REL_DOWN']),self.lib,[],{}, {},[])
        self.assertFalse(refs)

class BatchUI(unittest.TestCase):
    setUp=ui.C2Sources.setUp
    visitor=ui.C2Sources.visitor
    page=ui.C2Sources.page
    def test_match_undo_rematch_and_manual_edits(self):
        d=next(d for d in self.lib.all() if d['name']=='<增大>')
        d['rows']=[dict(r,standard='增大') for r in d['rows']]
        self.lib.save(dict(d,status='已启用'),1)
        at=self.visitor()
        at.text_input(key='sb_ACTION:REL_DOWN_words').set_value('调低一些').run()
        before=copy.deepcopy(at.session_state['draft_feature'])
        at.button(key='batch_match').click().run()
        self.assertEqual(at.button(key='batch_match').label,'已匹配 · 点击撤销')
        at.button(key='batch_match').click().run()
        self.assertEqual(at.button(key='batch_match').label,'一键匹配通用槽位')
        self.assertEqual(at.session_state['draft_feature'],before)
        at.button(key='batch_match').click().run()
        self.assertEqual(at.button(key='batch_match').label,'已匹配 · 点击撤销')
        at.selectbox(key='sb_ACTION:REL_UP_source').set_value('自定义').run()
        at.text_input(key='sb_ACTION:REL_UP_words').set_value('升高一些').run()
        at.button(key='batch_match').click().run()
        self.assertEqual(at.session_state['draft_feature']['verbs']['up'],'升高一些')
        self.assertEqual(at.session_state['draft_feature']['verbs']['down'],'调低一些')
        at.button(key='batch_match').click().run()
        self.assertEqual(at.button(key='batch_match').label,'一键匹配通用槽位')
        self.assertFalse(at.exception)

    def test_operation_change_prunes_undo_and_empty_selection_disables(self):
        d=next(d for d in self.lib.all() if d['name']=='<增大>')
        d['rows']=[dict(r,standard='增大') for r in d['rows']]
        self.lib.save(dict(d,status='已启用'),1)
        at=self.visitor()
        at.button(key='batch_match').click().run()
        at.checkbox(key='op_DELTA_UP').check().run()
        self.assertEqual(at.button(key='batch_match').label,'已匹配 · 点击撤销')
        at.checkbox(key='op_REL_UP').uncheck().run()
        self.assertNotIn('ACTION:REL_UP',at.session_state['_action_match_undo'])
        for checkbox in list(at.checkbox):
            if checkbox.key and checkbox.key.startswith('op_'):
                at.checkbox(key=checkbox.key).uncheck().run()
        self.assertTrue(at.button(key='batch_match').disabled)
        self.assertFalse(at.session_state['draft_feature']['slot_bindings'])
        self.assertFalse(at.exception)
    def test_callback_single_standard_summary_and_manual_word_protection(self):
        d=next(d for d in self.lib.all() if d['name']=='<增大>');d['rows']=[dict(r,standard='增大') for r in d['rows']];self.lib.save(dict(d,status='已启用'),1)
        at=self.visitor()
        at.text_input(key='sb_ACTION:REL_DOWN_words').set_value('调低一些').run()
        ui.web.button(at,'一键匹配通用槽位').click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state['draft_feature']['verbs']['down'],'调低一些')
        self.assertTrue(any(b['role']=='ACTION:REL_UP' for b in at.session_state['draft_feature']['slot_bindings']))
        self.assertFalse(any(w.key and w.key.startswith('sb_ACTION:REL_UP_mode') for w in at.radio))
        self.assertTrue(any(e.label.startswith('相对增大 · 通用槽位 / <增大>') and not e.proto.expanded for e in at.expander))
        ui.web.button(at,'生成全部适用句式').click().run()
        self.assertFalse(at.error);self.assertFalse(at.exception)
        self.assertEqual(at.session_state['generation']['result']['summary']['generated'],8)

if __name__=='__main__':unittest.main()
