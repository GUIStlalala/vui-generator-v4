# -*- coding: utf-8 -*-
"""V3.0 通用车控句式生成引擎。纯 Python 标准库，完全离线。

重要边界：
- 新功能不需要提前写入模板匹配规则；根据用户填写的能力、参数、位置自动选择模板组。
- {{NAME}} 为程序内部变量，最终只输出截图约定的 VUI 句式符号。
- 示例业务参数均为模拟假设，不能代替真实车型规范和 NLU 测试。
"""
from __future__ import annotations
from collections import Counter
import copy
import csv
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / "V3_通用句式规则库.json"
USER_CONFIG_PATH = HERE / "用户新增功能配置.json"
SAMPLES_PATH = HERE / "演示输入_仅模拟.json"
VAR = re.compile(r"\{\{([A-Z_]+)\}\}")
SLOT = re.compile(r"<[^<>]+>")
ALLOWED_KEYS = {"REL_UP", "REL_DOWN", "ABS_SET", "DELTA_UP", "DELTA_DOWN",
                "MAX", "MIN", "SWITCH_ON", "SWITCH_OFF"}
VERB_KEYS = {"REL_UP":"up", "REL_DOWN":"down", "ABS_SET":"abs",
             "DELTA_UP":"delta_up", "DELTA_DOWN":"delta_down",
             "MAX":"max", "MIN":"min", "SWITCH_ON":"switch_on", "SWITCH_OFF":"switch_off"}


def read_json(path):
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def load_rules(path=RULES_PATH):
    cfg = read_json(path)
    assert cfg["schema_version"].startswith("3."), "通用规则文件版本不正确"
    operations = [x["operation"] for x in cfg["template_groups"]]
    assert set(operations) == ALLOWED_KEYS and len(operations) == len(set(operations)), "通用操作模板组缺失或重复"
    all_ids = [y["id"] for x in cfg["template_groups"] for y in x["variants"]]
    assert len(set(all_ids)) == len(all_ids), "模板ID重复"
    return cfg


def parse_terms(value):
    """将UI中逗号/顿号/竖线分隔的合法值整理为列表，不扩写同义词。"""
    if isinstance(value, list):
        text = ",".join(str(item) for item in value)
    else:
        text = str(value or "")
    out = []
    for item in re.split(r"[,，、|\n]+", text):
        item = item.strip()
        if item and item not in out:
            out.append(item)
    return out


def _phrase(text, field_name, allow_empty=False):
    """转换为VUI必选词组；用户也可直接填写合法的 <槽位> 或 (候选|候选)。"""
    text = str(text or "").strip()
    if not text and allow_empty:
        return ""
    if not text:
        raise ValueError(f"{field_name}不能为空")
    if "{{" in text or "${" in text or "}}" in text:
        raise ValueError(f"{field_name}不能含程序占位符")
    if re.fullmatch(r"<[^<>\[\](){}|]+>", text):
        return text
    if re.fullmatch(r"\([^()\[\]<>\{\}]+\)", text):
        if any(not x.strip() for x in text[1:-1].split("|")):
            raise ValueError(f"{field_name}有空的候选词")
        return text
    if any(x in text for x in "<>[](){}"):
        raise ValueError(f"{field_name}请填纯文字或完整的<槽位>、(候选|候选)，不要混合未识别的符号")
    parts = [x.strip() for x in text.split("|")]
    if any(not x for x in parts):
        raise ValueError(f"{field_name}包含空的候选词")
    return "(" + "|".join(parts) + ")"


def _check_slot_name(value, field_name):
    value = str(value or "").strip()
    if not re.fullmatch(r"<[^<>\[\](){}|\s]+>", value):
        raise ValueError(f"{field_name}应为<方位>这样的槽位引用")
    return value


