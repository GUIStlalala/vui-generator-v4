"""C1 layout migration: same stored inputs must keep output and validation unchanged."""
import copy
import json
from pathlib import Path
import unittest
import tests.test_slots_web as web
from engine_bridge import generate,validate

class SemanticLayout(unittest.TestCase):
    setUp=web.SlotsWeb.setUp
    visitor=web.SlotsWeb.visitor
    page=web.SlotsWeb.page

    def test_structure_and_adjacent_controls_without_duplicate_entries(self):
        at=self.visitor(load_sample=False)
        self.assertEqual([h.value for h in at.subheader if h.value in ('基础功能信息','语义要素配置','生成操作')],['基础功能信息','语义要素配置','生成操作'])
        self.assertEqual([m.value for m in at.markdown if m.value in ('#### 操作配置','#### 对象配置','#### 属性与参数配置')],['#### 操作配置','#### 对象配置','#### 属性与参数配置'])
        self.assertFalse(any(e.label=='对象与属性的通用槽位引用' for e in at.expander))
        def leaves(node):
            if hasattr(node,'children'):
                for child in node.children.values():yield from leaves(child)
            else:yield node
        keys=[n.key for n in leaves(at.main) if getattr(n,'key',None)]
        self.assertLess(keys.index('op_SWITCH_ON'),keys.index('f_object'))
        self.assertLess(keys.index('sb_OBJECT_source'),keys.index('f_object'))
        self.assertLess(keys.index('sb_OBJECT_source'),keys.index('sb_LOCATION_source'))
        self.assertLess(keys.index('sb_LOCATION_source'),keys.index('sb_ATTRIBUTE_source'))
        self.assertLess(keys.index('sb_ATTRIBUTE_source'),keys.index('f_parameter'))
        self.assertLess(keys.index('sb_ATTRIBUTE_source'),keys.index('f_category'))
        self.assertEqual(len(keys),len(set(keys)))
        self.assertEqual(sum(b.label=='生成全部通用句式' for b in at.button),1)

    def test_four_saved_scenarios_have_identical_generation_and_validation(self):
        d=next(d for d in self.lib.all() if d['name']=='<打开1>')
        d['rows']=[dict(r,standard='开启') for r in d['rows']];self.lib.save(dict(d,status='已启用'),1)
        loc=next(d for d in self.lib.all() if d['name']=='<方位>')
        standard=next(r['standard_id'] for r in loc['rows'] if r['standard']=='主驾座椅')
        from tests.test_business_validation import feature
        inputs=[feature(feature_name='打开蓝牙',object_text='蓝牙',attribute_text='',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON'],slot_bindings=[dict(role='ACTION:SWITCH_ON',slot_id=d['id'],revision=2,mode='all',allowed_standard_ids=[])]),
                feature(feature_name='主驾座椅加热',object_text='座椅加热',attribute_text='挡位',parameter_type='档位',profile='档位调节',with_location=True,slot_bindings=[dict(role='LOCATION',slot_id=loc['id'],revision=1,mode='include',allowed_standard_ids=[standard])]),
                feature(feature_name='空调温度调高2度',operations=['DELTA_UP'],delta_slot='<温差>',delta_terms='2度'),
                feature(feature_name='音量设为30%',object_text='媒体',attribute_text='音量',parameter_type='百分比',profile='音量/亮度调节',operations=['ABS_SET'],value_slot='<音量值>',value_terms='30%')]
        cases=[dict(feature=f,validation=validate(f,self.store),result=generate(f,self.store)) for f in inputs]
        at=self.visitor(load_sample=False)
        for case in cases:
            with self.subTest(scene=case['feature']['feature_name']):
                f=case['feature'];fid,_=self.store.save_feature(f)
                at.run()
                web.select(at,'选择保存配置').set_value(fid).run()
                web.button(at,'加载保存配置').click().run()
                self.assertFalse(at.exception)
                self.assertEqual(at.text_input(key='f_object').value,f['object_text'])
                actual=at.session_state['draft_feature']
                self.assertEqual(validate(actual,self.store),case['validation'])
                web.button(at,'生成全部适用句式').click().run()
                self.assertFalse(at.error);self.assertFalse(at.exception)
                self.assertEqual(at.session_state['generation']['result'],case['result'])
                self.page(at,'生成结果展示');self.page(at,'新增功能并生成')
                self.assertEqual(at.text_input(key='f_object').value,f['object_text'])

if __name__=='__main__':unittest.main()
