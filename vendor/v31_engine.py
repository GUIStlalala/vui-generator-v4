"""V3.1：在原 V3.0 填充引擎前增加统一模板资源及匹配，不改变 VUI 语法。"""
from __future__ import annotations
import copy
import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
import v30_engine as base
from business_validation import validate_business
from v30_engine import HERE, read_json, load_saved, delete_feature, export_results, legacy_regression

STORE_PATH = HERE / 'V3.1_统一模板库.json'
STATES = ('待审核', '已启用', '已停用')
PARAMETERS = ('通用', '档位', '温度', '数值', '百分比', '开关')
SCOPES = ('通用', '功能类别', '指定功能')
COMPONENTS = {'ACTION','OBJECT','ATTRIBUTE','LOCATION','VALUE','DELTA'}
SLOT_COMPONENTS = {'LOCATION':'location_slot','VALUE':'value_slot','DELTA':'delta_slot'}

def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')

def load_rules():
    return base.load_rules()

def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as out:
            json.dump(value,out,ensure_ascii=False,indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def terms(value):
    return base.parse_terms(value)

def parameter_of(feature):
    return feature.get('parameter_type') or {'档位调节':'档位','温度调节':'温度',
        '音量/亮度调节':'数值','通用开关':'开关'}.get(feature.get('profile'),'数值')

def validate_feature(feature, cfg=None, templates=None, library=None, context=None):
    cfg=cfg or load_rules()
    if context is None and (feature.get('slot_bindings') or feature.get('custom_slots') or any(t.get('slot_bindings') for t in (templates or []))):
        try:
            from slot_resolver import resolve
            context=resolve(dict(feature,parameter_type=parameter_of(feature)),templates or [],library)
        except (ValueError,KeyError,TypeError) as exc:
            from slot_resolver import reference_issue
            return {'errors':[reference_issue(exc)],'warnings':[],'rules_version':'2'}
    runtime=context['feature'] if context else feature
    semantic=context['semantic'] if context else feature
    registry=context['registry'] if context else None
    actual_templates=context['templates'] if context and templates is not None else templates
    errors=base.feature_errors(runtime,cfg,registry)
    if parameter_of(runtime) not in PARAMETERS[1:]:errors.append('请选择具体的参数类型')
    report={'errors':[dict(code='FORMAT_INVALID',fields=[],message=msg,suggestion='请按字段说明修正配置。')
                      for msg in errors],'warnings':[],'rules_version':'2'}
    if errors:return report
    checked=dict(semantic,parameter_type=parameter_of(runtime))
    report=validate_business(checked)
    if report['errors'] or actual_templates is None:return report
    applicable=[t for t in actual_templates if matches(t,runtime,registry)]
    report=validate_business(checked,templates=applicable)
    if context:
        selected={t['id']:t for t in applicable}
        for tid,case,semantic_template in context['semantic_cases']:
            if tid not in selected:continue
            part=validate_business(dict(case,parameter_type=parameter_of(runtime)),templates=[semantic_template])
            for level in ('errors','warnings'):
                for issue in part[level]:
                    if issue not in report[level]:report[level].append(issue)
        # Literal slot names in templates must not hide known quantity/unit conflicts.
        # Reuse A rules; do not impose completeness/duplicate rules on an unknown role.
        from business_validation import inspect_term, load_rules as business_rules
        rules=business_rules()
        for t in applicable:
            for name in set(base.SLOT.findall(t['pattern'])):
                words=context['registry'].get(name,[])
                quantity=validate_business(dict(checked,object_text='('+'|'.join(words)+')',attribute_text=''))
                for issue in quantity['errors']:
                    if issue['code']=='A03_PARAMETER_CONFLICT' and issue not in report['errors']:
                        report['errors'].append(issue)
                numerical=[word for word in words if inspect_term(word,rules)[0] is not None]
                if numerical:
                    part=validate_business(dict(checked,operations=['ABS_SET'],value_slot=name,value_terms=numerical))
                    for issue in part['errors']:
                        if issue['code'] in ('A04_UNIT_CONFLICT','A03_DOMAIN_UNIT_CONFLICT','A04_GEAR_FRACTION') and issue not in report['errors']:
                            report['errors'].append(issue)
    return report

def feature_errors(feature, cfg, templates=None, library=None):
    return [issue['message']+' '+issue['suggestion']
            for issue in validate_feature(feature,cfg,templates,library)['errors']]

def template_errors(t):
    errors=[]
    for key,label in [('name','模板名称'),('pattern','句式结构'),('operation','操作类型'),
                      ('parameter_type','参数类型'),('scope','适用范围')]:
        if not str(t.get(key,'')).strip(): errors.append(label+'不能为空')
    if t.get('operation') not in base.ALLOWED_KEYS: errors.append('操作类型不合法')
    if t.get('parameter_type') not in PARAMETERS: errors.append('参数类型不合法')
    if t.get('scope') not in SCOPES: errors.append('适用范围不合法')
    if t.get('scope') in SCOPES[1:] and not t.get('scope_value','').strip():
        errors.append('非通用模板必须填写范围值')
    if t.get('scope')=='通用' and t.get('scope_value','').strip():
        errors.append('通用模板的范围值应留空')
    bindings=t.get('slot_bindings',[])
    if not isinstance(bindings,list):errors.append('槽位引用必须是列表');bindings=[]
    from slot_resolver import COMPONENT_FIELDS, TEXT_FIELDS, VERBS
    for b in bindings:
        if not isinstance(b,dict) or b.get('role') not in {*COMPONENT_FIELDS,*TEXT_FIELDS,'TEXT',*('ACTION:'+op for op in VERBS)}:
            errors.append('槽位引用位置不合法');continue
        if not isinstance(b.get('slot_id'),str) or not isinstance(b.get('revision'),int) or b.get('revision',0)<1:
            errors.append('槽位引用必须包含资源ID及固定版本')
        if b.get('mode')!='all':errors.append('模板引用使用完整资源，取值限制在功能配置中设置')
    pattern=t.get('pattern','')
    if len(pattern)>2000: errors.append('句式结构最多2000字')
    used=set(base.VAR.findall(pattern))
    if used-COMPONENTS: errors.append('未知内部组件：'+','.join(sorted(used-COMPONENTS)))
    # 只使用旧版已存在的内部字段，替换后仍由原版静态检查校验 VUI。
    probe=base.VAR.sub(lambda m:'<测试位置>' if m[1]=='LOCATION' else
        '<测试目标值>' if m[1]=='VALUE' else '<测试变化量>' if m[1]=='DELTA' else '(测试词)',pattern)
    errors += base.syntax_errors(probe,set(base.SLOT.findall(probe)))
    if '{' in probe or '}' in probe: errors.append('存在未识别的内部填充标记')
    stack=[]
    for ch in probe:
        if ch in '([<': stack.append(ch)
        elif ch in ')]>' and stack: stack.pop()
        elif ch=='|' and not stack: errors.append('或关系请写在必选组(甲|乙)或可选组[甲|乙]内')
    for required in terms(t.get('required_slots',[])):
        if required not in SLOT_COMPONENTS and not re.fullmatch(r'<[^<>\[\](){}|\s]+>',required):
            errors.append('必要槽位仅支持 LOCATION、VALUE、DELTA 或 <槽位名>')
        elif required in SLOT_COMPONENTS and required not in used:
            errors.append('必要槽位未出现在结构中：'+required)
        elif required.startswith('<') and required not in pattern and not used.intersection(SLOT_COMPONENTS):
            errors.append('必要槽位未在结构中引用：'+required)
    return list(dict.fromkeys(errors))

def signature(t):
    return (t['pattern'].strip(),t['operation'],t['parameter_type'],t['scope'],
            t.get('scope_value','').strip(),tuple(sorted(terms(t.get('required_slots',[])))),
            json.dumps(t.get('slot_bindings',[]),sort_keys=True,ensure_ascii=False))

class TemplateStore:
    """本地单实例模板库；每次操作重读文件，预览不写入，提交重新校验。"""
    def __init__(self,path=None):
        self.path=Path(path or STORE_PATH)
        if not self.path.exists():
            items=[]
            for group in load_rules()['template_groups']:
                for v in group['variants']:
                    items.append(dict(id=v['id'],name=v['name'],pattern=v['pattern'],
                        operation=group['operation'],parameter_type='通用',scope='通用',scope_value='',
                        required_slots=[],status='已启用',source='V3.0内置迁移',note='原版模板，保留原有无位置/无属性兼容行为',
                        optional_components=['LOCATION','ATTRIBUTE'],revision=1,updated_at=now(),history=[]))
            atomic_json(self.path,{'schema_version':'3.1.0','templates':items})

    def all(self,operation='',status=''):
        data=read_json(self.path)
        if data.get('schema_version')!='3.1.0' or not isinstance(data.get('templates'),list):
            raise ValueError('模板库结构不正确，请从备份恢复；未覆盖现有文件')
        items=data['templates']
        ids=[t['id'] for t in items]
        if len(ids)!=len(set(ids)): raise ValueError('模板库ID重复')
        for t in items:
            errs=template_errors(t)
            if t.get('status') not in STATES: errs.append('状态不合法')
            if errs: raise ValueError('模板 '+t['id']+'：'+'；'.join(errs))
        return [t for t in items if (not operation or t['operation']==operation) and (not status or t['status']==status)]

    def get(self,tid):
        return next(t for t in self.all() if t['id']==tid)

    def _write(self,items):
        atomic_json(self.path,{'schema_version':'3.1.0','templates':items})

    def validate(self,t,items=None,exclude=None):
        errors=template_errors(t)
        if not errors and any(signature(t)==signature(x) for x in (items if items is not None else self.all()) if x['id']!=exclude):
            errors.append('重复模板：句式及适用条件相同')
        return errors

    def add_many(self,templates):
        if not templates: raise ValueError('没有可保存的模板')
        items=self.all()
        added=[]
        for incoming in templates:
            t=copy.deepcopy(incoming)
            errors=self.validate(t,items)
            if errors: raise ValueError('；'.join(errors))
            for key in ('name','pattern','operation','parameter_type','scope','scope_value','note'):
                t[key]=str(t.get(key,'')).strip()
            t['required_slots']=terms(t.get('required_slots',[]))
            t.update(id='TPL_'+uuid.uuid4().hex[:12].upper(),status='待审核',revision=1,
                     updated_at=now(),history=[],source='用户新增',optional_components=[])
            items.append(t);added.append(t['id'])
        self._write(items)
        return added

    def add(self,t):
        return self.add_many([t])[0]

    def update(self,tid,changes,expected_revision=None):
        items=self.all()
        old=next(t for t in items if t['id']==tid)
        if expected_revision is not None and old['revision']!=expected_revision:
            raise ValueError('模板已变更，请重新打开编辑窗口')
        t=copy.deepcopy(old)
        allowed={'name','pattern','operation','parameter_type','scope','scope_value','required_slots','note','slot_bindings'}
        t.update({k:v for k,v in changes.items() if k in allowed})
        t['required_slots']=terms(t.get('required_slots',[]))
        errors=self.validate(t,items,tid)
        if errors: raise ValueError('；'.join(errors))
        # 内容编辑后重新审核，原记录进入历史。
        t['status']='待审核'
        t['history'].append({k:v for k,v in old.items() if k!='history'})
        t['revision']+=1;t['updated_at']=now()
        items[items.index(old)]=t;self._write(items)
        return tid

    def set_status(self,tid,status):
        if status not in STATES: raise ValueError('未知模板状态')
        items=self.all();t=next(t for t in items if t['id']==tid)
        if t['status']==status: return
        t['history'].append({k:copy.deepcopy(v) for k,v in t.items() if k!='history'})
        t['status']=status;t['revision']+=1;t['updated_at']=now()
        self._write(items)

def matches(t,f,registered_slots=None):
    if t.get('_slot_inactive'):return False
    if t['status']!='已启用' or t['operation'] not in f.get('operations',[]): return False
    if t['parameter_type'] not in ('通用',parameter_of(f)): return False
    if t['scope']=='指定功能' and t['scope_value']!=f.get('feature_name'): return False
    if t['scope']=='功能类别' and t['scope_value']!=f.get('feature_category',''): return False
    slots={}
    for component,field in SLOT_COMPONENTS.items():
        active=(component=='LOCATION' and f.get('with_location')) or (component=='VALUE' and 'ABS_SET' in f['operations']) or (component=='DELTA' and any(o in f['operations'] for o in ('DELTA_UP','DELTA_DOWN')))
        lexicon={'LOCATION':'location_terms','VALUE':'value_terms','DELTA':'delta_terms'}[component]
        if active and f.get(field) and terms(f.get(lexicon,'')): slots[component]=f[field]
    required=set(terms(t.get('required_slots',[])))
    refs=set(base.VAR.findall(t['pattern']))
    required |= (refs & set(SLOT_COMPONENTS))-set(t.get('optional_components',[]))
    if 'ATTRIBUTE' in refs and 'ATTRIBUTE' not in t.get('optional_components',[]) and not f.get('attribute_text','').strip(): return False
    for s in required:
        if s in SLOT_COMPONENTS and s not in slots: return False
        if s.startswith('<') and s not in slots.values() and s not in (registered_slots or {}): return False
    # 直接写入的槽位也必须有词表登记。
    if not set(base.SLOT.findall(t['pattern'])).issubset(set(slots.values()) | set(registered_slots or {})): return False
    return True

def generate_feature(feature,cfg=None,store_path=None,store=None,library=None):
    cfg=copy.deepcopy(cfg or load_rules())
    report=validate_feature(feature,cfg,library=library)
    def blocked():
        return {'feature_name':feature.get('feature_name',''),'results':[],
                'errors':[i['message']+' '+i['suggestion'] for i in report['errors']],
                'validation':report,'summary':{'generated':0,'operation_count':0,'template_ids':[]}}
    if report['errors']:return blocked()
    store=store if store is not None else TemplateStore(store_path or STORE_PATH)
    templates=store.all()
    context=None
    if feature.get('slot_bindings') or feature.get('custom_slots') or any(t.get('slot_bindings') for t in templates):
        from slot_resolver import resolve
        try:context=resolve(dict(feature,parameter_type=parameter_of(feature)),templates,library)
        except (ValueError,KeyError,TypeError) as exc:
            from slot_resolver import reference_issue
            report={'errors':[reference_issue(exc)],'warnings':[]}
            return blocked()
    report=validate_feature(feature,cfg,templates,library,context)
    if report['errors']:return blocked()
    runtime=context['feature'] if context else feature
    registry=context['registry'] if context else None
    templates=context['templates'] if context else templates
    selected=[t for t in templates if matches(t,runtime,registry)]
    names={g['operation']:g['operation_name'] for g in cfg['template_groups']}
    cfg['template_groups']=[dict(operation=op,operation_name=names[op],variants=[dict(id=t['id'],name=t['name'],pattern=t['pattern']) for t in selected if t['operation']==op]) for op in names]
    result=base.generate_feature(runtime,cfg,registry)
    if report['warnings']:result['warnings']=report['warnings']
    result['summary']['matched_template_ids']=[t['id'] for t in selected]
    result['summary']['unmatched_operations']=[o for o in feature['operations'] if o not in {t['operation'] for t in selected}]
    if context:
        used={name for row in result['results'] for name in base.SLOT.findall(row['vui_sentence'])}
        if used-set(context['manifest']) or any(row['status']!='STATIC_PASS' for row in result['results']):
            report={'errors':[dict(message='最终句式存在未定义或冲突的槽位',suggestion='请检查实际引用词表。')],'warnings':[]}
            return blocked()
        result['slot_manifest']=[copy.deepcopy(context['manifest'][name]) for name in sorted(used)]
        result['summary']['bound_slots']={name:registry[name] for name in sorted(used)}
        for row in result['results']:row['slot_names']=sorted(set(base.SLOT.findall(row['vui_sentence'])))
    return result

def save_feature(feature,path=None,cfg=None):
    cfg=cfg or load_rules()
    errors=feature_errors(feature,cfg,TemplateStore().all())
    if errors: raise ValueError('；'.join(errors))
    return base.save_feature(feature,path or base.USER_CONFIG_PATH,cfg)
