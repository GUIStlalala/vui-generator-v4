"""A01-A05 synthetic business cases; never connects to production data."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from business_validation import load_rules, validate_business
from engine_bridge import engine, base, generate, validate
from storage import SQLiteStore

ROOT=Path(__file__).resolve().parents[1]


def feature(**changes):
    f=dict(feature_name='仅模拟验证',object_text='空调',attribute_text='温度',
           parameter_type='温度',profile='温度调节',operations=['REL_UP'],with_location=False)
    f.update(changes)
    return f


class Snapshot:
    def __init__(self,items=None):
        self.items=base.read_json(ROOT/'vendor/seed_templates.json')['templates'] if items is None else items
    def all(self):return copy.deepcopy(self.items)


class BusinessValidation(unittest.TestCase):
    def codes(self,f):
        return {i['code'] for i in validate(f,Snapshot())['errors']}

    def test_A01_relative_requires_output_semantics(self):
        self.assertIn('A01_MISSING_SEMANTICS',self.codes(feature(attribute_text='')))
        for f in (feature(),feature(object_text='空调温度',attribute_text=''),
                  feature(object_text='蓝牙',attribute_text='',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON'])):
            with self.subTest(f=f):self.assertFalse(self.codes(f))

    def test_A01_absolute_temperature_unit_is_complete(self):
        f=feature(attribute_text='',operations=['ABS_SET'],value_slot='<温度值>',value_terms='24度')
        self.assertFalse(self.codes(f))
        self.assertEqual(generate(f,Snapshot())['summary']['generated'],2)

    def test_A02_switch_parameter_conflicts_not_vehicle_inference(self):
        f=feature(object_text='后备箱',attribute_text='',parameter_type='开关',profile='通用开关')
        for op in ('REL_UP','REL_DOWN','DELTA_UP','DELTA_DOWN','ABS_SET','MAX','MIN'):
            terms=dict(value_slot='<数值>',value_terms='1',delta_slot='<幅度>',delta_terms='1')
            with self.subTest(op=op):self.assertIn('A02_OPERATION_CONFLICT',self.codes(dict(f,operations=[op],**terms)))
        for op in ('SWITCH_ON','SWITCH_OFF'):
            with self.subTest(op=op):self.assertFalse(self.codes(dict(f,operations=[op])))

    def test_A03_explicit_cross_field_conflicts(self):
        self.assertIn('A03_DOMAIN_CONFLICT',self.codes(feature(object_text='媒体音量')))
        self.assertIn('A03_PARAMETER_CONFLICT',self.codes(feature(parameter_type='百分比')))
        for parameter,words in [('数值','30'),('百分比','30%'),('档位','三档')]:
            with self.subTest(parameter=parameter):
                f=feature(object_text='媒体',attribute_text='音量',profile='音量/亮度调节',
                          parameter_type=parameter,operations=['ABS_SET'],value_slot='<音量值>',value_terms=words)
                self.assertFalse(self.codes(f))

    def test_A03_unit_conflict_with_domain_even_when_generic_numeric(self):
        f=feature(object_text='媒体音量',attribute_text='',parameter_type='数值',
                  profile='音量/亮度调节',operations=['DELTA_DOWN'],delta_slot='<幅度>',delta_terms='2度')
        self.assertIn('A03_DOMAIN_UNIT_CONFLICT',self.codes(f))
        self.assertFalse(self.codes(dict(f,delta_terms='2')))

    def test_A03_profile_only_mismatch_warns_and_allows_save(self):
        f=feature(object_text='新型光幕',attribute_text='',parameter_type='百分比',
                  profile='温度调节',operations=['ABS_SET'],value_slot='<比例>',value_terms='30%')
        report=validate(f,Snapshot())
        self.assertFalse(report['errors'])
        self.assertIn('A03_PROFILE_CHECK',{i['code'] for i in report['warnings']})
        result=generate(f,Snapshot());self.assertFalse(result['errors']);self.assertTrue(result['warnings'])
        with tempfile.TemporaryDirectory() as td:
            self.assertTrue(SQLiteStore(Path(td)/'test.sqlite3').save_feature(f)[0])

    def test_A04_discrete_and_continuous_units(self):
        f=feature(object_text='座椅加热',attribute_text='挡位',parameter_type='档位',profile='档位调节',
                  operations=['ABS_SET','DELTA_UP'],value_slot='<目标挡位>',value_terms='三档',
                  delta_slot='<变化挡位>',delta_terms='一挡')
        self.assertFalse(self.codes(f))
        for bad in ('24℃','10%'):
            for field in ('value_terms','delta_terms'):
                with self.subTest(bad=bad,field=field):
                    self.assertIn('A04_UNIT_CONFLICT',self.codes(dict(f,**{field:bad})))
        self.assertIn('A04_GEAR_FRACTION',self.codes(dict(f,value_terms='1.5档')))

    def test_A04_positive_delta_not_absolute_range(self):
        f=feature(operations=['DELTA_DOWN'],delta_slot='<温差>',delta_terms='-2℃')
        self.assertIn('A04_DELTA_DIRECTION',self.codes(f))
        self.assertFalse(self.codes(dict(f,delta_terms='2℃')))
        self.assertFalse(self.codes(feature(operations=['ABS_SET'],value_slot='<温度值>',value_terms='-40℃')))
        self.assertFalse(self.codes(feature(operations=['ABS_SET'],value_slot='<温度值>',value_terms='150℃')))

    def test_A04_inactive_numeric_fields_do_not_block_business_validation(self):
        f=feature(value_slot='<旧值>',value_terms='20%',delta_slot='<旧幅度>',delta_terms='10%')
        self.assertFalse(self.codes(f))
        self.assertFalse(validate(f,Snapshot())['warnings'])
        self.assertTrue(generate(f,Snapshot())['results'])

    def test_A04_unknown_units_and_slot_name_are_nonblocking(self):
        f=feature(object_text='新型光幕',attribute_text='',parameter_type='百分比',profile='音量/亮度调节',
                  operations=['ABS_SET'],value_slot='<温差>',value_terms='30%')
        report=validate(f,Snapshot());self.assertFalse(report['errors'])
        self.assertIn('A03_SLOT_NAME_CHECK',{i['code'] for i in report['warnings']})
        f=feature(operations=['ABS_SET'],value_slot='<温度值>',value_terms='舒适')
        self.assertFalse(self.codes(f));self.assertTrue(validate(f,Snapshot())['warnings'])

    def test_A05_known_duplicate_and_valid_decompositions(self):
        self.assertIn('A05_DUPLICATE_SEMANTICS',self.codes(feature(object_text='空调温度')))
        for f in (feature(),feature(object_text='空调温度',attribute_text=''),
                  feature(object_text='导航',attribute_text='界面',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON']),
                  feature(object_text='导航界面',attribute_text='',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON']),
                  feature(object_text='温度传感器',attribute_text='温度',operations=['ABS_SET'],value_slot='<读数>',value_terms='24℃')):
            with self.subTest(f=f):self.assertFalse(self.codes(f))

    def test_A05_only_blocks_when_applicable_template_outputs_both(self):
        f=feature(object_text='空调温度')
        t=Snapshot().all()[0]
        t['pattern']='{{ACTION}}{{OBJECT}}'
        self.assertFalse(validate(f,Snapshot([t]))['errors'])
        t['pattern']='{{ACTION}}{{OBJECT}}{{ATTRIBUTE}}';t['parameter_type']='百分比'
        self.assertFalse(validate(f,Snapshot([t]))['errors'])
        t['parameter_type']='通用'
        self.assertIn('A05_DUPLICATE_SEMANTICS',{i['code'] for i in validate(f,Snapshot([t]))['errors']})

    def test_unknown_objects_are_not_a_capability_whitelist(self):
        f=feature(object_text='新型光幕',attribute_text='',parameter_type='百分比',profile='音量/亮度调节',
                  operations=['ABS_SET'],value_slot='<比例>',value_terms='30%')
        self.assertFalse(self.codes(f));self.assertFalse(validate(f,Snapshot())['warnings'])

    def test_prevalidation_blocks_before_reading_or_matching_templates(self):
        class PoisonStore:
            def all(self):raise AssertionError('Must not read templates for invalid input')
        with patch.object(engine,'matches',side_effect=AssertionError('Must not match invalid input')):
            self.assertTrue(generate(feature(attribute_text=''),PoisonStore())['errors'])

    def test_save_and_generate_use_same_rule_and_preserve_database(self):
        with tempfile.TemporaryDirectory() as td:
            store=SQLiteStore(Path(td)/'test.sqlite3')
            good=feature();store.save_feature(good)
            before=store.features();templates=store.all()
            for f in (feature(attribute_text=''),feature(object_text='空调温度'),
                      feature(parameter_type='百分比')):
                with self.subTest(f=f):
                    report=validate(f,store)
                    self.assertTrue(report['errors']);self.assertTrue(generate(f,store)['errors'])
                    with self.assertRaises(ValueError):store.save_feature(f)
                    self.assertEqual(store.features(),before);self.assertEqual(store.all(),templates)

    def test_legal_output_is_exactly_the_existing_filling_engine(self):
        for f in base.read_json(ROOT/'vendor/演示输入_仅模拟.json'):
            expected=base.generate_feature(f)
            actual=generate(f,Snapshot())
            self.assertEqual(actual['results'],expected['results'])
            for key in expected['summary']:
                self.assertEqual(actual['summary'][key],expected['summary'][key])

    def test_A04_shared_slot_cannot_overwrite_different_target_and_delta_words(self):
        f=feature(operations=['ABS_SET','DELTA_UP'],value_slot='<温度>',value_terms='24℃',
                  delta_slot='<温度>',delta_terms='2℃')
        self.assertIn('A04_SLOT_ROLE_CONFLICT',self.codes(f))
        self.assertFalse(self.codes(dict(f,delta_slot='<温差>')))
        self.assertFalse(self.codes(dict(f,delta_terms='24℃')))

    def test_validation_does_not_mutate_config_or_templates(self):
        f=feature(object_text='空调温度');before=copy.deepcopy(f);store=Snapshot();ts=store.all()
        validate(f,store);generate(f,store)
        self.assertEqual(f,before);self.assertEqual(store.all(),ts)

    def test_rules_failure_is_explicit_and_closed(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'invalid.json';path.write_text('{}')
            with self.assertRaisesRegex(ValueError,'未跳过校验'):load_rules(path)
        with patch('business_validation.RULES_PATH',Path('missing-business-rules.json')):
            with self.assertRaises(ValueError):generate(feature(),Snapshot())

    def test_A03_quantity_categories_split_compound_and_unlisted_prefixes(self):
        for quantity in ('风速','风量','音量','亮度','温度'):
            good = '温度' if quantity == '温度' else '数值'
            bad = '百分比' if quantity == '温度' else '温度'
            for prefix in ('空调' if quantity in ('风速','风量','温度') else '媒体设备', '未收录后排设备'):
                for obj, attr in ((prefix, quantity),(prefix+quantity,'')):
                    for parameter in (good,bad):
                        with self.subTest(quantity=quantity,obj=obj,attr=attr,parameter=parameter):
                            f=feature(object_text=obj,attribute_text=attr,parameter_type=parameter)
                            codes=self.codes(f)
                            if parameter==bad:
                                self.assertIn('A03_PARAMETER_CONFLICT',codes)
                                self.assertFalse(generate(f,Snapshot())['results'])
                            else:
                                self.assertFalse(codes)
                                self.assertEqual(generate(f,Snapshot())['summary']['generated'],3)

    def test_A03_no_keyword_false_positives_or_unknown_object_rejection(self):
        from business_validation import semantic_facts
        for obj in ('温度传感器','音量设置界面','风速显示器','风量检测设备','亮度设置页面','新型光幕'):
            for field in ('object_text','attribute_text'):
                f=feature(object_text='新型设备',attribute_text='',parameter_type='数值')
                f[field]=obj
                with self.subTest(obj=obj,field=field):
                    facts,uncertain=semantic_facts(f,load_rules())
                    self.assertFalse(facts);self.assertFalse(uncertain)
                    self.assertFalse(self.codes(f));self.assertTrue(generate(f,Snapshot())['results'])
        # Explicit quantity attributes still work on devices whose names contain keywords.
        self.assertIn('A03_PARAMETER_CONFLICT',self.codes(feature(object_text='温度传感器',attribute_text='亮度')))

    def test_A03_conflicting_fields_keep_both_evidence_sources(self):
        from business_validation import semantic_facts
        for obj,attr in (('空调风速','温度'),('后排空调温度','风量'),('未收录音量','亮度')):
            f=feature(object_text=obj,attribute_text=attr,parameter_type='数值')
            with self.subTest(obj=obj,attr=attr):
                facts,_=semantic_facts(f,load_rules())
                self.assertEqual({i['field'] for i in facts},{'object_text','attribute_text'})
                report=validate(f,Snapshot())
                issues=[e for e in report['errors'] if e['code']=='A03_DOMAIN_CONFLICT']
                self.assertTrue(issues)
                self.assertIn(obj,issues[0]['message']);self.assertIn(attr,issues[0]['message'])
        f=feature(object_text='空调风速',attribute_text='档位',parameter_type='档位',profile='档位调节')
        report=validate(f,Snapshot())
        self.assertFalse(report['errors'])
        self.assertIn('A03_SEMANTIC_CHECK',{w['code'] for w in report['warnings']})

    def test_A03_complex_and_ambiguous_expressions_remain_nonblocking(self):
        for obj in ('[后排]空调风速','(空调风速|[后排]风量)','音量与温度','空调风速温度'):
            f=feature(object_text=obj,attribute_text='',parameter_type='数值')
            with self.subTest(obj=obj):
                report=validate_business(f)
                self.assertFalse(report['errors'])
                self.assertTrue(report['warnings'])

    def test_A03_simple_alternatives_are_not_simultaneous_conflicting_fields(self):
        f=feature(object_text='(后排风速|前排风量)',attribute_text='',parameter_type='数值')
        self.assertFalse(self.codes(f));self.assertTrue(generate(f,Snapshot())['results'])
        f=feature(object_text='(媒体音量|屏幕亮度)',attribute_text='',parameter_type='数值')
        self.assertFalse(self.codes(f))
        # An invalid alternative still has a real chance of entering generated output.
        f=feature(object_text='(新设备|空调风速)',attribute_text='',parameter_type='温度')
        self.assertIn('A03_PARAMETER_CONFLICT',self.codes(f))

    def test_A03_active_units_target_delta_and_inactive_fields(self):
        for quantity in ('风速','风量','音量','亮度'):
            for obj,attr in (('未收录设备',quantity),('未收录设备'+quantity,'')):
                for op,key,slot in (('ABS_SET','value_terms','value_slot'),('DELTA_UP','delta_terms','delta_slot')):
                    f=feature(object_text=obj,attribute_text=attr,parameter_type='数值',operations=[op],
                              **{key:'2度',slot:'<参数>'})
                    with self.subTest(quantity=quantity,obj=obj,op=op):
                        self.assertIn('A03_DOMAIN_UNIT_CONFLICT',self.codes(f))
                        self.assertFalse(self.codes(dict(f,**{key:'2'})))
                        self.assertFalse(self.codes(dict(f,operations=['REL_UP'])))
        for parameter,words in (('百分比','30%'),('档位','三档')):
            for quantity in ('风速','风量'):
                f=feature(object_text='未收录'+quantity,attribute_text='',parameter_type=parameter,
                          operations=['ABS_SET'],value_slot='<目标值>',value_terms=words)
                self.assertFalse(self.codes(f));self.assertTrue(generate(f,Snapshot())['results'])
        f=feature(object_text='未收录风速',attribute_text='',parameter_type='数值',
                  operations=['ABS_SET'],value_slot='<速度>',value_terms='2米每秒')
        self.assertFalse(self.codes(f));self.assertTrue(validate(f,Snapshot())['warnings'])

    def test_A03_new_conflict_blocks_before_templates_and_save_does_not_write(self):
        f=feature(object_text='空调风速',attribute_text='')
        class PoisonStore:
            def all(self):raise AssertionError('Invalid input must stop before templates')
        with patch.object(engine,'matches',side_effect=AssertionError('must not match')):
            self.assertTrue(generate(f,PoisonStore())['errors'])
        with tempfile.TemporaryDirectory() as td:
            store=SQLiteStore(Path(td)/'a03.sqlite3');store.save_feature(feature())
            before=store.features();templates=store.all()
            with self.assertRaisesRegex(ValueError,'风速'):store.save_feature(f)
            self.assertEqual(before,store.features());self.assertEqual(templates,store.all())

    def test_A03_does_not_expand_A01_or_A05_rules(self):
        f=feature(object_text='后排空调',attribute_text='')
        self.assertNotIn('A01_MISSING_SEMANTICS',self.codes(f))
        f=feature(object_text='后排空调温度',attribute_text='温度')
        self.assertNotIn('A05_DUPLICATE_SEMANTICS',self.codes(f))

    def test_A03_suffix_rule_schema_rejects_invalid_config(self):
        rules=load_rules();rules['domains'][0]['quantity_suffixes']='温度'
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'invalid.json';path.write_text(json.dumps(rules),encoding='utf-8')
            with self.assertRaises(ValueError):load_rules(path)


if __name__=='__main__':unittest.main()
