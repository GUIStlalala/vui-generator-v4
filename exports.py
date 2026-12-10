import csv
import io
import re
import json
from openpyxl import Workbook

FIELDS=['feature_name','operation_name','operation','template_id','order_type','vui_sentence','sample_utterance','status','problem','evidence']

def safe_csv(value):
    text=str(value)
    return "'"+text if text.lstrip().startswith(('=','+','-','@')) else text

def csv_bytes(result):
    stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows({k:safe_csv(row.get(k,'')) for k in FIELDS} for row in result['results'])
    return stream.getvalue().encode('utf-8-sig')

def slot_rows(result):
    used={name for row in result['results'] for name in re.findall(r'<[^<>]+>',row['vui_sentence'])}
    manifest=result.get('slot_manifest')
    if manifest is None:
        manifest=[dict(name=name,source_name=name,revision=None,slot_id=None,derived=False,
                       rows=[dict(term=t,standard=t,standard_id=None) for t in words])
                  for name,words in result.get('summary',{}).get('bound_slots',{}).items() if name in used]
    found={}
    rows=[]
    for item in manifest:
        name=item['name']
        definition=json.dumps(item,sort_keys=True,ensure_ascii=False)
        if name in found and found[name]!=definition:raise ValueError('同名不同定义，不能导出：'+name)
        if name in found:continue
        found[name]=definition
        if name not in used:continue
        if not item['rows']:raise ValueError('实际使用的槽位词表为空：'+name)
        for row in item['rows']:
            rows.append({'输出槽位':name,'来源槽位':item['source_name'],'固定版本':str(item.get('revision') or '自定义'),
                         '资源ID':item.get('slot_id') or '当前功能自定义','候选词':row['term'],'标准值':row['standard'],
                         '标准值ID':row.get('standard_id') or '', '是否派生':'是' if item['derived'] else '否'})
    if used-set(found):raise ValueError('句式存在未定义槽位，未导出：'+'、'.join(sorted(used-set(found))))
    return rows


def excel_bytes(result,feature):
    wb=Workbook();sheet=wb.active;sheet.title='候选句式';sheet.append(FIELDS)
    for row in result['results']:
        sheet.append([str(row.get(k,'')) for k in FIELDS])
        for c in sheet[sheet.max_row]:c.data_type='s'
    sheet.freeze_panes='A2'
    for col in sheet.columns:sheet.column_dimensions[col[0].column_letter].width=36 if col[0].value!='vui_sentence' else 90
    config=wb.create_sheet('输入配置')
    for k,v in feature.items():
        config.append([k,str(v)])
        for c in config[config.max_row]:c.data_type='s'
    config.column_dimensions['A'].width=26;config.column_dimensions['B'].width=90
    def add_table(name,headers,rows):
        sh=wb.create_sheet(name);sh.append(headers)
        for values in rows:
            sh.append([str(v) for v in values])
            for c in sh[sh.max_row]:c.data_type='s'
        sh.freeze_panes='A2'
        for col in sh.columns:sh.column_dimensions[col[0].column_letter].width=30
    rows=slot_rows(result)
    headers=['输出槽位','来源槽位','固定版本','资源ID','候选词','标准值','标准值ID','是否派生']
    add_table('实际槽位词表',headers,[[r[h] for h in headers] for r in rows])
    manifests=result.get('slot_manifest',[])
    add_table('功能取值限制',['输出槽位','来源槽位','固定版本','允许标准值','允许标准值ID','取值方式','是否派生','来源'],
              [[m['name'],m['source_name'],m.get('revision') or '自定义',json.dumps(list(dict.fromkeys(r['standard'] for r in m['rows'])),ensure_ascii=False),json.dumps(m.get('allowed_standard_ids',[]),ensure_ascii=False),'部分取值' if m['derived'] else '全部取值' if m.get('slot_id') else '自定义',
                '是' if m['derived'] else '否',json.dumps(m.get('source',{}),ensure_ascii=False)] for m in manifests])
    add_table('句式槽位关联',['模板ID','候选句式','实际引用槽位'],
              [[r['template_id'],r['vui_sentence'],'、'.join(sorted(set(re.findall(r'<[^<>]+>',r['vui_sentence']))))] for r in result['results']])
    stream=io.BytesIO();wb.save(stream);return stream.getvalue()