def feature_errors(feature, cfg, registered_slots=None):
    """不猜测真实车型能力；验证用户给出的配置足以驱动规则生成。"""
    errors = []
    name = str(feature.get("feature_name", "")).strip()
    if not name:
        errors.append("功能名称不能为空")
    for key, label in [("object_text", "控制对象"), ("attribute_text", "控制属性")]:
        try:
            _phrase(feature.get(key, ""), label, allow_empty=(key=="attribute_text"))
        except ValueError as exc:
            errors.append(str(exc))
    ops = feature.get("operations", [])
    if not ops:
        errors.append("至少选择一种支持的控制操作")
    unknown_ops = sorted(set(ops) - ALLOWED_KEYS)
    if unknown_ops:
        errors.append("未知操作：" + ", ".join(unknown_ops))

    profile = feature.get("profile", "")
    if profile not in cfg["profiles"]:
        errors.append("动作预设类型不存在：" + str(profile))
    verbs = {**cfg["profiles"].get(profile, {}), **feature.get("verbs", {})}
    for op in ops:
        key = VERB_KEYS.get(op)
        if key:
            try:
                _phrase(verbs.get(key, ""), "操作动作词("+op+")")
            except ValueError as exc:
                errors.append(str(exc))

    if feature.get("with_location", False):
        try:
            _check_slot_name(feature.get("location_slot"), "方位槽位")
        except ValueError as exc:
            errors.append(str(exc))
        if not parse_terms(feature.get("location_terms", "")):
            errors.append("已勾选位置控制，但未填写方位槽位对应的候选词")

    requirement = cfg["operation_requirements"]
    for op in ops:
        for required_field in requirement.get(op, []):
            try:
                _check_slot_name(feature.get(required_field), "操作"+op+"的数值槽位")
            except ValueError as exc:
                errors.append(str(exc))
            field = "value_terms" if required_field == "value_slot" else "delta_terms"
            if not parse_terms(feature.get(field, "")):
                errors.append("操作"+op+"缺少" + ("目标值" if required_field=="value_slot" else "变化量") + "词表")

    for key in ("location_terms", "value_terms", "delta_terms"):
        for term in parse_terms(feature.get(key, "")):
            if any(c in term for c in "<>[](){}"):
                errors.append(key+"中的候选词不得包含VUI结构符号："+term)
    # 检查控词与控制属性引用的槽位是否已登记
    given = set(registered_slots or {})
    if feature.get("with_location", False):
        given.add(str(feature.get("location_slot", "")).strip())
    if any(op in ("ABS_SET",) for op in ops):
        given.add(str(feature.get("value_slot", "")).strip())
    if any(op in ("DELTA_UP", "DELTA_DOWN") for op in ops):
        given.add(str(feature.get("delta_slot", "")).strip())
    for key in ("object_text", "attribute_text"):
        val = str(feature.get(key, "")).strip()
        if re.fullmatch(r"<[^<>]+>", val) and val not in given:
            errors.append("对象/属性使用了未登记槽位："+val+"；请改为文字或填写词表")
    for op in ops:
        raw=str(verbs.get(VERB_KEYS.get(op,''),''))
        unknown=set(SLOT.findall(raw))-given
        if unknown:errors.append('操作动作词使用了未登记槽位：'+'、'.join(sorted(unknown)))
    return list(dict.fromkeys(errors))


def syntax_errors(sentence, registered_slots):
    """基础静态校验，不代表引擎支持或语义正确。"""
    problems = []
    if "{{" in sentence or "}}" in sentence or "${" in sentence:
        problems.append("最终句式含程序变量")
    stack = []
    ends = {"}": "{", "]": "[", ")": "(", ">": "<"}
    starts = set("[<(")
    for i, ch in enumerate(sentence):
        if ch in starts:
            stack.append((ch, i))
        elif ch in "]>)":
            if not stack or stack[-1][0] != ends[ch]:
                problems.append("VUI括号不匹配")
                break
            _, start = stack.pop()
            content = sentence[start+1:i]
            if not content or any(not c for c in content.split("|")):
                problems.append("VUI括号组包含空项")
    if stack:
        problems.append("存在未闭合的VUI括号")
    unknown = sorted(set(SLOT.findall(sentence)) - set(registered_slots))
    if unknown:
        problems.append("未登记的槽位："+"、".join(unknown))
    return list(dict.fromkeys(problems))


def _preview(sentence, slots):
    """展示一个可能的普通说法，仅用于理解模板，不作为NLU命中证明。"""
    s = re.sub(r"\[[^\[\]]*\]", "", sentence)
    s = re.sub(r"\(([^()]*)\)", lambda m: m.group(1).split("|")[0], s)
    return SLOT.sub(lambda m: (slots.get(m.group(0)) or [m.group(0)])[0], s)


