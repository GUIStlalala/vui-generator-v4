"""车控语义句式生成V4.1，Streamlit展示层；不包含新的生成算法。"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import time
import streamlit as st
from engine_bridge import engine,base,generate,diagnostics,OPERATIONS,preview_import,commit_import
from config import create_store
from security import configured_code,authenticate,code_tag
from exports import csv_bytes,excel_bytes

ROOT=Path(__file__).resolve().parent

def mark(label,required=False):return label+(' :red[*]' if required else '')

def toast(message):st.session_state['notice']=message

def gate(store):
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

def feature_widgets(feature):
    values={'f_name':feature.get('feature_name',''),'f_object':feature.get('object_text',''),
        'f_attr':feature.get('attribute_text',''),'f_parameter':engine.parameter_of(feature),
        'f_category':feature.get('feature_category',''),'f_profile':feature.get('profile','档位调节'),
        'f_location':feature.get('with_location',False),'f_note':feature.get('assumption_note','模拟配置，未核实车型规范')}
    for field in ('location_slot','location_terms','value_slot','value_terms','delta_slot','delta_terms'):
        v=feature.get(field,'');values['f_'+field]=','.join(v) if isinstance(v,list) else v
    profile=engine.load_rules()['profiles'].get(values['f_profile'],{})
    for verb in ('up','down'):values['f_'+verb]=feature.get('verbs',{}).get(verb,profile.get(verb,''))
    for op in OPERATIONS:values['op_'+op]=op in feature.get('operations',[])
    for k,v in values.items():st.session_state[k]=v
    st.session_state['loaded_feature_id']=feature.get('feature_id')
    st.session_state['loaded_feature_revision']=feature.get('_revision')

def preset_changed():
    p=engine.load_rules()['profiles'][st.session_state['f_profile']]
    st.session_state['f_up']=p['up'];st.session_state['f_down']=p['down']

def module_generate(store):
    st.header('新增功能并生成')
    st.caption('规则模板与功能配置组合生成。示例及词表均为模拟，不代表真实车型规范。')
    samples=base.read_json(ROOT/'vendor/演示输入_仅模拟.json')
    for key,value in st.session_state.get('_draft_widget_values',{}).items():
        if key not in st.session_state:st.session_state[key]=value
    if 'f_name' not in st.session_state:feature_widgets(samples[0])
    a,b=st.columns([3,1])
    sample=a.selectbox('模拟示例',[s['feature_name'] for s in samples],help='选择后点击加载，不会自动覆盖你的输入。')
    if b.button('加载模拟示例',width='stretch'):
        feature_widgets(next(s for s in samples if s['feature_name']==sample));st.rerun()
    saved=store.features();lookup={f['feature_id']:f for f in saved}
    with st.expander('已保存的功能配置',expanded=False):
        if saved:
            fid=st.selectbox('选择保存配置',list(lookup),format_func=lambda k:lookup[k]['feature_name']+' · '+k)
            if st.button('加载保存配置'):
                feature_widgets(lookup[fid]);st.rerun()
            confirm=st.checkbox('确认删除所选保存配置',key='delete_feature_confirm')
            if st.button('删除配置',disabled=not confirm):
                try:store.delete_feature(fid,lookup[fid]['_revision']);toast('已删除保存配置');st.rerun()
                except ValueError as exc:st.error(str(exc))
        else:st.info('尚无已保存的功能。')
    st.markdown(':red[*] 为必填项；必填提示随操作选择变化。')
    left,right=st.columns(2)
    left.text_input(mark('功能名称',True),key='f_name',help='用于保存及指定功能匹配。例如：座椅通风挡位（模拟）。')
    right.text_input(mark('控制对象',True),key='f_object',help='例如：座椅通风，或 (座椅通风|座椅送风)。')
    left.text_input('控制属性',key='f_attr',help='例如：挡位、温度；不需要时可留空。')
    right.selectbox(mark('参数类型',True),engine.PARAMETERS[1:],key='f_parameter',help='用于匹配模板的参数类型，与动作预设独立。')
    left.text_input('功能类别',key='f_category',help='例如：座椅。类别专用模板按完整文字匹配。')
    right.selectbox(mark('动作规则预设',True),list(engine.load_rules()['profiles']),key='f_profile',on_change=preset_changed,help='只提供动作词，不推断车型支持的操作。')
    st.markdown('支持操作 :red[*]（至少一项）')
    columns=st.columns(3)
    for i,(op,label) in enumerate(OPERATIONS.items()):
        columns[i%3].checkbox(label,key='op_'+op,help=op+'：仅生成所勾选操作的适用模板。')
    ops=[op for op in OPERATIONS if st.session_state['op_'+op]]
    location=st.checkbox('带位置槽位',key='f_location',help='勾选时位置槽位及词表必填；未勾选时不填入位置。')
    if location:
        left,right=st.columns(2)
        left.text_input(mark('位置槽位',True),key='f_location_slot',help='例如：<方位>，必选槽位。')
        right.text_input(mark('位置候选词',True),key='f_location_terms',help='逗号分隔，例如：主驾,副驾。')
    if 'ABS_SET' in ops:
        left,right=st.columns(2)
        left.text_input(mark('目标值槽位',True),key='f_value_slot',help='例如：<档位>、<温度值>。')
        right.text_input(mark('允许目标值',True),key='f_value_terms',help='例如：一档,二档,三档。')
    if set(ops)&{'DELTA_UP','DELTA_DOWN'}:
        left,right=st.columns(2)
        left.text_input(mark('变化量槽位',True),key='f_delta_slot',help='例如：<温差>。')
        right.text_input(mark('允许变化量',True),key='f_delta_terms',help='例如：1度,2度。')
    left,right=st.columns(2)
    if 'REL_UP' in ops:left.text_input(mark('相对调高动词',True),key='f_up',help='例如：调高|提高。')
    if 'REL_DOWN' in ops:right.text_input(mark('相对调低动词',True),key='f_down',help='例如：调低|降低。')
    st.text_input('配置来源或模拟说明',key='f_note',help='写清实际资料来源或模拟假设。')
    f={'feature_name':st.session_state['f_name'].strip(),'object_text':st.session_state['f_object'].strip(),
       'attribute_text':st.session_state['f_attr'].strip(),'parameter_type':st.session_state['f_parameter'],
       'feature_category':st.session_state['f_category'].strip(),'profile':st.session_state['f_profile'],
       'with_location':location,'operations':ops,'assumption_note':st.session_state['f_note'],
       'verbs':{k:st.session_state.get('f_'+k,'') for k in ('up','down')}}
    for field in ('location_slot','location_terms','value_slot','value_terms','delta_slot','delta_terms'):
        needed=location if field.startswith('location') else 'ABS_SET' in ops if field.startswith('value') else bool(set(ops)&{'DELTA_UP','DELTA_DOWN'})
        f[field]=st.session_state.get('f_'+field,'').strip() if needed else ''
    # 保存隐藏字段的值，避免Streamlit换页或隐藏控件自动清理其状态。
    st.session_state['draft_feature']=copy.deepcopy(f)
    st.session_state['_draft_widget_values']={k:copy.deepcopy(v) for k,v in st.session_state.items() if k.startswith(('f_','op_'))}
    a,b=st.columns(2)
    if a.button('保存功能配置',width='stretch'):
        try:
            expected=st.session_state.get('loaded_feature_revision') if base.feature_fingerprint(f)==st.session_state.get('loaded_feature_id') else None
            fid,rev=store.save_feature(f,expected);st.session_state['loaded_feature_id']=fid;st.session_state['loaded_feature_revision']=rev
            st.success('功能配置已持久保存')
        except ValueError as exc:st.error(str(exc))
    if b.button('生成全部适用句式',type='primary',width='stretch'):
        try:
            templates=store.all()
            class Snapshot:
                def all(self):return templates
            result=generate(f,Snapshot())
            if result['errors']:
                for msg in result['errors']:st.error(msg)
            else:
                st.session_state['generation']={'feature':f,'result':result,'templates':templates,'diagnostics':diagnostics(f,templates)}
                st.success(f"生成 {result['summary']['generated']} 条句式。请切换到“生成结果展示”查看、复制或导出。")
        except (ValueError,KeyError) as exc:st.error(str(exc))

def template_fields(t,prefix):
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
    return dict(name=name.strip(),pattern=pattern.strip(),operation=operation,parameter_type=parameter,scope=scope,scope_value=scope_value.strip(),required_slots=engine.terms(required),note=note.strip())

def template_table(items):
    return [{'模板ID':t['id'],'名称':t['name'],'句式结构':t['pattern'],'操作':OPERATIONS[t['operation']],
       '参数类型':t['parameter_type'],'范围':t['scope'],'范围值':t['scope_value'],'必要槽位':','.join(t['required_slots']),'状态':t['status'],'版本':t['revision']} for t in items]

def module_templates(store):
    st.header('句式模板管理')
    st.caption('新增默认待审核；编辑后重新审核。启用后，符合条件的模板自动参与后续生成。')
    mode=st.radio('模板操作',['查看及编辑','手动新增','Excel批量导入'],horizontal=True,key='template_mode')
    if mode=='查看及编辑':
        a,b=st.columns(2)
        op=a.selectbox('按操作筛选',['全部']+list(OPERATIONS),format_func=lambda k:k if k=='全部' else OPERATIONS[k])
        status=b.selectbox('按状态筛选',['全部']+list(engine.STATES))
        if st.button('刷新模板列表'):
            st.session_state.pop('editing_template',None);st.session_state.pop('_display_template',None);st.rerun()
        items=store.all('' if op=='全部' else op,'' if status=='全部' else status)
        st.dataframe(template_table(items),hide_index=True,width='stretch')
        if not items:st.info('没有符合筛选条件的模板');return
        lookup={t['id']:t for t in items}
        tid=st.selectbox('选择模板',list(lookup),format_func=lambda k:lookup[k]['name']+' · '+k)
        fresh=lookup[tid]
        if st.session_state.get('_display_template',{}).get('id')!=tid:
            st.session_state['_display_template']=copy.deepcopy(fresh)
        t=st.session_state['_display_template']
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
            changes=template_fields(editing,'edit_'+tid+'_'+str(editing['revision'])+'_')
            if st.button('校验并保存编辑'):
                try:
                    store.update(tid,changes,editing['revision']);st.session_state.pop('editing_template',None);st.session_state.pop('_display_template',None);toast('已保存编辑，待重新审核');st.rerun()
                except ValueError as exc:st.error(str(exc))
    elif mode=='手动新增':
        fields=template_fields({},'new_')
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
    f,r=data['feature'],data['result'];s=r['summary']
    snapshot={t['id']:t['revision'] for t in data['templates']}
    if {t['id']:t['revision'] for t in store.all()}!=snapshot:st.warning('模板库已更新；以下为上次生成的快照，请重新生成以使用最新模板。')
    a,b,c=st.columns(3);a.metric('候选句式',s['generated']);b.metric('静态通过',s.get('static_pass',0));c.metric('操作种类',s['operation_count'])
    with st.expander('输入功能配置'):st.json(f)
    selected=[t for t in data['templates'] if t['id'] in s.get('matched_template_ids',[])]
    with st.expander('匹配到的模板'):st.dataframe(template_table(selected),hide_index=True)
    if s.get('unmatched_operations'):st.warning('没有适用的已启用模板：'+','.join(OPERATIONS[k] for k in s['unmatched_operations']))
    st.dataframe([{'候选句式':row['vui_sentence'],'模板ID':row['template_id'],'操作':row['operation_name'],
        '静态检查':'通过' if row['status']=='STATIC_PASS' else '存在问题','问题说明':row['problem'],
        '示例说法':row['sample_utterance']} for row in r['results']],hide_index=True,width='stretch')
    st.caption('复制按钮在下方句式块右上角。静态通过不代表真实车型或NLU验收。')
    st.code('\n'.join(row['vui_sentence'] for row in r['results']),language=None)
    a,b=st.columns(2)
    a.download_button('导出CSV',csv_bytes(r),file_name='候选句式.csv',mime='text/csv')
    b.download_button('导出Excel',excel_bytes(r,f),file_name='候选句式.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    with st.expander('模板匹配与排除提示'):st.dataframe(data['diagnostics'],hide_index=True)

def main():
    st.set_page_config(page_title='车控语义句式生成 V4.1',layout='wide')
    try:
        configured_code()  # 未配置密码时不初始化或暴露业务数据。
        store=create_store()
    except (ValueError,OSError) as exc:st.error(str(exc));st.stop()
    gate(store)
    st.sidebar.title('车控语义句式生成')
    st.sidebar.caption('V4.1 Web MVP · 规则驱动')
    page=st.sidebar.radio('功能模块',['新增功能并生成','句式模板管理','生成结果展示'],key='page')
    st.sidebar.caption('共享模板库及保存配置；当前输入和结果各浏览器独立。')
    if st.sidebar.button('退出访问'):
        for k in list(st.session_state):del st.session_state[k]
        st.rerun()
    if st.session_state.get('notice'):st.success(st.session_state.pop('notice'))
    if page=='新增功能并生成':module_generate(store)
    elif page=='句式模板管理':module_templates(store)
    else:module_results(store)

if __name__=='__main__':main()
