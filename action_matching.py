"""Explicit, local action defaults; no resource writes or capability inference."""
import copy
import json
from pathlib import Path
from slot_resolver import effective,VERBS


def match_actions(feature,library,bindings,sources,words,manual,rules=None):
    rules=rules if rules is not None else json.loads((Path(__file__).parent/'rules/action_slot_defaults.json').read_text(encoding='utf-8'))
    refs=copy.deepcopy(bindings);modes=copy.deepcopy(sources);summary=[]
    resources=library.all() if library else []
    for op in feature.get('operations',[]):
        role='ACTION:'+op;verb=VERBS[op];old=next((b for b in refs if b['role']==role),None)
        if old:
            try:effective(old,library,feature);summary.append(dict(operation=op,status='保留已有槽位及取值限制'));continue
            except ValueError:pass
        if modes.get(role,'自定义')=='自定义' and verb in manual and str(words.get(verb,'')).strip():
            summary.append(dict(operation=op,status='保留已完成的自定义表达'));continue
        rule=rules.get(op,{})
        candidates=[]
        for d in resources:
            if d['status']!='已启用' or d['category']!='动作类' or d['name'] not in rule.get('names',[]):continue
            if not {r['standard'] for r in d['rows']} <= set(rule.get('standards',[])):continue
            b=dict(role=role,slot_id=d['id'],revision=d['revision'],mode='all',allowed_standard_ids=[])
            try:effective(b,library,feature)
            except ValueError:continue
            candidates.append((d,b))
        defaults=[c for c in candidates if c[0]['name']==rule.get('default')]
        chosen=defaults[0] if len(defaults)==1 else candidates[0] if len(candidates)==1 else None
        refs=[b for b in refs if b['role']!=role]
        if chosen:
            refs.append(chosen[1]);modes[role]='通用槽位'
            summary.append(dict(operation=op,status='已匹配',slot=chosen[0]['name'],revision=chosen[0]['revision']))
        elif candidates:
            refs.append(dict(role=role,selection_pending=True));modes[role]='通用槽位'
            summary.append(dict(operation=op,status='多个适用槽位，待选择',candidates=[d['name'] for d,b in candidates]))
        else:
            modes[role]='自定义';summary.append(dict(operation=op,status='无适用的已启用槽位，保留自定义'))
    return refs,modes,summary
