"""Pure, configuration-driven business checks; never changes input or output text."""
from __future__ import annotations
import json
from pathlib import Path
import re
import unicodedata

RULES_PATH = Path(__file__).resolve().parent / "rules" / "business_validation.json"


def load_rules(path=None):
    try:
        rules = json.loads(Path(path or RULES_PATH).read_text(encoding="utf-8"))
        required = ("version", "operation_compatibility", "domains", "completeness",
                    "profile_parameters", "units", "slot_hints", "duplicate_pairs")
        if any(key not in rules for key in required):
            raise ValueError("missing rules")
        if not isinstance(rules["version"], str):
            raise ValueError("version")
        for key in ("domains", "completeness", "units", "duplicate_pairs"):
            if not isinstance(rules[key], list):
                raise ValueError(key)
        for key in ("operation_compatibility", "profile_parameters", "slot_hints"):
            if not isinstance(rules[key], dict):
                raise ValueError(key)
        for domain in rules["domains"]:
            for key in ("objects", "attributes", "parameters", "conflicts", "units"):
                if not isinstance(domain.get(key), list) or not all(isinstance(t, str) for t in domain[key]):
                    raise ValueError("invalid domain " + key)
            if not isinstance(domain.get("quantity_suffixes", []), list) or not all(
                isinstance(t, str) and t.strip() for t in domain.get("quantity_suffixes", [])
            ):
                raise ValueError("invalid quantity_suffixes")
        return rules
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError("业务校验规则读取失败，请检查 rules/business_validation.json；未跳过校验。") from exc


def normalized(text):
    return unicodedata.normalize("NFKC", str(text)).strip()


def alternatives(value):
    """Only recognize literal phrases or simple required alternatives, never guess nesting."""
    value = str(value or "").strip()
    if value.startswith("(") and value.endswith(")"):
        value = value[1:-1]
    if any(c in value for c in "<>[](){}"):
        return []
    return [normalized(t) for t in value.split("|") if t.strip()]


def semantic_facts(feature, rules):
    """Keep evidence from both fields; only infer a literal terminal control quantity.

    Nested syntax and phrases containing multiple different quantities are uncertain.
    A keyword inside a device/interface name alone is never evidence of its quantity.
    """
    facts, uncertain = [], []
    suffixes = [(d["id"], normalized(word)) for d in rules["domains"]
                for word in d.get("quantity_suffixes", [])]
    for field, aliases in (("object_text", "objects"), ("attribute_text", "attributes")):
        raw = feature.get(field, "")
        phrases = alternatives(raw)
        if str(raw or "").strip() and not phrases:
            uncertain.append((field, str(raw)))
        for phrase in phrases:
            exact = [d["id"] for d in rules["domains"]
                     if phrase in set(map(normalized, d[aliases]))]
            # A suffix is meaningful only in a simple literal compound, not prose or syntax.
            simple = bool(re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9_]+", phrase))
            terminal = {did for did, word in suffixes if simple and phrase.endswith(word)}
            mentioned = {did for did, word in suffixes if word in phrase}
            if not exact and terminal and len(mentioned) > 1:
                uncertain.append((field, phrase))
                continue
            for did in exact or sorted(terminal):
                facts.append(dict(field=field, text=phrase, domain=did,
                                  match="exact" if exact else "quantity_suffix"))
    return facts, uncertain


def terms(value):
    text = ",".join(map(str, value)) if isinstance(value, list) else str(value or "")
    return list(dict.fromkeys(t.strip() for t in re.split(r"[,，、|\n]+", text) if t.strip()))


def inspect_term(term, rules):
    text = normalized(term)
    number = r"[+-]?(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万]+)"
    for unit in rules["units"]:
        for suffix in unit.get("suffixes", []):
            match = re.fullmatch("(" + number + ")" + re.escape(normalized(suffix)), text, re.I)
            if match:
                return unit, match[1]
        for prefix in unit.get("prefixes", []):
            match = re.fullmatch(re.escape(normalized(prefix)) + "(" + number + ")", text)
            if match:
                return unit, match[1]
    if re.fullmatch(number, text):
        return None, text
    return None, None


