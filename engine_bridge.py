"""隔离网页展示与V3.1原引擎；只注入存储，不重写匹配或句式组合。"""
from pathlib import Path
import sys
VENDOR=Path(__file__).resolve().parent/'vendor'
if str(VENDOR) not in sys.path:sys.path.insert(0,str(VENDOR))
import v31_engine as engine
import v30_engine as base
from template_excel import preview_import,commit_import

OPERATIONS={'REL_UP':'相对增大','REL_DOWN':'相对减小','ABS_SET':'绝对值设置',
 'DELTA_UP':'定量增大','DELTA_DOWN':'定量减小','MAX':'极大值','MIN':'极小值','SWITCH_ON':'开启','SWITCH_OFF':'关闭'}

def slot_library(store):
    factory=getattr(store,'slot_library',None)
    return factory() if factory else None


def validate(feature,store):
    library=slot_library(store)
    report=engine.validate_feature(feature,library=library)
    return report if report["errors"] else engine.validate_feature(feature,templates=store.all(),library=library)


def generate(feature,store):
    return engine.generate_feature(feature,store=store,library=slot_library(store))

def diagnostics(feature,templates,library=None):
    """说明原有匹配结果，不替代原匹配判定。"""
    rows=[]
    registry=None
    if feature.get('slot_bindings') or feature.get('custom_slots') or any(t.get('slot_bindings') for t in templates):
        from slot_resolver import resolve
        try:
            context=resolve(dict(feature,parameter_type=engine.parameter_of(feature)),templates,library)
            feature=context['feature'];templates=context['templates'];registry=context['registry']
        except (ValueError,KeyError,TypeError) as exc:
            return [{'匹配':False,'提示':str(exc)}]
    for t in templates:
        reasons=[]
        if t['status']!='已启用':reasons.append('状态为'+t['status'])
        if t['operation'] not in feature.get('operations',[]):reasons.append('操作未选择')
        if t['parameter_type'] not in ('通用',engine.parameter_of(feature)):reasons.append('参数类型不符')
        if t['scope']=='指定功能' and t['scope_value']!=feature.get('feature_name'):reasons.append('指定功能不符')
        if t['scope']=='功能类别' and t['scope_value']!=feature.get('feature_category',''):reasons.append('功能类别不符')
        matched=engine.matches(t,feature,registry)
        if not matched and not reasons:reasons.append('槽位/属性或词表条件不满足')
        rows.append({'模板ID':t['id'],'名称':t['name'],'匹配':matched,'提示':'；'.join(reasons) if reasons else '条件符合'})
    return rows
