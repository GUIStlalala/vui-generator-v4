"""Exclusive configuration sources; adapts existing feature fields without engine changes."""
import copy
import streamlit as st
from slot_ui import binding_picker
from slot_resolver import VERBS


def source(role, label, options, default):
    if default not in options:default='自定义'
    key='sb_'+role+'_source'
    if key in st.session_state and st.session_state[key] not in options:
        st.session_state[key]=default
    if role.startswith('ACTION:'):
        return st.selectbox(label+'来源',options,index=options.index(default),key=key)
    return st.radio(label+'来源',options,index=options.index(default),key=key,horizontal=True)


def reference(library,role,label,bindings,sources,context,default,optional=False):
    old=next((b for b in bindings if b['role']==role),None)
    options=['无','通用槽位','自定义'] if optional else ['通用槽位','自定义'] if role in ('VALUE','DELTA') else ['自定义','通用槽位']
    mode=source(role,label,options,sources.get(role,'通用槽位' if old else default))
    sources[role]=mode
    bindings[:]=[b for b in bindings if b['role']!=role]
    if mode=='通用槽位':
        if library is None:
            st.info('当前数据库未启用通用槽位库，请选择自定义。')
            b=dict(role=role,selection_pending=True)
        else:b=binding_picker(library,role,old,'sb_'+role+'_',context,compact=True)
        bindings.append(b)
    return mode


def actions(library,bindings,sources,context,overrides,manual,profiles):
    from engine_bridge import OPERATIONS
    for op in context['operations']:
        role='ACTION:'+op;verb=VERBS[op]
        current=next((b for b in bindings if b['role']==role),None)
        label='待选择'
        display_mode=st.session_state.get('sb_'+role+'_source',sources.get(role,'通用槽位' if current else '自定义'))
        if display_mode=='通用槽位' and current and current.get('slot_id') and library:
            try:
                d=library.version(current['slot_id'],current['revision']);label='通用槽位 / '+d['name']+' v'+str(d['revision'])
            except ValueError:label='引用失效，请调整'
        elif display_mode=='自定义':label='自定义' if overrides.get(verb,profiles.get(verb,'')) else '自定义 / 待填写'
        with st.expander(OPERATIONS[op]+' · '+label+' · 查看/调整',expanded=False):
            role='ACTION:'+op;verb=VERBS[op]
            old=next((b for b in bindings if b['role']==role),None)
            mode=source(role,OPERATIONS[op]+'动作',['通用槽位','自定义'],sources.get(role,'通用槽位' if old else '自定义'))
            sources[role]=mode
            bindings[:]=[b for b in bindings if b['role']!=role]
            if mode=='通用槽位':
                if library is None:
                    st.info('当前数据库未启用通用槽位库，请选择自定义。')
                    b=dict(role=role,selection_pending=True)
                else:b=binding_picker(library,role,old,'sb_'+role+'_',context,compact=True)
                bindings.append(b)
            else:
                def touched(v=verb):
                    current=set(st.session_state.get('f_action_manual',[]));current.add(v)
                    st.session_state['f_action_manual']=sorted(current)
                key='sb_'+role+'_words'
                overrides[verb]=st.text_input(OPERATIONS[op]+'自定义动作词',value=overrides.get(verb,profiles.get(verb,'')),
                    key=key,placeholder='如：打开|开启',help='多个表达用 | 分隔。',on_change=touched)


def legacy_sources(feature):
    refs={b['role'] for b in feature.get('slot_bindings',[])}
    result=copy.deepcopy(feature.get('ui_sources',{}))
    for role in ('OBJECT','ATTRIBUTE','LOCATION','VALUE','DELTA'):
        default='无' if role=='ATTRIBUTE' and not feature.get('attribute_text') else '无' if role=='LOCATION' and not feature.get('with_location') else '自定义'
        result.setdefault(role,'通用槽位' if role in refs else default)
    for op in VERBS:result.setdefault('ACTION:'+op,'通用槽位' if 'ACTION:'+op in refs else '自定义')
    return result
