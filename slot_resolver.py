"""Compile pinned resource references into isolated effective lexicons."""
from __future__ import annotations
import copy
import re
from slot_library import digest

COMPONENT_FIELDS = {'LOCATION': ('location_slot', 'location_terms'),
                    'VALUE': ('value_slot', 'value_terms'), 'DELTA': ('delta_slot', 'delta_terms')}
TEXT_FIELDS = {'OBJECT': 'object_text', 'ATTRIBUTE': 'attribute_text'}
VERBS = {'REL_UP':'up','REL_DOWN':'down','ABS_SET':'abs','DELTA_UP':'delta_up',
         'DELTA_DOWN':'delta_down','MAX':'max','MIN':'min','SWITCH_ON':'switch_on','SWITCH_OFF':'switch_off'}
SLOT = re.compile(r'<[^<>]+>')


def applicable(t, f):
    return (t['status']=='已启用' and t['operation'] in f.get('operations', []) and
            t['parameter_type'] in ('通用', f.get('parameter_type')) and
            (t['scope']=='通用' or t['scope_value']==f.get('feature_name' if t['scope']=='指定功能' else 'feature_category','')))


def role_active(role, f):
    return (role not in ('LOCATION','VALUE','DELTA') and
            (not role.startswith('ACTION:') or role[7:] in f.get('operations', [])) or
            role=='LOCATION' and f.get('with_location') or
            role=='VALUE' and 'ABS_SET' in f.get('operations', []) or
            role=='DELTA' and bool(set(f.get('operations', [])) & {'DELTA_UP','DELTA_DOWN'}))


ROLE_LABELS = {'LOCATION':'位置','VALUE':'目标值','DELTA':'变化量','OBJECT':'控制对象','ATTRIBUTE':'控制属性','TEXT':'模板字面槽位',
               'ACTION:SWITCH_ON':'开启动作','ACTION:SWITCH_OFF':'关闭动作','ACTION:REL_UP':'相对增大动作','ACTION:REL_DOWN':'相对减小动作',
               'ACTION:ABS_SET':'绝对设置动作','ACTION:DELTA_UP':'定量增大动作','ACTION:DELTA_DOWN':'定量减小动作','ACTION:MAX':'极大值动作','ACTION:MIN':'极小值动作'}


class SlotReferenceError(ValueError):
    def __init__(self, binding, source, reason):
        b=binding if isinstance(binding,dict) else {}
        role=b.get('role','未知位置')
        field=COMPONENT_FIELDS.get(role,(TEXT_FIELDS.get(role,'slot_bindings'),None))[0]
        if role.startswith('ACTION:'):field='verbs.'+VERBS.get(role[7:],'unknown')
        self.fields=list(dict.fromkeys(['slot_bindings',field]))
        self.reference=dict(source=source,role=role,slot_id=b.get('slot_id'),revision=b.get('revision'),
                            mode=b.get('mode'),allowed_standard_ids=copy.deepcopy(b.get('allowed_standard_ids',[])))
        sid=b.get('slot_id') or '未选择'
        revision=b.get('revision') or '未选择'
        super().__init__(f'{source} / {ROLE_LABELS.get(role,role)}：{reason}（资源ID：{sid}；固定版本：{revision}）')


def reference_issue(exc):
    item=dict(code='SLOT_REFERENCE_INVALID',fields=getattr(exc,'fields',['slot_bindings']),message=str(exc),
              suggestion='请检查提示位置的槽位选择、固定版本及允许取值；未使用其他槽位或最新版本替代。')
    if hasattr(exc,'reference'):item['reference']=copy.deepcopy(exc.reference)
    return item


def effective(binding, library, feature, source='功能配置'):
    try:
        if not isinstance(binding,dict):raise ValueError('槽位引用格式不正确')
        if binding.get('selection_pending') or not binding.get('slot_id') or not binding.get('revision'):
            raise ValueError('尚未完成通用槽位选择，请先选择资源')
        return _effective(binding,library,feature)
    except SlotReferenceError:raise
    except (ValueError,KeyError,TypeError) as exc:
        raise SlotReferenceError(binding,source,str(exc)) from exc


