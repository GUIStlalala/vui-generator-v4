"""车控语义句式生成V4.1，Streamlit展示层；不包含新的生成算法。"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import time
import streamlit as st
from engine_bridge import engine,base,generate,diagnostics,OPERATIONS,preview_import,commit_import,validate
from config import create_store
from security import configured_code,authenticate,code_tag,local_preview_without_login
from ui_style import apply_styles, status_label, workspace_table
from exports import csv_bytes,excel_bytes,slot_rows
from slot_resolver import role_active,VERBS
from configuration_ui import reference,actions,legacy_sources
from slot_ui import feature_reference,action_references,extra_custom_slots,module_slots,template_bindings

ROOT=Path(__file__).resolve().parent

def mark(label,required=False):return label+(' :red[*]' if required else '')

def toast(message):st.session_state['notice']=message

def gate(store):
    if local_preview_without_login():return
    try:tag=code_tag()
    except ValueError as exc:st.error(str(exc));st.stop()
    valid=st.session_state.get('access_tag')==tag and time.time()<st.session_state.get('access_until',0)
    if not valid:
        st.session_state.pop('generation',None)
        st.title('车控语义句式生成')
        st.caption('请输入邀请者提供的访问码。')
        with st.form('login',clear_on_submit=True):
            code=st.text_input('访问码',type='password',key='access_input')
            submitted=st.form_submit_button('进入工具')
        if submitted:
            ok,message=authenticate(code,store)
            if ok:
                st.session_state['access_tag']=tag;st.session_state['access_until']=time.time()+8*3600
                st.rerun()
            else:st.error(message)
        st.stop()

def feature_widget_values(feature):
    values={'f_name':feature.get('feature_name',''),'f_object':feature.get('object_text',''),
        'f_attr':feature.get('attribute_text',''),'f_parameter':feature.get('parameter_type') if 'parameter_type' in feature else engine.parameter_of(feature),
        'f_category':feature.get('feature_category',''),'f_profile':feature.get('profile','档位调节'),
        'f_location':feature.get('with_location',False),'f_note':feature.get('assumption_note','模拟配置，未核实车型规范')}
    for field in ('location_slot','location_terms','value_slot','value_terms','delta_slot','delta_terms'):
        v=feature.get(field,'');values['f_'+field]=','.join(v) if isinstance(v,list) else v
    profile=engine.load_rules()['profiles'].get(values['f_profile'],{})
    for verb in ('up','down'):values['f_'+verb]=feature.get('verbs',{}).get(verb,profile.get(verb,''))
    for field in ('slot_bindings','custom_slots','action_overrides'):values['f_'+field]=copy.deepcopy(feature.get(field,{} if field=='action_overrides' else []))
    values['f_ui_sources']=legacy_sources(feature)
    values['f_action_manual']=feature.get('action_manual',[k for k,v in {**feature.get('verbs',{}),**feature.get('action_overrides',{})}.items() if str(v).strip()])
    values['f_action_overrides']={**profile,**feature.get('verbs',{}),**feature.get('action_overrides',{})}
    for op in OPERATIONS:values['op_'+op]=op in feature.get('operations',[])
    return values

def empty_feature():
    return dict(feature_name='',object_text='',attribute_text='',parameter_type=None,
        feature_category='',profile=None,with_location=False,operations=[],assumption_note='',
        verbs={'up':'','down':''},
        **{k:'' for k in ('location_slot','location_terms','value_slot','value_terms','delta_slot','delta_terms')})

def feature_widgets(feature):
    for key in list(st.session_state):
        if key.startswith('sb_'):del st.session_state[key]
    values=feature_widget_values(feature)
    for k,v in values.items():st.session_state[k]=v
    for role,mode in values['f_ui_sources'].items():st.session_state['sb_'+role+'_source']=mode
    for op,verb in VERBS.items():
        if verb in values['f_action_overrides']:st.session_state['sb_ACTION:'+op+'_words']=values['f_action_overrides'][verb]
    st.session_state['_draft_widget_values']=copy.deepcopy(values)
    st.session_state['_rendered_feature_keys']=[]
    st.session_state['_feature_form_checkpoint']=copy.deepcopy(
        values if feature.get('_revision') is not None else feature_widget_values(empty_feature()))
    st.session_state['loaded_feature_id']=feature.get('feature_id')
    st.session_state['loaded_feature_revision']=feature.get('_revision')
    st.session_state.pop('_confirm_clear_feature',None)
    st.session_state.pop('_show_business_validation',None)
    st.session_state.pop('_action_match_summary',None)
    st.session_state.pop('_action_match_undo',None)

def current_feature_widgets():
    draft=st.session_state.get('_draft_widget_values',{})
    rendered=st.session_state.get('_rendered_feature_keys',[])
    return {k:copy.deepcopy(st.session_state.get(k,draft.get(k,v)) if k in rendered else draft.get(k,v))
        for k,v in feature_widget_values(empty_feature()).items()}

def clear_feature():
    # Callback runs before widgets are rendered; only the current draft is reset.
    feature_widgets(empty_feature())
    toast('已清空当前配置；已保存配置、模板及上次生成结果均已保留。')

def request_clear_feature():
    baseline=st.session_state.get('_feature_form_checkpoint',feature_widget_values(empty_feature()))
    if current_feature_widgets()!=baseline:
        st.session_state['_confirm_clear_feature']=True
    else:clear_feature()

def cancel_clear_feature():
    st.session_state.pop('_confirm_clear_feature',None)

def preset_changed():
    p=engine.load_rules()['profiles'].get(st.session_state['f_profile'],{})
    st.session_state['f_up']=p.get('up','');st.session_state['f_down']=p.get('down','')
    words=st.session_state.get('f_action_overrides',{})
    for k,v in p.items():
        if k not in st.session_state.get('f_action_manual',[]):words[k]=v
    st.session_state['f_action_overrides']=words
    for key in list(st.session_state):
        if key.startswith('sb_ACTION:') and key.endswith('_words'):del st.session_state[key]
    for op,verb in VERBS.items():st.session_state['sb_ACTION:'+op+'_words']=words.get(verb,'')

def match_current_actions(store):
    from action_matching import match_actions
    undo=st.session_state.pop('_action_match_undo',{})
    if undo:
        restored=0
        for role,record in undo.items():
            if not st.session_state.get('op_'+role[7:],False):continue
            if action_match_state(role)!=record.get('after'):continue
            bindings=st.session_state['f_slot_bindings']
            bindings[:]=[b for b in bindings if b['role']!=role]
            bindings.extend(copy.deepcopy(record['before']['bindings']))
            sources=st.session_state['f_ui_sources']
            if record['before']['source'] is None:sources.pop(role,None)
            else:sources[role]=record['before']['source']
            for key in list(st.session_state):
                if key.startswith('sb_'+role+'_'):del st.session_state[key]
            for key,value in record['before']['widgets'].items():st.session_state[key]=copy.deepcopy(value)
            restored+=1
        st.session_state.pop('_action_match_summary',None)
        toast(f'已撤销 {restored} 项自动匹配；主动修改的配置已保留。')
        return
    context=dict(feature_name=st.session_state['f_name'].strip(),feature_category=st.session_state['f_category'].strip(),operations=[op for op in OPERATIONS if st.session_state['op_'+op]])
    before={('ACTION:'+op):action_match_state('ACTION:'+op) for op in context['operations']}
    bindings,sources,summary=match_actions(context,store.slot_library(),st.session_state.get('f_slot_bindings',[]),st.session_state.get('f_ui_sources',{}),st.session_state.get('f_action_overrides',{}),st.session_state.get('f_action_manual',[]))
    st.session_state['f_slot_bindings']=bindings;st.session_state['f_ui_sources']=sources
    for op in context['operations']:
        role='ACTION:'+op
        for key in list(st.session_state):
            if key.startswith('sb_'+role+'_'):del st.session_state[key]
        st.session_state['sb_'+role+'_source']=sources[role]
    st.session_state['_action_match_summary']=summary
    if any(item['status']=='已匹配' for item in summary):
        st.session_state['_action_match_undo']={role:dict(before=value) for role,value in before.items()
            if value['bindings']!=[b for b in bindings if b['role']==role] or value['source']!=sources.get(role)}
    else:toast('本次未自动匹配到新槽位，请查看匹配摘要并按需手动选择。')


def action_match_state(role):
    verb=VERBS[role[7:]]
    return dict(bindings=copy.deepcopy([b for b in st.session_state.get('f_slot_bindings',[]) if b['role']==role]),
        source=st.session_state.get('f_ui_sources',{}).get(role),
        words=st.session_state.get('f_action_overrides',{}).get(verb),
        manual=verb in st.session_state.get('f_action_manual',[]),
        widgets={k:copy.deepcopy(st.session_state[k]) for k in st.session_state if k.startswith('sb_'+role+'_')})


def module_generate(store):
    st.header('新增功能并生成')
    samples=base.read_json(ROOT/'vendor/演示输入_仅模拟.json')
    restoring=not st.session_state.get('_feature_page_active',False)
    for key,value in st.session_state.get('_draft_widget_values',{}).items():
        if restoring or key not in st.session_state.get('_rendered_feature_keys',[]) or key not in st.session_state:
            st.session_state[key]=copy.deepcopy(value)
    st.session_state['_feature_page_active']=True
    if 'f_name' not in st.session_state:feature_widgets(empty_feature())
    if 'f_ui_sources' not in st.session_state:st.session_state['f_ui_sources']=legacy_sources(st.session_state.get('draft_feature',{}))
    if restoring:
        for role,mode in st.session_state['f_ui_sources'].items():st.session_state['sb_'+role+'_source']=mode
        for op,verb in VERBS.items():
            if verb in st.session_state.get('f_action_overrides',{}):st.session_state['sb_ACTION:'+op+'_words']=st.session_state['f_action_overrides'][verb]
    library=store.slot_library()
    bindings=copy.deepcopy(st.session_state.get('f_slot_bindings',[]))
    with st.container(key='feature_toolbar'):
        guide, saved_area, clear = st.columns([4, 4, 2])
    with guide.expander('使用说明与填写示例',expanded=False):
        st.caption('规则模板与功能配置组合生成。示例及词表均为模拟，不代表真实车型规范。')
        st.markdown('1. 填写功能信息，选择参数类型和动作规则预设。\n'
                    '2. 按真实支持能力勾选操作，再填写对应槽位及候选词。\n'
                    '3. 点击生成后，切换到“生成结果展示”查看、复制或导出。')
        st.caption('槽位用 <方位> 等形式填写；候选词用逗号分隔。动作词可用 | 分隔多个说法。')
        a,b=st.columns([3,1])
        sample=a.selectbox('模拟示例',[s['feature_name'] for s in samples],help='选择后点击加载，不会自动覆盖你的输入。')
        if b.button('加载模拟示例',width='stretch'):
            feature_widgets(next(s for s in samples if s['feature_name']==sample));st.rerun()
    clear.button('清空配置',icon=':material/backspace:',type='secondary',width='stretch',on_click=request_clear_feature,
        help='仅清空当前表单，不删除已保存配置、模板或上次生成结果。')
    if st.session_state.get('_confirm_clear_feature'):
        st.warning('当前有未保存的配置内容，确认清空？已保存配置、模板及上次生成结果不会被删除。')
        a,b=st.columns(2)
        a.button('确认清空',on_click=clear_feature,width='stretch')
        b.button('继续编辑',on_click=cancel_clear_feature,width='stretch')
    saved=store.features();lookup={f['feature_id']:f for f in saved}
    with saved_area.expander('已保存的功能配置',expanded=False):
        if saved:
            fid=st.selectbox('选择保存配置',list(lookup),format_func=lambda k:lookup[k]['feature_name']+' · '+k)
            if st.button('加载保存配置'):
                feature_widgets(lookup[fid]);st.rerun()
            confirm=st.checkbox('确认删除所选保存配置',key='delete_feature_confirm')
            if st.button('删除配置',disabled=not confirm):
                try:store.delete_feature(fid,lookup[fid]['_revision']);toast('已删除保存配置');st.rerun()
                except ValueError as exc:st.error(str(exc))
        else:st.info('尚无已保存的功能。')
    st.caption('红色 * 为必填项；必填提示随操作选择变化。')
    st.subheader('基础功能信息')
    with st.container(border=True, key='feature_basics'):
        name_column, note_column = st.columns(2)
        name_column.text_input(mark('功能名称',True),key='f_name',placeholder='如：座椅加热挡位',
            help='用于保存及指定功能匹配。例如：座椅通风挡位（模拟）。')
        note_column.text_input('配置来源或模拟说明',key='f_note',placeholder='如：模拟配置，未核实车型规范',
            help='写清实际资料来源或模拟假设。')
    st.subheader('语义要素配置')
    operation_area=st.container(border=True, key='feature_ops')
    object_area=st.container(border=True, key='feature_object')
    attribute_area=st.container(border=True, key='feature_params')
    st.subheader('高级配置')
    advanced_area=st.container(border=True, key='feature_advanced')
    # Render dependency widgets first, while containers determine their visible order.
    with advanced_area:
        left,right=st.columns(2)
        left.text_input('功能类别',key='f_category',placeholder='如：座椅',
            help='例如：座椅。类别专用模板按完整文字匹配。')
        right.selectbox(mark('动作规则预设',True),list(engine.load_rules()['profiles']),index=None,
            placeholder='请选择动作规则预设',key='f_profile',on_change=preset_changed,
            help='只提供动作词，不推断车型支持的操作。')
        custom=extra_custom_slots(st.session_state.get('f_custom_slots',[])) if library else []
    sources=copy.deepcopy(st.session_state['f_ui_sources'])
    overrides=copy.deepcopy(st.session_state.get('f_action_overrides',{}))
    with operation_area:
        st.markdown('#### 操作配置')
        st.markdown('支持操作 :red[*]（至少一项）')
        with st.container(key='feature_ops_options'):
            columns=st.columns(3)
            for i,(op,label) in enumerate(OPERATIONS.items()):
                columns[i%3].checkbox(label,key='op_'+op,help=op+'：仅生成所勾选操作的适用模板。')
        ops=[op for op in OPERATIONS if st.session_state['op_'+op]]
        ref_context=dict(feature_name=st.session_state['f_name'],feature_category=st.session_state['f_category'],parameter_type=st.session_state['f_parameter'],profile=st.session_state['f_profile'],operations=ops)
        undo=st.session_state.get('_action_match_undo',{})
        undo={role:record for role,record in undo.items() if role[7:] in ops}
        st.session_state['_action_match_undo']=undo
        st.button('已匹配 · 点击撤销' if undo else '一键匹配通用槽位',key='batch_match',icon=':material/bolt:',type='primary' if undo else 'secondary',disabled=not ops,on_click=match_current_actions,args=(store,),help='撤销本次自动匹配时，保留主动修改的配置。')
        for item in st.session_state.get('_action_match_summary',[]):st.caption(OPERATIONS[item['operation']]+'：'+item['status']+(' '+item.get('slot','')))
        actions(library,bindings,sources,ref_context,overrides,st.session_state.get('f_action_manual',[]),engine.load_rules()['profiles'].get(st.session_state['f_profile'],{}))
    with object_area:
        st.markdown('#### 对象配置')
        with st.container(key='feature_object_fields'):
            object_column,location_column=st.columns(2)
        with object_column:
            st.markdown('##### 控制对象')
            object_mode=reference(library,'OBJECT','控制对象',bindings,sources,ref_context,'自定义')
            if object_mode=='自定义':
                st.text_input(mark('控制对象',True),key='f_object',placeholder='如：座椅加热，或 (座椅加热|座椅加温)',help='要控制的对象；多个表达用 | 分隔。')
        with location_column:
            st.markdown('##### 附加方位')
            location_mode=reference(library,'LOCATION','附加方位',bindings,sources,ref_context,'无',optional=True)
            location=location_mode!='无';location_ref=location_mode=='通用槽位'
            if location_mode=='自定义':
                st.text_input(mark('位置槽位',True),key='f_location_slot',placeholder='如：<方位>')
                st.text_input(mark('位置候选词',True),key='f_location_terms',placeholder='如：主驾,副驾,后排左侧')
    with attribute_area:
        st.markdown('#### 属性与参数配置')
        with st.container(key='feature_parameter_fields'):
            attribute_column,parameter_column=st.columns(2)
        with attribute_column:
            attr_mode=reference(library,'ATTRIBUTE','控制属性',bindings,sources,ref_context,'无',optional=True)
            if attr_mode=='自定义':st.text_input('控制属性',key='f_attr',placeholder='如：挡位、温度',help='描述对象尚未包含的控制量；对象已含该属性时避免重复。')
        parameter_column.selectbox(mark('参数类型',True),engine.PARAMETERS[1:],index=None,placeholder='请选择参数类型',key='f_parameter',help='用于匹配模板的参数类型，与动作预设独立。')
        value_ref=delta_ref=False
        if 'ABS_SET' in ops:
            value_mode=reference(library,'VALUE','目标值',bindings,sources,ref_context,'自定义')
            value_ref=value_mode=='通用槽位'
            if not value_ref:
                left,right=st.columns(2)
                left.text_input(mark('目标值槽位',True),key='f_value_slot',placeholder='如：<温度值>')
                right.text_input(mark('允许目标值',True),key='f_value_terms',placeholder='如：24度')
        if set(ops)&{'DELTA_UP','DELTA_DOWN'}:
            delta_mode=reference(library,'DELTA','变化量',bindings,sources,ref_context,'自定义')
            delta_ref=delta_mode=='通用槽位'
            if not delta_ref:
                left,right=st.columns(2)
                left.text_input(mark('变化量槽位',True),key='f_delta_slot',placeholder='如：<温差>')
                right.text_input(mark('允许变化量',True),key='f_delta_terms',placeholder='如：2度')
    f={'feature_name':st.session_state['f_name'].strip(),'object_text':st.session_state.get('f_object','').strip() if object_mode=='自定义' else '',
       'attribute_text':st.session_state.get('f_attr','').strip() if attr_mode=='自定义' else '','parameter_type':st.session_state['f_parameter'],
       'feature_category':st.session_state['f_category'].strip(),'profile':st.session_state['f_profile'],
       'with_location':location,'operations':ops,'assumption_note':st.session_state['f_note'],
       'verbs':{VERBS[op]:overrides.get(VERBS[op],'') for op in ops if sources['ACTION:'+op]=='自定义'},'ui_sources':sources,'action_manual':st.session_state.get('f_action_manual',[])}
    for field in ('location_slot','location_terms','value_slot','value_terms','delta_slot','delta_terms'):
        needed=location if field.startswith('location') else 'ABS_SET' in ops if field.startswith('value') else bool(set(ops)&{'DELTA_UP','DELTA_DOWN'})
        f[field]=st.session_state.get('f_'+field,'').strip() if needed else ''
    if library:
        f['slot_bindings']=[b for b in bindings if role_active(b['role'],f)];f['custom_slots']=custom;f['action_overrides']=overrides
        # Only custom actions are submitted; inactive overrides stay in the editor draft.
        st.session_state['f_slot_bindings']=copy.deepcopy(bindings)
        for field in ('custom_slots','action_overrides'):st.session_state['f_'+field]=copy.deepcopy(f[field])
    st.session_state['f_ui_sources']=copy.deepcopy(sources)
    st.session_state['f_action_overrides']=copy.deepcopy(overrides)
    st.session_state['f_location']=location
    # 保存隐藏字段的值，避免Streamlit换页或隐藏控件自动清理其状态。
    st.session_state['draft_feature']=copy.deepcopy(f)
    dynamic={'f_location_slot','f_location_terms','f_value_slot','f_value_terms',
        'f_delta_slot','f_delta_terms','f_up','f_down'}
    rendered=set(feature_widget_values(empty_feature()))-dynamic-{'f_object','f_attr'}
    if object_mode=='自定义':rendered.add('f_object')
    if attr_mode=='自定义':rendered.add('f_attr')
    if location and not location_ref:rendered.update(('f_location_slot','f_location_terms'))
    if 'ABS_SET' in ops and not value_ref:rendered.update(('f_value_slot','f_value_terms'))
    if set(ops)&{'DELTA_UP','DELTA_DOWN'} and not delta_ref:rendered.update(('f_delta_slot','f_delta_terms'))
    st.session_state['_rendered_feature_keys']=list(rendered)
    st.session_state['_draft_widget_values']=current_feature_widgets()
    for role,record in st.session_state.get('_action_match_undo',{}).items():
        if 'after' not in record:record['after']=action_match_state(role)
    st.subheader('生成操作')
    with st.container(border=True, key='feature_generate'):
        try:report=validate(f,store)
        except ValueError as exc:st.error(str(exc));st.stop()
        if any(issue['code']=='SLOT_REFERENCE_INVALID' for issue in report['errors']):
            with st.expander('槽位引用检查明细（本次实际提交）'):
                details=[]
                for b in f.get('slot_bindings',[]):
                    details.append({'字段':b['role'],'资源ID':b.get('slot_id') or '未选择','固定版本':str(b.get('revision') or '未选择'),
                                    '取值方式':b.get('mode') or '尚未选择','允许标准值':str(b.get('allowed_standard_ids',[]))})
                st.dataframe(details,hide_index=True,width='stretch')
                for issue in report['errors']:
                    if issue.get('reference'):st.json(issue['reference'])
        showed=st.session_state.get('_show_business_validation',False)
        if showed:
            for issue in report['errors']:
                st.error(issue['code']+'：'+issue['message']+' '+issue['suggestion'])
        for issue in report['warnings']:
            st.warning(issue['code']+'：'+issue['message']+' '+issue['suggestion'])
        a,b=st.columns(2)
        if a.button('保存功能配置',icon=':material/save:',width='stretch'):
            try:
                if report['errors']:
                    st.session_state['_show_business_validation']=True
                    if not showed:
                        for issue in report['errors']:st.error(issue['code']+'：'+issue['message']+' '+issue['suggestion'])
                    raise ValueError('当前配置未通过校验，未保存。')
                expected=st.session_state.get('loaded_feature_revision') if base.feature_fingerprint(f)==st.session_state.get('loaded_feature_id') else None
                fid,rev=store.save_feature(f,expected);st.session_state['loaded_feature_id']=fid;st.session_state['loaded_feature_revision']=rev
                st.session_state['_feature_form_checkpoint']=current_feature_widgets()
                st.success('功能配置已持久保存')
            except ValueError as exc:st.error(str(exc))
        if b.button('生成全部通用句式',icon=':material/play_arrow:',type='primary',width='stretch'):
            if report['errors']:
                st.session_state['_show_business_validation']=True
                if not showed:
                    for issue in report['errors']:st.error(issue['code']+'：'+issue['message']+' '+issue['suggestion'])
                st.session_state['generation_blocked']=True
                st.error('本次配置未通过校验，未生成新结果。')
                if st.session_state.get('generation'):
                    st.warning('上次有效结果已保留，但并非本次生成；可在“生成结果展示”查看。')
                return
            try:
                templates=store.all()
                class Snapshot:
                    def all(self):return templates
                    def slot_library(self):return library
                result=generate(f,Snapshot())
                if result['errors']:
                    st.session_state['generation_blocked']=True
                    if st.session_state.get('generation'):st.warning('上次有效结果已保留，但并非本次生成。')
                    for msg in result['errors']:st.error(msg)
                else:
                    st.session_state.pop('generation_blocked',None)
                    st.session_state['generation']={'feature':f,'result':result,'templates':templates,'diagnostics':diagnostics(f,templates,library)}
                    st.success(f"生成 {result['summary']['generated']} 条句式。请切换到“生成结果展示”查看、复制或导出。")
            except (ValueError,KeyError) as exc:st.error(str(exc))

def template_fields(t,prefix,store=None):
    name=st.text_input(mark('模板名称',True),value=t.get('name',''),key=prefix+'name',help='用于管理和识别模板。')
    st.caption('结构沿用V3.1：<>必选槽位，()必选组，[]可选，|或。下列组件是既有内部填充标记，最终输出会替换。')
    components={'对象':'OBJECT','动作':'ACTION','属性':'ATTRIBUTE','位置':'LOCATION','目标值':'VALUE','变化量':'DELTA'}
    def insert(key):st.session_state[prefix+'pattern']=st.session_state.get(prefix+'pattern',t.get('pattern',''))+'{{'+key+'}}'
    cols=st.columns(6)
    for col,(label,key) in zip(cols,components.items()):col.button('插入'+label,key=prefix+'insert_'+key,on_click=insert,args=(key,))
    pattern=st.text_area(mark('句式结构',True),value=t.get('pattern',''),key=prefix+'pattern',help='例如：(请){{LOCATION}}{{OBJECT}}{{ATTRIBUTE}}{{ACTION}}[一点]')
    a,b=st.columns(2)
    operation=a.selectbox(mark('适用操作',True),list(OPERATIONS),index=list(OPERATIONS).index(t.get('operation','REL_UP')),format_func=lambda k:OPERATIONS[k]+' / '+k,key=prefix+'operation')
    parameter=b.selectbox(mark('模板参数类型',True),engine.PARAMETERS,index=engine.PARAMETERS.index(t.get('parameter_type','通用')),key=prefix+'parameter',help='通用匹配所有具体参数类型。')
    scope=a.selectbox(mark('适用范围',True),engine.SCOPES,index=engine.SCOPES.index(t.get('scope','通用')),key=prefix+'scope')
    scope_value=b.text_input(mark('范围值',scope!='通用'),value=t.get('scope_value',''),key=prefix+'scope_value',help='类别或指定功能的完整名称。通用时留空。')
    required=st.text_input('必要槽位',value=','.join(t.get('required_slots',[])),key=prefix+'required',help='逗号分隔 LOCATION、VALUE、DELTA 或具体<方位>；结构中引用的槽位也会自动检查。')
    note=st.text_input('模板说明',value=t.get('note',''),key=prefix+'note',help='注明模板用途、来源或模拟假设。')
    bindings=template_bindings(store.slot_library() if store else None,t,prefix,operation)
    result=dict(name=name.strip(),pattern=pattern.strip(),operation=operation,parameter_type=parameter,scope=scope,scope_value=scope_value.strip(),required_slots=engine.terms(required),note=note.strip())
    if bindings:result['slot_bindings']=bindings
    elif t.get('slot_bindings'):result['slot_bindings']=[]
    return result

def template_table(items):
    return [{'模板ID':t['id'],'名称':t['name'],'状态':t['status'],'句式结构':t['pattern'],'操作':OPERATIONS[t['operation']],
       '参数类型':t['parameter_type'],'范围':t['scope'],'范围值':t['scope_value'],'必要槽位':','.join(t['required_slots']),'版本':t['revision']} for t in items]

def module_templates(store):
    st.header('句式模板管理')
    st.caption('新增默认待审核；编辑后重新审核。启用后，符合条件的模板自动参与后续生成。')
    mode=st.radio('模板操作',['查看及编辑','手动新增','Excel批量导入'],horizontal=True,key='template_mode')
    if mode=='查看及编辑':
        with st.container(border=True, key='card_templates_list'):
            st.subheader('模板列表')
            a,b,refresh=st.columns([2,2,1],vertical_alignment='bottom')
            op=a.selectbox('按操作筛选',['全部']+list(OPERATIONS),format_func=lambda k:k if k=='全部' else OPERATIONS[k])
            status=b.selectbox('按状态筛选',['全部']+list(engine.STATES))
            if refresh.button('刷新模板列表',icon=':material/refresh:',width='stretch'):
                st.session_state.pop('editing_template',None);st.session_state.pop('_display_template',None);st.rerun()
            items=store.all('' if op=='全部' else op,'' if status=='全部' else status)
            workspace_table(template_table(items),status='状态',widths={'句式结构':360,'模板ID':120,'名称':140,'状态':95,'版本':64})
        if not items:st.info('没有符合筛选条件的模板');return
        with st.container(border=True, key='card_templates_detail'):
            lookup={t['id']:t for t in items}
            tid=st.selectbox('选择模板',list(lookup),format_func=lambda k:lookup[k]['name']+' · '+k)
            fresh=lookup[tid]
            if st.session_state.get('_display_template',{}).get('id')!=tid:
                st.session_state['_display_template']=copy.deepcopy(fresh)
            t=st.session_state['_display_template']
            status_label(t['status'])
            if fresh['revision']!=t['revision']:st.warning('此模板已由其他体验者更新，请刷新模板列表再操作。')
            with st.expander('模板详情与历史',expanded=False):st.json(t)
            # 状态操作绑定当前显示版本，旧编辑窗口的变更不会覆盖别人更新。
            target=st.selectbox('目标状态',engine.STATES,index=engine.STATES.index(t['status']),key='target_state_'+tid)
            reviewed=st.checkbox('我已审核结构、适用条件和业务合理性',key='review_'+tid)
            if st.button('更新模板状态',disabled=target=='已启用' and not reviewed):
                try:
                    store.set_status(tid,target,t['revision']);st.session_state.pop('_display_template',None);toast('模板状态已更新');st.rerun()
                except ValueError as exc:st.error(str(exc))
            if st.button('打开编辑'):
                st.session_state['editing_template']=copy.deepcopy(t)
            editing=st.session_state.get('editing_template')
            if editing and editing['id']==tid:
                st.subheader('编辑模板')
                st.caption('保存后回到待审核；保留原模板ID和历史。')
                changes=template_fields(editing,'edit_'+tid+'_'+str(editing['revision'])+'_',store)
                if st.button('校验并保存编辑',type='primary',icon=':material/save:'):
                    try:
                        store.update(tid,changes,editing['revision']);st.session_state.pop('editing_template',None);st.session_state.pop('_display_template',None);toast('已保存编辑，待重新审核');st.rerun()
                    except ValueError as exc:st.error(str(exc))
    elif mode=='手动新增':
        with st.container(border=True, key='card_templates_add'):
            fields=template_fields({},'new_',store)
            if st.button('校验并新增为待审核',type='primary'):
                try:tid=store.add(fields);st.success('已保存为待审核：'+tid)
                except ValueError as exc:st.error(str(exc))
    else:
        st.download_button('下载固定Excel样表',(ROOT/'样表/模板导入样表.xlsx').read_bytes(),file_name='模板导入样表.xlsx')
        upload=st.file_uploader('上传模板Excel',type=['xlsx'],help='固定八列，最多500条、5MB。先解析预览，再确认保存。')
        digest=hashlib.sha256(upload.getvalue()).hexdigest() if upload else ''
        if st.session_state.get('import_digest')!=digest:st.session_state.pop('import_preview',None)
        if st.button('解析并校验',disabled=upload is None):
            try:
                if upload.size>5_000_000:raise ValueError('文件超过5MB')
                with tempfile.TemporaryDirectory() as td:
                    path=Path(td)/'import.xlsx';path.write_bytes(upload.getvalue())
                    preview=preview_import(path,store)
                st.session_state['import_preview']=preview;st.session_state['import_digest']=digest
            except ValueError as exc:st.error(str(exc))
        preview=st.session_state.get('import_preview')
        if preview:
            st.dataframe([{'Excel行':r['row'],**r['template'],'校验':'；'.join(r['errors']) or '通过'} for r in preview],hide_index=True)
            invalid=any(r['errors'] for r in preview)
            if invalid:st.error('预览存在错误，整批未保存。请修改Excel后重新上传。')
            if st.button('确认整批保存为待审核',disabled=invalid):
                try:ids=commit_import(preview,store);st.session_state.pop('import_preview',None);st.success(f'已保存 {len(ids)} 条待审核模板')
                except ValueError as exc:st.error(str(exc))

def module_results(store):
    st.header('生成结果展示')
    data=st.session_state.get('generation')
    if not data:st.info('请先在“新增功能并生成”中生成句式。');return
    if st.session_state.get('generation_blocked'):
        st.warning('本次生成被校验拦截。以下展示的是上次有效结果，并非本次生成。')
    f,r=data['feature'],data['result'];s=r['summary']
    for issue in r.get('warnings',[]):
        st.warning(issue['code']+'：'+issue['message']+' '+issue['suggestion'])
    snapshot={t['id']:t['revision'] for t in data['templates']}
    if {t['id']:t['revision'] for t in store.all()}!=snapshot:st.warning('模板库已更新；以下为上次生成的快照，请重新生成以使用最新模板。')
    a,b,c=st.columns(3);a.metric('候选句式',s['generated'],border=True);b.metric('静态通过',s.get('static_pass',0),border=True);c.metric('操作种类',s['operation_count'],border=True)
    with st.expander('输入功能配置'):st.json(f)
    selected=[t for t in data['templates'] if t['id'] in s.get('matched_template_ids',[])]
    with st.expander('匹配到的模板'):workspace_table(template_table(selected),status='状态')
    if s.get('unmatched_operations'):st.warning('没有适用的已启用模板：'+','.join(OPERATIONS[k] for k in s['unmatched_operations']))
    with st.container(border=True, key='card_result_list'):
        st.subheader('候选句式')
        workspace_table([{'候选句式':row['vui_sentence'],'模板ID':row['template_id'],'操作':row['operation_name'],
            '静态检查':'通过' if row['status']=='STATIC_PASS' else '存在问题','问题说明':row['problem'],
            '示例说法':row['sample_utterance']} for row in r['results']],status='静态检查',widths={'候选句式':420,'静态检查':100,'问题说明':160,'示例说法':240})
        st.caption('复制按钮在下方句式块右上角。静态通过不代表真实车型或NLU验收。')
        with st.container(key='result_text'):
            st.code('\n'.join(row['vui_sentence'] for row in r['results']),language=None)
    with st.expander('本次实际引用的槽位与词表',expanded=bool(r.get('slot_manifest'))):
        rows=slot_rows(r)
        if rows:workspace_table([{k:v for k,v in row.items() if k not in ('资源ID','标准值ID')} for row in rows],height=min(240,34*(len(rows)+1)+3))
        else:st.caption('本次句式未使用槽位。')
    a,b=st.columns(2)
    a.download_button('导出CSV',csv_bytes(r),icon=':material/download:',file_name='候选句式.csv',mime='text/csv')
    b.download_button('导出Excel',excel_bytes(r,f),icon=':material/download:',file_name='候选句式.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    with st.expander('模板匹配与排除提示'):st.dataframe(data['diagnostics'],hide_index=True)

def main():
    st.set_page_config(page_title='车控语义句式生成 V4.1',layout='wide')
    try:
        if not local_preview_without_login():configured_code()  # 线上及普通启动保留访问验证。
        store=create_store()
    except (ValueError,OSError) as exc:st.error(str(exc));st.stop()
    apply_styles()
    gate(store)
    st.sidebar.title('车控语义句式生成')
    page=st.sidebar.radio('功能模块',['新增功能并生成','生成结果展示','句式模板管理','通用槽位管理'],key='page',label_visibility='collapsed')
    if not local_preview_without_login() and st.sidebar.button('退出访问'):
        for k in list(st.session_state):del st.session_state[k]
        st.rerun()
    if st.session_state.get('notice'):st.success(st.session_state.pop('notice'))
    if page!='新增功能并生成':st.session_state['_feature_page_active']=False
    if page=='新增功能并生成':module_generate(store)
    elif page=='句式模板管理':module_templates(store)
    elif page=='生成结果展示':module_results(store)
    else:module_slots(store)

if __name__=='__main__':main()
