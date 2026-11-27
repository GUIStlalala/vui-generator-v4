import csv
import io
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
    stream=io.BytesIO();wb.save(stream);return stream.getvalue()