def _effective(binding, library, feature):
    if library is None:
        raise ValueError('当前数据库未启用本地通用槽位库，无法解析引用')
    d = library.version(binding['slot_id'], binding['revision'])
    if d['status'] != '已启用':
        raise ValueError(d['name']+' 的所选固定版本未启用，请确认映射后显式升级引用')
    role = binding['role']
    if role not in (*COMPONENT_FIELDS, *TEXT_FIELDS, 'TEXT') and role not in {'ACTION:'+op for op in VERBS}:
        raise ValueError('未知槽位使用位置：'+str(role))
    expected = '方位类' if role=='LOCATION' else '数值类' if role in ('VALUE','DELTA') else '动作类' if role.startswith('ACTION:') else None
    if expected and d['category'] != expected:
        raise ValueError(d['name']+' 类别与引用位置不兼容，请重新选择')
    scope = d.get('scope_type','通用')
    if scope not in ('通用','功能类别','指定功能'):
        raise ValueError('未知槽位适用范围')
    if scope != '通用' and d.get('scope_value') != feature.get('feature_category' if scope=='功能类别' else 'feature_name'):
        raise ValueError(d['name']+' 的适用范围与当前功能不符')
    all_ids = {row['standard_id'] for row in d['rows']}
    mode = binding.get('mode')
    if mode=='all':
        selected = all_ids
    elif mode=='include':
        selected = set(binding.get('allowed_standard_ids', []))
        if not selected or selected - all_ids:
            raise ValueError(d['name']+' 未选择有效标准值或引用了失效取值，请重新选择；未回退完整词表')
    else:
        raise ValueError('请选择全部取值或限定标准值')
    rows = [copy.deepcopy(r) for r in d['rows'] if r['standard_id'] in selected]
    definition = dict(slot_id=d['id'], revision=d['revision'], allowed_standard_ids=sorted(selected),
                      rows=[dict(term=r['term'], standard=r['standard'], standard_id=r['standard_id']) for r in rows])
    signature = digest(definition)
    name = d['name'] if selected == all_ids else d['name'][:-1]+'__'+signature[:12]+'>'
    return dict(definition, name=name, source_name=d['name'], signature=signature,
                derived=(name!=d['name']), category=d['category'], source=copy.deepcopy(d.get('source',{})))


