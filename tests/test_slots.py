"""B01/B02 use synthetic records and temporary local SQLite only."""
import copy
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from storage import SQLiteStore
from slot_library import SlotLibrary, migrate_database, resource

class SlotStorage(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'local.sqlite3'
        self.store=SQLiteStore(self.path)
        self.backup=Path(self.tmp.name)/'before.sqlite3'
        self.report=migrate_database(self.path,self.backup)
        self.lib=self.store.slot_library()

    def test_migration_backup_seed_and_idempotency(self):
        self.assertEqual(len(self.lib.all()),13)
        self.assertEqual(len(self.store.all()),20)
        self.assertEqual(SQLiteStore(self.backup).slot_library(),None)
        before=self.lib.all()
        report=migrate_database(self.path,Path(self.tmp.name)/'second.sqlite3')
        self.assertFalse(report['migrated']);self.assertEqual(before,self.lib.all())
        position=next(s for s in before if s['name']=='<方位>')
        self.assertEqual(len(position['rows']),29)
        self.assertEqual(len({r['standard_id'] for r in position['rows']}),7)
        self.assertEqual({s['name'] for s in before if s['name'].startswith('<关闭')},{'<关闭_模式>','<关闭_页面>'})
        self.assertEqual(sum(s['status']=='已启用' for s in before),2)

    def test_edit_pins_versions_stop_and_conflict(self):
        d=next(s for s in self.lib.all() if s['name']=='<方位>');old=copy.deepcopy(d)
        d['rows'].append(dict(term='模拟司机',standard='主驾座椅'))
        new=self.lib.save(d,d['revision'])
        self.assertEqual(self.lib.version(d['id'],1),old)
        self.assertEqual(new['revision'],2)
        with self.assertRaises(ValueError):self.lib.save(d,1)
        new['status']='已停用';stopped=self.lib.save(new,2)
        self.assertEqual(stopped['revision'],3)
        self.assertEqual(self.lib.version(d['id'],1),old)
        with self.assertRaises(ValueError):self.lib.save(dict(d,name='<改名>'),3)
        duplicate=dict(d);duplicate.pop('id');duplicate['name']='<方位>'
        with self.assertRaises(ValueError):self.lib.save(duplicate)

    def test_drafts_mapping_validation_and_provenance(self):
        d=next(s for s in self.lib.all() if s['name']=='<打开1>')
        self.assertEqual(d['status'],'草稿');self.assertTrue(d['source'])
        with self.assertRaises(ValueError):resource(dict(d,status='已启用'))
        d['rows']=[dict(r,standard='开启') for r in d['rows']]
        enabled=self.lib.save(dict(d,status='已启用'),1)
        self.assertEqual(len({r['standard_id'] for r in enabled['rows']}),1)
        with self.assertRaises(ValueError):resource(dict(d,rows=d['rows']+[d['rows'][0]]))

    def test_failed_migration_rolls_back(self):
        path=Path(self.tmp.name)/'failure.sqlite3';s=SQLiteStore(path)
        with patch('slot_library.resource',side_effect=ValueError('invalid seed')):
            with self.assertRaises(ValueError):migrate_database(path,Path(self.tmp.name)/'failure-backup.sqlite3')
        self.assertIsNone(s.slot_library())
        with s.connect() as c:
            self.assertFalse(c.execute("SELECT name FROM sqlite_master WHERE name='slots'").fetchall())


class SlotResolution(unittest.TestCase):
    setUp=SlotStorage.setUp

    def binding(self,name,role,selected=None):
        d=next(s for s in self.lib.all() if s['name']==name)
        ids=[r['standard_id'] for r in d['rows'] if r['standard'] in (selected or [])]
        return dict(role=role,slot_id=d['id'],revision=d['revision'],mode='all' if selected is None else 'include',allowed_standard_ids=list(dict.fromkeys(ids)))

    def test_main_driver_restriction_derivation_and_isolation(self):
        from slot_resolver import resolve
        from tests.test_business_validation import feature
        b=self.binding('<方位>','LOCATION',['主驾座椅'])
        f=feature(with_location=True,slot_bindings=[b])
        a=resolve(f,[],self.lib);self.assertEqual(next(iter(a['registry'].values())),['主驾','主驾驶','前排左','第一排左边','司机'])
        self.assertNotEqual(a['feature']['location_slot'],'<方位>')
        self.assertEqual(a,resolve(f,[],self.lib))
        full=resolve(dict(f,slot_bindings=[dict(b,mode='all')]),[],self.lib)
        self.assertEqual(full['feature']['location_slot'],'<方位>')
        other=resolve(dict(f,slot_bindings=[self.binding('<方位>','LOCATION',['副驾座椅'])]),[],self.lib)
        self.assertNotEqual(a['feature']['location_slot'],other['feature']['location_slot'])
        self.assertEqual(len(self.lib.version(b['slot_id'],1)['rows']),29)

    def test_missing_empty_and_invalid_references_do_not_fall_back(self):
        from slot_resolver import resolve
        from tests.test_business_validation import feature
        b=self.binding('<方位>','LOCATION',[])
        for bad in (b,dict(b,allowed_standard_ids=['missing']),dict(b,revision=999),dict(b,mode='invalid')):
            with self.subTest(bad=bad),self.assertRaises(ValueError):resolve(feature(with_location=True,slot_bindings=[bad]),[],self.lib)
        with self.assertRaises(ValueError):resolve(feature(with_location=True,slot_bindings=[dict(b,mode='all')]),[],None)

    def test_custom_name_collision_and_draft_not_usable(self):
        from slot_resolver import resolve
        from tests.test_business_validation import feature
        b=self.binding('<方位>','LOCATION')
        f=feature(with_location=True,operations=['ABS_SET'],value_slot='<方位>',value_terms='24℃',slot_bindings=[b])
        with self.assertRaisesRegex(ValueError,'同名'):resolve(f,[],self.lib)
        with self.assertRaisesRegex(ValueError,'未启用'):resolve(feature(operations=['SWITCH_ON'],slot_bindings=[self.binding('<打开1>','ACTION:SWITCH_ON')]),[],self.lib)

    def test_explicit_upgrade_not_automatic(self):
        from slot_resolver import resolve
        from tests.test_business_validation import feature
        b=self.binding('<方位>','LOCATION',['主驾座椅']);f=feature(with_location=True,slot_bindings=[b])
        old=resolve(f,[],self.lib)
        d=self.lib.version(b['slot_id'],1);d['rows'].append(dict(term='模拟新称呼',standard='主驾座椅'))
        d=self.lib.save(d,1)
        self.assertEqual(resolve(f,[],self.lib),old)
        changed=resolve(dict(f,slot_bindings=[dict(b,revision=d['revision'])]),[],self.lib)
        self.assertNotEqual(old['registry'],changed['registry'])


class SlotEngine(unittest.TestCase):
    setUp=SlotStorage.setUp
    binding=SlotResolution.binding

    def enable_action(self):
        d=next(s for s in self.lib.all() if s['name']=='<打开1>')
        d['rows']=[dict(r,standard='开启') for r in d['rows']]
        return self.lib.save(dict(d,status='已启用'),d['revision'])

    def test_multiple_functions_share_action_and_complete_manifest(self):
        from engine_bridge import generate
        from tests.test_business_validation import feature
        self.enable_action();binding=self.binding('<打开1>','ACTION:SWITCH_ON')
        for obj in ('蓝牙','空调','新型设备'):
            f=feature(object_text=obj,attribute_text='',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON'],slot_bindings=[binding])
            r=generate(f,self.store)
            self.assertFalse(r['errors']);self.assertEqual(r['summary']['generated'],2)
            self.assertTrue(all('<打开1>' in row['vui_sentence'] for row in r['results']))
            self.assertEqual(len(r['slot_manifest']),1)
            self.assertEqual({row['standard'] for row in r['slot_manifest'][0]['rows']},{'开启'})

    def test_template_direct_reference_restriction_and_reference_management(self):
        from engine_bridge import generate
        from tests.test_business_validation import feature
        b=self.binding('<方位>','LOCATION',['主驾座椅'])
        full=self.binding('<方位>','LOCATION');full['token']='<方位>'
        t=dict(name='模拟主驾位置引用',pattern='{{ACTION}}<方位>{{OBJECT}}',operation='REL_UP',parameter_type='温度',scope='通用',scope_value='',required_slots=[],slot_bindings=[full])
        tid=self.store.add(t);self.store.set_status(tid,'已启用',1)
        f=feature(with_location=True,slot_bindings=[b])
        self.store.save_feature(f)
        r=generate(f,self.store);self.assertFalse(r['errors'])
        row=next(row for row in r['results'] if row['template_id']==tid)
        self.assertIn('__',row['vui_sentence']);self.assertNotIn('<方位>',row['vui_sentence'])
        self.assertEqual(len(r['slot_manifest'][0]['rows']),5)
        self.assertEqual({x['kind'] for x in self.lib.references(b['slot_id'])},{'features','templates'})

    def test_A_checks_cannot_be_bypassed_via_values_or_object_slot(self):
        from engine_bridge import generate,validate
        from tests.test_business_validation import feature
        for name,role,rows,f in [
            ('<错误温度>','VALUE',[dict(term='30%',standard='30%')],feature(operations=['ABS_SET'])),
            ('<错误温差>','DELTA',[dict(term='2%',standard='2%')],feature(operations=['DELTA_UP'])),
            ('<风速对象>','OBJECT',[dict(term='空调风速',standard='风速')],feature(attribute_text='')),
            ('<重复对象>','OBJECT',[dict(term='空调温度',standard='空调温度')],feature())]:
            with self.subTest(role=role,name=name):
                self.lib.save(dict(name=name,category='数值类' if role in ('VALUE','DELTA') else '特定业务类',status='已启用',rows=rows))
                bad=dict(f,slot_bindings=[self.binding(name,role)])
                report=validate(bad,self.store);self.assertTrue(report['errors'])
                self.assertFalse(generate(bad,self.store)['results'])
                with self.assertRaises(ValueError):self.store.save_feature(bad)
        # A01 missing semantics and A02 operation compatibility still stop generation.
        self.assertTrue(generate(feature(attribute_text='',with_location=True,slot_bindings=[self.binding('<方位>','LOCATION')]),self.store)['errors'])
        self.assertTrue(generate(feature(object_text='后备箱',attribute_text='',parameter_type='开关',with_location=True,slot_bindings=[self.binding('<方位>','LOCATION')]),self.store)['errors'])

    def test_template_semantic_resource_does_not_hide_conflicting_quantity(self):
        from engine_bridge import generate
        from tests.test_business_validation import feature
        self.lib.save(dict(name='<风速>',category='特定业务类',status='已启用',rows=[dict(term='空调风速',standard='风速')]))
        b=self.binding('<风速>','OBJECT');b['token']='<风速>'
        tid=self.store.add(dict(name='模拟冲突对象模板',pattern='{{ACTION}}<风速>',operation='REL_UP',parameter_type='通用',scope='通用',scope_value='',required_slots=[],slot_bindings=[b]))
        self.store.set_status(tid,'已启用',1)
        self.assertTrue(generate(feature(),self.store)['errors'])

    def test_original_outputs_and_saved_feature_after_resource_edit(self):
        from engine_bridge import generate,base
        from tests.test_business_validation import feature
        for f in base.read_json(Path(__file__).resolve().parents[1]/'vendor/演示输入_仅模拟.json'):
            self.assertEqual(generate(f,self.store)['results'],base.generate_feature(f)['results'])
        f=feature(with_location=True,slot_bindings=[self.binding('<方位>','LOCATION',['主驾座椅'])])
        self.store.save_feature(f);r=generate(f,self.store)
        d=self.lib.version(f['slot_bindings'][0]['slot_id'],1)
        d['rows'].append(dict(term='新称呼',standard='主驾座椅'));self.lib.save(d,1)
        self.assertEqual(r,generate(self.store.features()[0],self.store))
        self.assertTrue(generate(dict(feature(),object_text='新型光幕',attribute_text='',parameter_type='数值',with_location=True,slot_bindings=f['slot_bindings']),self.store)['results'])


class SlotExport(unittest.TestCase):
    setUp=SlotStorage.setUp
    binding=SlotResolution.binding

    def test_excel_manifest_is_complete_frozen_and_formula_safe(self):
        from engine_bridge import generate
        from exports import excel_bytes,csv_bytes,slot_rows
        from tests.test_business_validation import feature
        from openpyxl import load_workbook
        f=feature(with_location=True,slot_bindings=[self.binding('<方位>','LOCATION',['主驾座椅'])])
        r=generate(f,self.store)
        self.assertEqual(len(slot_rows(r)),5)
        data=excel_bytes(r,f);wb=load_workbook(io.BytesIO(data),data_only=False)
        self.assertEqual(wb['实际槽位词表'].max_row,6)
        self.assertIn('句式槽位关联',wb.sheetnames)
        self.assertIn('功能取值限制',wb.sheetnames)
        self.assertIn('主驾驶',[row[4].value for row in wb['实际槽位词表'].iter_rows(min_row=2)])
        self.assertIn(r['results'][0]['vui_sentence'],csv_bytes(r).decode('utf-8-sig'))
        frozen=copy.deepcopy(r['slot_manifest'])
        d=self.lib.version(f['slot_bindings'][0]['slot_id'],1);d['rows'].append(dict(term='新词',standard='主驾座椅'));self.lib.save(d,1)
        self.assertEqual(r['slot_manifest'],frozen)
        self.assertEqual(slot_rows(r),slot_rows(copy.deepcopy(r)))
        malicious=copy.deepcopy(r);malicious['slot_manifest'][0]['rows'][0]['standard']='=1+1'
        sh=load_workbook(io.BytesIO(excel_bytes(malicious,f)),data_only=False)['实际槽位词表']
        self.assertEqual(sh['F2'].data_type,'s')

    def test_same_name_different_definition_and_unbound_export_block(self):
        from engine_bridge import generate
        from exports import slot_rows
        from tests.test_business_validation import feature
        r=generate(feature(with_location=True,slot_bindings=[self.binding('<方位>','LOCATION')]),self.store)
        conflict=copy.deepcopy(r['slot_manifest'][0]);conflict['rows']=conflict['rows'][:1]
        r['slot_manifest'].append(conflict)
        with self.assertRaises(ValueError):slot_rows(r)
        r['slot_manifest']=[]
        with self.assertRaises(ValueError):slot_rows(r)

    def test_extra_custom_slot_semantics_and_template_A05(self):
        from engine_bridge import generate
        from tests.test_business_validation import feature
        f=feature(object_text='<自定义对象>',attribute_text='',custom_slots=[dict(name='<自定义对象>',rows=[dict(term='空调风速',standard='风速')])])
        self.assertTrue(generate(f,self.store)['errors'])
        f=feature(object_text='新型光幕',attribute_text='<自定义属性>',parameter_type='数值',custom_slots=[dict(name='<自定义属性>',rows=[dict(term='亮度',standard='亮度')])])
        r=generate(f,self.store);self.assertFalse(r['errors']);self.assertEqual(r['slot_manifest'][0]['rows'][0]['term'],'亮度')
        self.lib.save(dict(name='<温度属性>',category='特定业务类',status='已启用',rows=[dict(term='温度',standard='温度')]))
        b=self.binding('<温度属性>','ATTRIBUTE');b['token']='<温度属性>'
        tid=self.store.add(dict(name='模拟重复属性模板',pattern='{{ACTION}}{{OBJECT}}<温度属性>',operation='REL_UP',parameter_type='温度',scope='通用',scope_value='',required_slots=[],slot_bindings=[b]))
        self.store.set_status(tid,'已启用',1)
        r=generate(feature(object_text='空调温度',attribute_text=''),self.store)
        self.assertTrue(r['errors']);self.assertIn('重复',r['errors'][0])


class SlotBoundaries(unittest.TestCase):
    setUp=SlotStorage.setUp
    binding=SlotResolution.binding

    def test_literal_custom_slots_cannot_hide_quantity_or_unit_conflicts(self):
        from engine_bridge import generate
        from tests.test_business_validation import feature
        for term,parameter in [('温度','百分比'),('24℃','数值')]:
            with self.subTest(term=term):
                pattern='{{ACTION}}{{OBJECT}}<额外参数>'
                existing=next((t for t in self.store.all() if t['name']=='模拟额外槽位'),None)
                if not existing:
                    tid=self.store.add(dict(name='模拟额外槽位',pattern=pattern,operation='REL_UP',parameter_type='通用',scope='通用',scope_value='',required_slots=[]))
                    self.store.set_status(tid,'已启用',1)
                f=feature(object_text='未收录设备',attribute_text='',parameter_type=parameter,
                          custom_slots=[dict(name='<额外参数>',rows=[dict(term=term,standard=term)])])
                self.assertTrue(generate(f,self.store)['errors'])

    def test_template_does_not_enable_inactive_position_or_overwrite_versions(self):
        from engine_bridge import generate
        from tests.test_business_validation import feature
        b=self.binding('<方位>','LOCATION');b['token']='<方位>'
        tid=self.store.add(dict(name='模拟位置模板',pattern='{{ACTION}}<方位>{{OBJECT}}',operation='REL_UP',parameter_type='通用',scope='通用',scope_value='',required_slots=[],slot_bindings=[b]))
        self.store.set_status(tid,'已启用',1)
        r=generate(feature(),self.store);self.assertFalse(r['errors'])
        self.assertNotIn(tid,r['summary']['template_ids'])
        d=self.lib.version(b['slot_id'],1);self.lib.save(d,1)
        f=feature(with_location=True,slot_bindings=[dict(b,revision=2)])
        self.assertTrue(generate(f,self.store)['errors'])

    def test_scope_and_old_transfer_guard(self):
        from engine_bridge import generate
        from tests.test_business_validation import feature
        from transfer import transfer
        d=self.lib.save(dict(name='<仅限模拟设备>',category='方位类',status='已启用',scope_type='指定功能',scope_value='唯一功能',rows=[dict(term='主驾',standard='主驾座椅')]))
        f=feature(with_location=True,slot_bindings=[self.binding(d['name'],'LOCATION')])
        self.assertTrue(generate(f,self.store)['errors'])
        self.assertFalse(generate(dict(f,feature_name='唯一功能'),self.store)['errors'])
        with self.assertRaisesRegex(ValueError,'不支持'):transfer(self.store,None)


    def test_untyped_template_reference_respects_function_restriction(self):
        from engine_bridge import generate
        from tests.test_business_validation import feature
        self.lib.save(dict(name='<模拟界面>',category='界面类',status='已启用',rows=[dict(term='页面',standard='页面'),dict(term='窗口',standard='窗口')]))
        full=self.binding('<模拟界面>','TEXT');full['token']='<模拟界面>'
        tid=self.store.add(dict(name='模拟界面引用',pattern='{{ACTION}}{{OBJECT}}<模拟界面>',operation='SWITCH_ON',parameter_type='开关',scope='通用',scope_value='',required_slots=[],slot_bindings=[full]))
        self.store.set_status(tid,'已启用',1)
        f=feature(object_text='导航',attribute_text='',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON'],slot_bindings=[self.binding('<模拟界面>','ATTRIBUTE',['页面'])])
        r=generate(f,self.store);self.assertFalse(r['errors'])
        self.assertEqual(len(r['slot_manifest']),1)
        self.assertEqual([r['term'] for r in r['slot_manifest'][0]['rows']],['页面'])
        self.assertTrue(r['slot_manifest'][0]['derived'])

    def test_unregistered_action_does_not_generate_static_error_rows(self):
        from engine_bridge import generate
        from tests.test_business_validation import feature
        f=feature(object_text='蓝牙',attribute_text='',parameter_type='开关',profile='通用开关',operations=['SWITCH_ON'],verbs={'switch_on':'<未定义动作>'})
        r=generate(f,self.store)
        self.assertTrue(r['errors']);self.assertFalse(r['results'])
        with self.assertRaises(ValueError):self.store.save_feature(f)

if __name__=='__main__':unittest.main()
