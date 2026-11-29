# -*- coding: utf-8 -*-
"""payload 契约校验（评审 2026-11-18 Step 1）：零依赖的轻量 schema 校验。

契约文件 contract/payload.schema.json 是前后端、离线变体、测试、CI 共同
遵守的唯一接口描述。之前 payload 是「共同习惯」：前端 report.js 直接读、
assemble() 直接写、中间没有 schema 没有版本号，字段一改只能靠人记得两边
一起改。本模块把它变成显式契约：

- assemble() 写盘前校验，违约即炸（fail fast，不让坏 payload 出门）；
- GET /api/fair/payload 返回前校验（防盘上文件被手改/旧版本残留）；
- tests/test_payload_contract.py 把「少字段/改类型」钉进 CI。

兼容规则：加字段不违约（前端忽略未知键）；删字段、改类型违约；
违约时递增 contract/payload.schema.json 的 version 并同步前端。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCHEMA_PATH = os.path.join(ROOT, "contract", "payload.schema.json")

# Python 类型 -> schema 里的类型名
_TYPE_NAMES = {
    str: "string", int: "integer", float: "number",
    bool: "boolean", list: "array", dict: "object",
    type(None): "null",
}

SCHEMA_VERSION = 4


class PayloadContractError(Exception):
    """payload 违反契约。message 里带全部违约点，方便一次改齐。"""


def load_schema():
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        return json.load(f)


def _check_type(value, decl, where, errors):
    """decl 形如 "string" / "object|null"；dict 声明表示嵌套对象（逐字段递归）。

    2026-11-28 provenance 收敛后 schema 出现首个嵌套对象字段，校验器补递归能力：
    decl = {"confidence":"string","verified":"boolean",...} 时，value 必须是
    dict 且含全部子键、逐键类型匹配；不多不少（闭集，防字段回流）。
    """
    if isinstance(decl, dict):
        if not isinstance(value, dict):
            errors.append("%s: 期望嵌套 object，实际 %s" % (where, type(value).__name__))
            return
        missing = set(decl) - set(value)
        extra = set(value) - set(decl)
        for k in sorted(missing):
            errors.append("%s.%s: 嵌套对象缺必填键" % (where, k))
        for k in sorted(extra):
            errors.append("%s.%s: 嵌套对象出现契约外字段" % (where, k))
        for k in sorted(set(decl) & set(value)):
            _check_type(value[k], decl[k], "%s.%s" % (where, k), errors)
        return
    allowed = [s.strip() for s in decl.split("|")]
    t = _TYPE_NAMES[type(value)]
    if t == "boolean" and "boolean" not in allowed:
        t = "integer" if isinstance(value, int) else t
    if t == "integer" and "integer" not in allowed and "number" in allowed:
        t = "number"   # int 是 number 的合法子集
    if t not in allowed:
        errors.append("%s: 期望 %s，实际 %s(%r)" % (where, decl, t, str(value)[:30]))


def validate(payload):
    """按契约校验 payload，返回错误清单（空列表 = 通过）。"""
    schema = load_schema()
    errors = []

    sv = payload.get("schema_version")
    if sv is None:
        errors.append("顶层缺 schema_version（本契约要求 = %d）" % schema["version"])
    elif sv != schema["version"]:
        errors.append("schema_version=%r 与契约 version=%d 不一致；"
                      "契约演进时两边要同步递增" % (sv, schema["version"]))

    for key, decl in sorted(schema["top_level"]["required"].items()):
        if key == "schema_version":
            continue  # 上面已按版本号语义校验
        if key not in payload:
            errors.append("顶层缺必填键: %s" % key)
        else:
            _check_type(payload[key], decl, "顶层.%s" % key, errors)

    rows = payload.get("rows") or []
    row_schema = schema["row"]["required"]
    for i, row in enumerate(rows):
        for key, decl in sorted(row_schema.items()):
            if key not in row:
                errors.append("rows[%d](%s) 缺必填键: %s" % (i, row.get("name", "?"), key))
            else:
                _check_type(row[key], decl, "rows[%d].%s" % (i, key), errors)
        # 结构不变式：state 的取值域（三态分级是匹配端的基本约定）
        # 2026-11-28 MatchDecision 收敛后，权威状态在 decision 里。
        dec = row.get("decision") or {}
        if dec.get("state") not in ("hit", "inferred", "miss"):
            errors.append("rows[%d].decision.state=%r 不在 {hit,inferred,miss}"
                          % (i, dec.get("state")))
        # 决策日志：每条 reasons 必须带 kind/text，且 primary 恰好一条。
        # 这是「带决策日志的结果」的硬约束——散字段时代没人能验这一点。
        reasons = dec.get("reasons") or []
        kinds = [x.get("kind") for x in reasons if isinstance(x, dict)]
        if len(kinds) != len(reasons):
            errors.append("rows[%d].decision.reasons 存在非对象条目" % i)
        if kinds.count("primary") != 1:
            errors.append("rows[%d].decision.reasons primary 条数=%d，应为 1"
                          % (i, kinds.count("primary")))
        for j, x in enumerate(reasons):
            if not isinstance(x, dict):
                continue
            if not isinstance(x.get("text"), str):
                errors.append("rows[%d].decision.reasons[%d].text 必须是字符串" % (i, j))
    return errors


def ensure_valid(payload):
    """违约即抛 PayloadContractError（带全部违约点，方便一次改齐）。"""
    errors = validate(payload)
    if errors:
        raise PayloadContractError(
            "payload 违反契约 v%d（%d 处）:\n  %s"
            % (SCHEMA_VERSION, len(errors), "\n  ".join(errors[:20])))