def resolve(feature, templates, library):
    f = copy.deepcopy(feature)
    semantic = copy.deepcopy(feature)
    registry, manifest, warnings = {}, {}, []
    feature_refs = {}

    def register(item):
        name = item['name']
        if name in manifest and manifest[name]['signature'] != item['signature']:
            raise ValueError('同名槽位存在不同定义：'+name+'；请更换引用或自定义名称，未静默合并')
        manifest[name] = item
        registry[name] = [r['term'] for r in item['rows']]

    def assign(view, role, item, for_semantics=False):
        if role in COMPONENT_FIELDS:
            field, words = COMPONENT_FIELDS[role]
            view[field], view[words] = item['name'], [r['term'] for r in item['rows']]
        elif role in TEXT_FIELDS:
            view[TEXT_FIELDS[role]] = ('('+'|'.join(r['term'] for r in item['rows'])+')') if for_semantics else item['name']
        elif role.startswith('ACTION:'):
            view.setdefault('verbs', {})[VERBS[role[7:]]] = item['name']

    for binding in f.get('slot_bindings', []):
        role = binding['role']
        if not role_active(role, f):
            continue
        if role in feature_refs:
            raise ValueError('同一引用位置配置了多个资源，不能自动覆盖：'+role)
        item = effective(binding, library, f)
        feature_refs[role] = binding
        register(item)
        assign(f, role, item)
        assign(semantic, role, item, True)
    # Custom slots share the same registry; collisions cannot overwrite library definitions.
    for role, (field, words) in COMPONENT_FIELDS.items():
        if role in feature_refs or not role_active(role, f):
            continue
        name = f.get(field, '')
        terms = f.get(words, [])
        if isinstance(terms, str):
            terms = [t.strip() for t in re.split(r'[,，、|\n]+',terms) if t.strip()]
        if name and terms:
            rows = [dict(term=t, standard=t, standard_id=None) for t in dict.fromkeys(terms)]
            register(dict(name=name,source_name=name,slot_id=None,revision=None,derived=False,
                          rows=rows,category='自定义',allowed_standard_ids=[],source={},
                          signature=digest(dict(custom=name,rows=rows))))
    for custom in f.get('custom_slots', []):
        from slot_library import resource
        d=resource(dict(custom,category='特定业务类',status='已启用'))
        rows=d['rows']
        register(dict(name=d['name'],source_name=d['name'],slot_id=None,revision=None,derived=False,
                      rows=rows,category='自定义',allowed_standard_ids=[],source={},
                      signature=digest(dict(custom=d['name'],rows=rows))))
    for role,field in TEXT_FIELDS.items():
        if f.get(field) in registry:
            semantic[field]='('+'|'.join(registry[f[field]])+')'
    compiled = []
    semantic_cases = []
    for incoming in templates:
        t = copy.deepcopy(incoming)
        if applicable(t, f) and any(not role_active(b['role'], f) for b in t.get('slot_bindings', [])):
            t['_slot_inactive']=True
        if applicable(t, f) and not t.get('_slot_inactive'):
            replacements = {}
            case = copy.deepcopy(semantic)
            semantic_template=copy.deepcopy(t)
            for original in t.get('slot_bindings', []):
                binding = original
                role = binding['role']
                if role.startswith('ACTION:') and role[7:] != t['operation']:
                    raise ValueError('模板动作槽位与适用操作不一致')
                override = feature_refs.get(role)
                if override is None and role=='TEXT':
                    candidates=[b for b in feature_refs.values() if (b['slot_id'],b['revision'])==(binding['slot_id'],binding['revision'])]
                    definitions={effective(b,library,f)['signature'] for b in candidates}
                    if len(definitions)>1:raise ValueError('同一资源有多个功能取值范围，请为模板明确使用位置')
                    if candidates:override=candidates[0]
                if override:
                    if (override['slot_id'],override['revision']) != (binding['slot_id'],binding['revision']):
                        raise ValueError('功能与模板在同一位置引用了不同资源或版本，请明确统一引用')
                    binding = override
                item = effective(binding, library, f,source='模板 '+t.get('name',t['id'])+' / '+t['id'])
                token = original.get('token') or item['source_name']
                if token not in t['pattern']:
                    raise ValueError('模板槽位绑定未出现在结构中：'+token)
                if token in replacements and replacements[token] != item['name']:
                    raise ValueError('模板同一槽位名绑定了不同定义')
                replacements[token] = item['name']
                register(item)
                previous_text=case.get(TEXT_FIELDS.get(role,'attribute_text'),'')
                assign(case, role, item, True)
                semantic_role='ATTRIBUTE' if role=='TEXT' else role
                if role=='TEXT':case['attribute_text']='('+'|'.join(r['term'] for r in item['rows'])+')'
                if semantic_role in TEXT_FIELDS and '{{'+semantic_role+'}}' in t['pattern']:
                    from business_validation import alternatives
                    field=TEXT_FIELDS[semantic_role]
                    case[field]='('+'|'.join(dict.fromkeys(alternatives(previous_text)+[r['term'] for r in item['rows']]))+')'
                if semantic_role in TEXT_FIELDS:
                    semantic_template['pattern']=semantic_template['pattern'].replace(token,'{{'+semantic_role+'}}')
            t['pattern'] = SLOT.sub(lambda m: replacements.get(m[0],m[0]),t['pattern'])
            t['required_slots'] = [replacements.get(x,x) for x in t.get('required_slots',[])]
            if t.get('slot_bindings'):
                semantic_cases.append((t['id'], case, semantic_template))
        compiled.append(t)
    return dict(feature=f, semantic=semantic, templates=compiled, registry=registry,
                manifest=manifest, semantic_cases=semantic_cases, warnings=warnings)
