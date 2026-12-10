"""Small Streamlit controls for the local B01/B02 workflow."""
import copy
import streamlit as st
from ui_style import status_label, workspace_table
from slot_library import CATEGORIES, STATES
from slot_resolver import effective, VERBS


def binding_picker(library, role, existing, key, feature=None, restrict=True, fixed_id=None, compact=False):
    expected='方位类' if role=='LOCATION' else '数值类' if role in ('VALUE','DELTA') else '动作类' if role.startswith('ACTION:') else None
    all_items=library.all()
    choices={d['id']:d for d in all_items if d['status']=='已启用' and (d['category'] in ('特定业务类','界面类') if role in ('OBJECT','ATTRIBUTE') else not expected or d['category']==expected)}
    if existing and existing.get('slot_id'):
        try:
            pinned=library.version(existing['slot_id'],existing['revision'])
            choices.setdefault(pinned['id'],pinned)
        except ValueError:
            choices.setdefault(existing['slot_id'],dict(id=existing['slot_id'],name='失效引用：'+existing['slot_id']))
    if fixed_id:choices={fixed_id:choices[fixed_id]}
    options=([None] if not fixed_id else [])+list(choices)
    selected=st.selectbox('选择通用槽位',options,index=options.index(existing.get('slot_id')) if existing and existing.get('slot_id') in options else 0,
                          format_func=lambda sid:'请选择槽位' if sid is None else choices[sid]['name'],key=key+'resource')
    if selected is None:
        st.caption('尚未选择资源；请完成此处选择后再保存或生成。')
        return dict(role=role,selection_pending=True)
    if existing and existing.get('slot_id')!=selected:existing=None
    current=next((d for d in all_items if d['id']==selected),None)
    if current is None:
        st.warning(f'该资源不存在：{selected}，固定版本 {(existing or {}).get("revision")}；请在上方重新选择。')
        return existing
    revision=existing['revision'] if existing and existing.get('slot_id')==selected else current['revision']
    if revision!=current['revision']:
        st.caption(f'固定引用 v{revision}；最新 v{current["revision"]}（{current["status"]}）')
        if current['status']=='已启用' and st.button('升级到最新版本',key=key+'upgrade'):
            revision=current['revision']
    try:d=library.version(selected,revision)
    except ValueError as exc:
        st.warning(str(exc)+'；请重新选择或显式升级，不会自动替换版本。')
        return dict(existing,role=role)
    st.caption(f'{d["name"]} · 固定版本 v{revision}；资源更新不会自动改变本次引用。')
    if current['status']!='已启用':st.warning('当前资源已停用或回到草稿；已启用的固定旧版本仍可使用。')
    mode='all'
    allowed=[]
    standard_ids={r['standard_id'] for r in d['rows']}
    single_complete=len(standard_ids)==1 and (not existing or existing.get('mode')=='all' or set(existing.get('allowed_standard_ids',[]))==standard_ids)
    if restrict and compact and single_complete:
        if existing and existing.get('mode')=='include':mode='include';allowed=list(existing['allowed_standard_ids'])
        st.caption('仅一个标准值，引用全部对应候选词。')
    if restrict and not (compact and single_complete):
        mode_label=st.radio('功能允许取值',['使用全部标准值','仅使用所选标准值'],index=1 if existing and existing.get('mode')=='include' else 0,
                            key=key+f'mode_{selected}_{revision}',horizontal=True)
        if mode_label=='仅使用所选标准值':
            mode='include'
            standards={r['standard_id']:r['standard'] for r in d['rows'] if r['standard_id']}
            default=[sid for sid in (existing or {}).get('allowed_standard_ids',[]) if sid in standards]
            lost=set((existing or {}).get('allowed_standard_ids',[]))-set(standards)
            if lost:st.warning('部分原标准值在所选版本中不存在，请重新选择；不会改为完整词表。')
            allowed=st.multiselect('允许的标准值',list(standards),default=default,format_func=standards.get,key=key+f'values_{selected}_{revision}')
    b=dict(role=role,slot_id=selected,revision=revision,mode=mode,allowed_standard_ids=allowed)
    try:
        item=effective(b,library,feature or {})
        st.caption('实际输出：'+item['name']+('（自动派生，无需单独维护）' if item['derived'] else ''))
        workspace_table([{'候选词':r['term'],'标准值':r['standard']} for r in item['rows']],height=min(210,35*(len(item['rows'])+1)+3) if compact else 'auto')
    except ValueError as exc:st.info(str(exc))
    return b