def feature_fingerprint(feature):
    raw = "|".join(str(feature.get(k, "")) for k in ("feature_name", "object_text", "attribute_text"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10].upper()


def generate_feature(feature, cfg=None, registered_slots=None):
    cfg = cfg or load_rules()
    errors = feature_errors(feature, cfg, registered_slots)
    if errors:
        return {"feature_name":feature.get("feature_name", ""), "results":[], "errors":errors, "summary": {"generated":0, "operation_count":0}}
    f = copy.deepcopy(feature)
    profile = f["profile"]
    verbs = {**cfg["profiles"][profile], **f.get("verbs", {})}
    object_exp = _phrase(f["object_text"], "控制对象")
    attr_exp = _phrase(f.get("attribute_text", ""), "控制属性", allow_empty=True)
    loc_exp = _check_slot_name(f["location_slot"], "方位槽位") if f.get("with_location") else ""
    val_exp = _check_slot_name(f["value_slot"], "数值槽位") if f.get("value_slot") else ""
    delta_exp = _check_slot_name(f["delta_slot"], "变化量槽位") if f.get("delta_slot") else ""
    registered = copy.deepcopy(registered_slots or {})
    if loc_exp:
        registered[loc_exp] = parse_terms(f["location_terms"])
    if val_exp:
        registered[val_exp] = parse_terms(f.get("value_terms", ""))
    if delta_exp:
        registered[delta_exp] = parse_terms(f.get("delta_terms", ""))
    # 输出严格按通用模板分组，不通过 feature_id 搜索旧版匹配规则。
    results = []
    dedupe = set()
    for group in cfg["template_groups"]:
        op = group["operation"]
        if op not in f["operations"]:
            continue
        components = {
            "LOCATION":loc_exp, "OBJECT":object_exp, "ATTRIBUTE":attr_exp,
            "VALUE":val_exp, "DELTA":delta_exp,
            "ACTION":_phrase(verbs[VERB_KEYS[op]], "操作动词")
        }
        for variant in group["variants"]:
            used = []
            def replace(match):
                key = match.group(1)
                used.append(key)
                if key not in components:
                    raise ValueError("缺少模板变量"+key)
                return components[key]
            sentence = VAR.sub(replace, variant["pattern"])
            errors_in_line = syntax_errors(sentence, registered)
            status = "STATIC_PASS" if not errors_in_line else "STATIC_ERROR"
            if sentence in dedupe:
                continue
            dedupe.add(sentence)
            results.append({
                "feature_name": f["feature_name"], "operation":op,
                "operation_name":group["operation_name"],
                "template_id":variant["id"], "order_type":variant["name"],
                "vui_sentence":sentence,
                "sample_utterance":_preview(sentence, registered),
                "status":status,
                "problem":"；".join(errors_in_line),
                "evidence":"新功能结构化配置/模拟约束，待人工验收、未进行NLU或车型校验"
            })
    summary = {
        "generated":len(results),
        "static_pass":sum(r["status"]=="STATIC_PASS" for r in results),
        "operation_count":len(set(r["operation"] for r in results)),
        "template_ids":[r["template_id"] for r in results],
        "bound_slots":registered
    }
    return {"feature_name":f["feature_name"], "results":results, "errors":[], "summary":summary}


def export_results(result, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["feature_name","operation_name","operation","template_id","order_type",
              "vui_sentence","sample_utterance","status","problem","evidence"]
    with path.open("w", encoding="utf-8-sig", newline="") as fw:
        writer = csv.DictWriter(fw, fieldnames=fields)
        writer.writeheader()
        for row in result["results"]:
            writer.writerow({k:row.get(k, "") for k in fields})
    return path


def load_saved(path=USER_CONFIG_PATH):
    if not Path(path).exists():
        return []
    data = read_json(path)
    if not isinstance(data, list):
        raise ValueError("用户配置文件需为JSON数组")
    return data


def save_feature(feature, path=USER_CONFIG_PATH, cfg=None):
    cfg = cfg or load_rules()
    errs = feature_errors(feature, cfg)
    if errs:
        raise ValueError("；".join(errs))
    features = load_saved(path)
    entry = copy.deepcopy(feature)
    entry["feature_id"] = feature_fingerprint(entry)
    features = [x for x in features if x["feature_id"] != entry["feature_id"]]
    features.append(entry)
    write_json(path, features)
    return entry["feature_id"]


def delete_feature(feature_id, path=USER_CONFIG_PATH):
    data = [x for x in load_saved(path) if x.get("feature_id") != feature_id]
    write_json(path, data)
    return len(data)


def legacy_regression():
    from legacy_v21.v21_engine import load_data, validate_all
    original_config, reference = load_data()
    return validate_all(original_config, reference)


if __name__ == "__main__":
    cfg = load_rules()
    samples = read_json(SAMPLES_PATH)
    for f in samples:
        result = generate_feature(f, cfg)
        print(f"{f['feature_name']} → {result['summary']['generated']}条句式；配置问题：{result['errors'] or '无'}")
        for line in result["results"][:3]:
            print("  ",line["vui_sentence"], "示例说法:",line["sample_utterance"])
    s = legacy_regression()["summary"]
    print(f"旧版回归：{s['passed_rules']}/24 组、{s['matched_lines']}/72 条逐字匹配")
