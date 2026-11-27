"""固定 XLSX 模板导入。只用标准库，不执行公式或宏。"""
from __future__ import annotations
import copy
from pathlib import Path, PurePosixPath
import re
import zipfile
import xml.etree.ElementTree as ET
from v31_engine import terms

HEADERS=['模板名称','句式结构','操作类型','参数类型','适用范围','范围值','必要槽位','说明']
FIELDS=['name','pattern','operation','parameter_type','scope','scope_value','required_slots','note']
NS={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}

def read_rows(path):
    path=Path(path)
    if path.suffix.lower()!='.xlsx': raise ValueError('仅支持固定格式 .xlsx 文件')
    if path.stat().st_size>5_000_000: raise ValueError('文件超过5MB，请拆分导入')
    try:
        with zipfile.ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist())>20_000_000: raise ValueError('Excel解压后过大')
            strings=[]
            if 'xl/sharedStrings.xml' in z.namelist():
                strings=[''.join(n.text or '' for n in e.findall('.//s:t',NS)) for e in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('s:si',NS)]
            wb=ET.fromstring(z.read('xl/workbook.xml'))
            sheet=next((s for s in wb.findall('s:sheets/s:sheet',NS) if s.get('name')=='模板导入'),None)
            if sheet is None: raise ValueError('缺少“模板导入”工作表，请使用样表')
            rid=sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
            rels=ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
            rel=next(r for r in rels if r.get('Id')==rid)
            target=rel.get('Target','')
            if rel.get('TargetMode')=='External': raise ValueError('不支持外部工作表')
            member=target.lstrip('/') if target.startswith('/') else str(PurePosixPath('xl')/target)
            root=ET.fromstring(z.read(member))
            rows=[]
            for row in root.findall('s:sheetData/s:row',NS):
                cells={};issues=[]
                for c in row.findall('s:c',NS):
                    col=re.match(r'([A-Z]+)',c.get('r','')).group(1)
                    if c.find('s:f',NS) is not None: issues.append('不允许公式，请粘贴为文本')
                    raw=c.findtext('s:v','',NS)
                    value=strings[int(raw)] if c.get('t')=='s' else ''.join(n.text or '' for n in c.findall('.//s:t',NS)) if c.get('t')=='inlineStr' else raw
                    if value.strip(): cells[col]=value.strip()
                if cells or issues:
                    if any(k not in list('ABCDEFGH') for k in cells): issues.append('仅允许A至H列，勿增加自定义列')
                    rows.append((int(row.get('r','0')),[cells.get(c,'') for c in 'ABCDEFGH'],issues))
            if len(rows)>501: raise ValueError('每次最多导入500条模板')
            return rows
    except (zipfile.BadZipFile,ET.ParseError,KeyError,IndexError,StopIteration,AttributeError) as exc:
        raise ValueError('Excel文件损坏或格式不受支持') from exc

def preview_import(path,store):
    rows=read_rows(path)
    if not rows or rows[0][0]!=1 or rows[0][1]!=HEADERS or rows[0][2]:
        raise ValueError('表头不匹配，请保留样表第一行八列表头及顺序')
    seen=store.all();preview=[]
    for number,values,issues in rows[1:]:
        t=dict(zip(FIELDS,values));t['required_slots']=terms(t['required_slots'])
        errors=issues+store.validate(t,seen)
        preview.append({'row':number,'template':t,'errors':errors})
        if not errors:
            candidate=copy.deepcopy(t);candidate['id']='PREVIEW_'+str(number);seen.append(candidate)
    if not preview: raise ValueError('工作表中没有待导入模板')
    return preview

def commit_import(preview,store):
    if not preview or any(r['errors'] for r in preview): raise ValueError('预览存在错误，整批未保存；请修改Excel后重新导入')
    return store.add_many([r['template'] for r in preview])