def feature_reference(library, role, label, bindings, feature, compact=False):
    old=next((b for b in bindings if b['role']==role),None)
    mode=st.radio(label+'来源',['自定义','通用槽位'],index=1 if old else 0,horizontal=True,key='sb_'+role+'_source')
    bindings[:]=[b for b in bindings if b['role']!=role]
    if mode=='通用槽位':
        if role in ('OBJECT','ATTRIBUTE'):st.caption('此处引用优先于上方自定义文本；上方文本可留空。实际参与生成的词表如下。')
        bindings.append(binding_picker(library,role,old,'sb_'+role+'_',feature,compact=compact))
    return mode=='通用槽位'


def action_references(library, bindings, feature, overrides, compact=False):
    from engine_bridge import OPERATIONS, engine
    profiles=engine.load_rules()['profiles'].get(feature.get('profile'),{})
    with st.expander('动作表达与通用槽位',expanded=any(b['role'].startswith('ACTION:') for b in bindings)):
        st.caption('沿用现有配置：优先原手填动作词，否则使用预设。选择通用槽位后，不叠加预设词组。')
        for op in feature['operations']:
            role='ACTION:'+op
            old=next((b for b in bindings if b['role']==role),None)
            verb=VERBS[op]
            mode=st.selectbox(OPERATIONS[op]+'动作来源',['沿用现有配置','自定义动作词','通用槽位'],index=2 if old else 1 if verb in overrides else 0,key='sb_'+role+'_source')
            bindings[:]=[b for b in bindings if b['role']!=role]
            if mode=='通用槽位':
                st.caption('该操作使用所选槽位词表，无需另填动作词。')
                bindings.append(binding_picker(library,role,old,'sb_'+role+'_',feature,compact=compact))
                overrides.pop(verb,None)
            elif mode=='自定义动作词':
                overrides[verb]=st.text_input(OPERATIONS[op]+'自定义动作词',value=overrides.get(verb,feature.get('verbs',{}).get(verb,profiles.get(verb,''))),key='sb_'+role+'_words')
            else:overrides.pop(verb,None)


def extra_custom_slots(existing):
    with st.expander('额外自定义槽位（对象、属性或模板引用）'):
        st.caption('每行一个候选词。标准值留空按候选词本身记录，不做同义归并；修改仅作用于当前功能。')
        rows=[{'槽位名称':d['name'],'候选词':r['term'],'标准值':r.get('standard','')} for d in existing for r in d['rows']]
        edited=st.data_editor(rows or [{'槽位名称':'','候选词':'','标准值':''}],num_rows='dynamic',key='sb_custom_editor',hide_index=True,width='stretch')
    grouped={}
    for r in edited:
        if any(str(v or '').strip() for v in r.values()):
            grouped.setdefault(str(r.get('槽位名称') or '').strip(),[]).append(dict(term=str(r.get('候选词') or '').strip(),standard=str(r.get('标准值') or '').strip() or str(r.get('候选词') or '').strip()))
    return [dict(name=name,rows=rows) for name,rows in grouped.items()]