def validate_business(feature, rules=None, templates=None):
    rules = load_rules() if rules is None else rules
    report = {"errors": [], "warnings": [], "rules_version": rules["version"]}

    def issue(level, code, fields, message, suggestion):
        entry = dict(code=code, fields=fields, message=message, suggestion=suggestion)
        if entry not in report[level]:
            report[level].append(entry)

    parameter = feature.get("parameter_type")
    ops = set(feature.get("operations", []))
    objects = alternatives(feature.get("object_text"))
    attributes = alternatives(feature.get("attribute_text"))
    facts, uncertain = semantic_facts(feature, rules)
    domains = {fact["domain"] for fact in facts}
    field_labels = {"object_text": "控制对象", "attribute_text": "控制属性"}
    for field, text in uncertain:
        issue("warnings", "A03_SEMANTIC_CHECK", [field],
              field_labels[field] + "“" + text + "”的控制量语义不能可靠确定。",
              "请人工核对复杂表达或多重语义；未据此强制拦截或自动改写。")
    by_field = {field: {f["domain"] for f in facts if f["field"] == field}
                for field in field_labels}
    for left in by_field["object_text"]:
        for right in by_field["attribute_text"]:
            if left == right:
                continue
            if not any((d["id"] == left and right in d["conflicts"]) or
                       (d["id"] == right and left in d["conflicts"]) for d in rules["domains"]):
                issue("warnings", "A03_SEMANTIC_CHECK", ["object_text", "attribute_text"],
                      "对象与属性识别到不同控制量，尚不能确定是否构成业务冲突。",
                      "请人工核对复合含义；两项识别依据均保留，未自动覆盖。")
    allowed = rules["operation_compatibility"].get(parameter)
    if allowed is not None and ops - set(allowed):
        issue("errors", "A02_OPERATION_CONFLICT", ["parameter_type", "operations"],
              "参数类型“" + str(parameter) + "”与操作 " + "、".join(sorted(ops - set(allowed))) + " 冲突。",
              "开关型配置请取消数值增减、数值设置或极值操作；只保留已确认支持的开启/关闭。")
    for rule in rules["completeness"]:
        # Each object alternative must have the required meaning; a functional name is not output.
        if parameter == rule["parameter"] and ops & set(rule["operations"]):
            if set(objects) & set(map(normalized, rule["objects"])) and rule["required_domain"] not in {
                d["id"] for d in rules["domains"] if
                set(attributes) & set(map(normalized, d["attributes"]))
            }:
                issue("errors", "A01_MISSING_SEMANTICS", ["object_text", "attribute_text", "parameter_type"],
                      "空调相对温度调节缺少参与句式表达的温度语义。",
                      "请在控制属性填写温度，或使用语义完整的控制对象；功能名称不会填入句式。")
    for domain in rules["domains"]:
        if domain["id"] not in domains:
            continue
        if parameter not in domain["parameters"]:
            issue("errors", "A03_PARAMETER_CONFLICT", ["object_text", "attribute_text", "parameter_type"],
                  "、".join(field_labels[f["field"]] + "“" + f["text"] + "”"
                           for f in facts if f["domain"] == domain["id"]) +
                  "表达" + domain["label"] + "，与参数类型“" + str(parameter) + "”冲突。",
                  "请核对控制对象、控制属性和参数类型，使它们描述同一控制量。")
        if any(f["domain"] == domain["id"] and other["domain"] in domain["conflicts"]
               and f["field"] != other["field"] for f in facts for other in facts):
            issue("errors", "A03_DOMAIN_CONFLICT", ["object_text", "attribute_text"],
                  "对象/属性包含互相冲突的" + domain["label"] + "语义；识别依据：" +
                  "、".join(field_labels[f["field"]] + "“" + f["text"] + "”" for f in facts) + "。",
                  "请修改冲突的对象或属性；不修改真实的复合控制对象。")
    expected = rules["profile_parameters"].get(feature.get("profile"))
    if expected is not None and parameter not in expected:
        issue("warnings", "A03_PROFILE_CHECK", ["profile", "parameter_type"],
              "动作规则预设与参数类型可能不一致。",
              "预设仅提供动作词，请核对动作表达；确认合理后可继续保存或生成。")

    active = []
    if "ABS_SET" in ops:
        active.append(("value_slot", "value_terms", "目标值"))
    if ops & {"DELTA_UP", "DELTA_DOWN"}:
        active.append(("delta_slot", "delta_terms", "变化量"))
    if rules.get("separate_conflicting_slot_lexicons", False) and len(active) == 2:
        target_slot = feature.get("value_slot", "")
        delta_slot = feature.get("delta_slot", "")
        if target_slot and target_slot == delta_slot and set(terms(feature.get("value_terms"))) != set(terms(feature.get("delta_terms"))):
            issue("errors", "A04_SLOT_ROLE_CONFLICT", ["value_slot", "delta_slot", "value_terms", "delta_terms"],
                  "目标值与变化量使用同一槽位名，却配置了不同词表，生成时可能覆盖词表绑定。",
                  "请为不同词表使用独立槽位名；相同候选值的合理复用无需拆分。")
    for slot_key, words_key, label in active:
        for term in terms(feature.get(words_key)):
            unit, magnitude = inspect_term(term, rules)
            if unit and parameter not in unit["parameters"]:
                issue("errors", "A04_UNIT_CONFLICT", ["parameter_type", words_key],
                      label + "候选词“" + term + "”的单位与参数类型“" + str(parameter) + "”冲突。",
                      "请修改实际参与生成的词表或参数类型；程序不会补充或换算单位。")
            elif unit and any(d['id'] in domains and unit['id'] not in d['units'] for d in rules['domains']):
                issue("errors", "A03_DOMAIN_UNIT_CONFLICT", ["object_text", "attribute_text", words_key],
                      label + "候选词“" + term + "”的单位与明确的控制量语义冲突。",
                      "请核对对象、属性及词表单位；不要用温度单位表达音量等控制量。")
            elif magnitude is None or (unit is None and parameter != "数值"):
                issue("warnings", "A04_EXPRESSION_CHECK", [words_key, "parameter_type"],
                      label + "候选词“" + term + "”的参数表达或单位尚不能确定。",
                      "请人工核对该候选词的含义和单位；未知表达不会被自动拒绝。")
            if unit and unit["id"] == "gear" and magnitude and re.fullmatch(r"[+-]?\d+\.\d+", magnitude):
                issue("errors", "A04_GEAR_FRACTION", [words_key, "parameter_type"],
                      label + "使用了小数挡位“" + term + "”。",
                      "挡位请使用离散整数表达；若实际为连续量，请核对参数类型。")
            if words_key == "delta_terms" and magnitude and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", magnitude):
                if float(magnitude) <= 0:
                    issue("errors", "A04_DELTA_DIRECTION", ["operations", words_key],
                          "变化量“" + term + "”不是正的变化幅度。",
                          "变化方向由增大/减小操作表达，变化量请使用正幅度；目标值不受此检查。")
        slot = str(feature.get(slot_key, "")).strip("<> ")
        for hint, names in rules["slot_hints"].items():
            expected_types = next((u["parameters"] for u in rules["units"] if u["id"] == hint), [])
            if slot in names and expected_types and parameter not in expected_types:
                issue("warnings", "A03_SLOT_NAME_CHECK", [slot_key, "parameter_type"],
                      label + "槽位名称与参数类型可能不一致。",
                      "槽位名只是线索，请核对或重命名；不凭名称推断或转换单位。")
    # Only block a known duplicate if an applicable template can actually concatenate both.
    if templates is not None and any("{{OBJECT}}" in t["pattern"] and "{{ATTRIBUTE}}" in t["pattern"] for t in templates):
        pairs = {tuple(map(normalized, pair)) for pair in rules["duplicate_pairs"]}
        if any((obj, attr) in pairs for obj in objects for attr in attributes):
            issue("errors", "A05_DUPLICATE_SEMANTICS", ["object_text", "attribute_text"],
                  "控制对象已包含该属性，适用模板可能重复输出同一语义。",
                  "请保留完整对象并清空重复属性，或采用合理的对象/属性拆分；程序不会自动删词。")
    return report