def module_slots(store):
    st.header('通用槽位管理')
    library=store.slot_library()
    if library is None:
        st.info('此数据库尚未启用本地槽位库。请先备份并执行本地副本迁移验证；线上数据库不在本轮迁移范围。')
        return
    all_items=library.all()
    st.caption('资源集中维护；引用固定版本。编辑会产生新版，已保存功能和模板不会自动升级。')
    with st.container(border=True, key='card_slots_list'):
        st.subheader('槽位资源')
        filters, operations = st.columns([2,3])
        category=filters.selectbox('按槽位类别筛选',['全部']+list(CATEGORIES))
        mode=operations.radio('槽位操作',['查看及编辑','新增槽位'],horizontal=True,key='sl_mode')
        shown=[d for d in all_items if category=='全部' or d['category']==category]
        workspace_table([{'槽位':d['name'],'类别':d['category'],'状态':d['status'],'版本':d['revision'],'候选词':len(d['rows']),'标准值':len({r['standard_id'] for r in d['rows'] if r['standard_id']})} for d in shown],status='状态',widths={'版本':'small'})
    with st.container(border=True, key='card_slots_detail'):
        if mode=='查看及编辑':
            if not shown:st.info('没有符合条件的槽位');return
            by_id={d['id']:d for d in shown}
            sid=st.selectbox('选择槽位',list(by_id),format_func=lambda k:by_id[k]['name'])
            current=by_id[sid]
            st.caption(f'当前版本 v{current["revision"]}')
            status_label(current['status'])
            workspace_table([{'候选词':r['term'],'标准值':r['standard']} for r in current['rows']])
            with st.expander('来源与说明'):st.json({k:current.get(k,'') for k in ('source','description','scope_type','scope_value')})
            with st.expander('引用关系'):
                refs=library.references(sid)
                if refs:st.dataframe([{'引用类型':'功能配置' if r['kind']=='features' else '句式模板','名称':r['name'],'固定版本':r['revision'],'使用位置':r['role'],'历史引用':'是' if r['history'] else '否'} for r in refs],hide_index=True,width='stretch')
                else:st.info('尚无已保存的功能或模板引用；未保存草稿不计入。')
            if current['status']!='已停用' and st.button('停用槽位',key='sl_stop_'+sid):
                try:library.save(dict(current,status='已停用'),current['revision']);st.rerun()
                except ValueError as exc:st.error(str(exc))
            key='sl_edit_'+sid+'_'+str(current['revision'])+'_'
            original=current
        else:
            original=dict(name='',category='特定业务类',status='草稿',rows=[],description='',scope_type='通用',scope_value='')
            key='sl_new_'
        with st.expander('编辑槽位' if mode=='查看及编辑' else '新增槽位配置',expanded=mode=='新增槽位'):
            name=st.text_input('槽位名称',value=original['name'],disabled=mode=='查看及编辑',key=key+'name',placeholder='如：<自定义动作>')
            cat=st.selectbox('槽位类别',CATEGORIES,index=CATEGORIES.index(original['category']),key=key+'category')
            status=st.selectbox('保存状态',STATES,index=STATES.index(original['status']),key=key+'status')
            description=st.text_input('槽位说明',value=original.get('description',''),key=key+'description')
            scope=st.selectbox('适用范围',['通用','功能类别','指定功能'],index=['通用','功能类别','指定功能'].index(original.get('scope_type','通用')),key=key+'scope')
            scope_value=st.text_input('适用范围值',value=original.get('scope_value',''),disabled=scope=='通用',key=key+'scope_value')
            unified=st.text_input('统一标准值（可选）',key=key+'unified',help='仅在已确认全部候选词属于同一业务含义时填写。保存时统一映射；留空则使用下表逐项映射。')
            rows=st.data_editor([{'候选词':r['term'],'标准值':r['standard']} for r in original['rows']] or [{'候选词':'','标准值':''}],num_rows='dynamic',key=key+'rows',hide_index=True,width='stretch')
            if st.button('保存槽位',type='primary',key=key+'save'):
                data=dict(original,name=name,category=cat,status=status,description=description,scope_type=scope,scope_value=scope_value if scope!='通用' else '',
                          rows=[dict(term=str(r.get('候选词','') or '').strip(),standard=unified.strip() or str(r.get('标准值','') or '').strip()) for r in rows if any(str(v or '').strip() for v in r.values())])
                # Preserve source coordinates on retained seed terms.
                sources={r['term']:r.get('source_cell') for r in original['rows']}
                for r in data['rows']:
                    if sources.get(r['term']):r['source_cell']=sources[r['term']]
                try:
                    library.save(data,original.get('revision'));st.session_state['notice']='槽位已保存；已有固定版本引用保持原样。';st.rerun()
                except ValueError as exc:st.error(str(exc))


def template_bindings(library, original, prefix, operation):
    if library is None:return original.get('slot_bindings',[])
    with st.expander('通用槽位引用'):
        st.caption('选择资源后插入引用；资源固定版本保存。功能级限制在生成时应用，不修改全局词表。')
        all_items=library.all()
        old={b['slot_id']:b for b in original.get('slot_bindings',[])}
        choices={d['id']:d for d in all_items if d['status']=='已启用' or d['id'] in old}
        selected=st.multiselect('模板引用资源',list(choices),default=[sid for sid in old if sid in choices],format_func=lambda sid:choices[sid]['name'],key=prefix+'slot_choices')
        bindings=[]
        for sid in selected:
            d=choices[sid]
            roles=['LOCATION'] if d['category']=='方位类' else ['VALUE','DELTA'] if d['category']=='数值类' else ['ACTION:'+operation] if d['category']=='动作类' else ['ATTRIBUTE','OBJECT','TEXT']
            previous=old.get(sid,{})
            role=st.selectbox(d['name']+'使用位置',roles,index=roles.index(previous['role']) if previous.get('role') in roles else 0,key=prefix+'role_'+sid)
            b=binding_picker(library,role,dict(previous,slot_id=sid,revision=previous.get('revision',d['revision'])) if previous else dict(role=role,slot_id=sid,revision=d['revision'],mode='all'),prefix+'tpl_'+sid+'_',restrict=False,fixed_id=sid)
            if b['slot_id']!=sid:
                st.info('请在上方资源列表选择要引用的资源；此处固定该资源。')
                b=dict(b,slot_id=sid,revision=previous.get('revision',d['revision']))
            b['token']=library.version(sid,b['revision'])['name']
            def insert(token=b['token']):st.session_state[prefix+'pattern']=st.session_state.get(prefix+'pattern','')+token
            st.button('插入'+b['token'],key=prefix+'insert_slot_'+sid,on_click=insert)
            bindings.append(b)
        return bindings
