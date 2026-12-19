# -*- coding: utf-8 -*-
"""
v6 · 双选会助手同源服务（标准库，无第三方依赖）。

一条命令同时提供：四端工作台 + 采集端单页 + 采集端写库 + 在线岗位推荐 + 最新报告数据。

    python -X utf8 fair_server.py --port 8102
    浏览器打开 http://127.0.0.1:8102/          （四端工作台：采集 / 企业 / 匹配 / 测试）
    单独进采集端 http://127.0.0.1:8102/fair.html

接口：
    GET  /                              四端工作台（portal.html，默认入口）
    GET  /fair.html                     采集端单页（形式不变）
    GET  /api/fair/active-profile      当前生效的学生画像
    GET  /api/fair/payload             最新三端 payload（报告实时取它）
    POST /api/fair/profile             写画像进 fair_profiles + 重建 payload
    POST /api/fair/recommend-jobs      在线模型推荐岗位（失败自动规则兜底）
    POST /api/jobs-upload              企业端岗位上传（multipart，进隐藏台账）
    GET  /api/fair/health

离线双击 file:// 时页面仍走内置垫片，完全不需要本服务；只有同源 http(s)
才启用在线通道。这样「演示离线可用」和「采集端真能联网 / 真能写库」不冲突。
"""
from __future__ import annotations

import argparse
import glob
import gzip
import hashlib
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.parse
from collections import OrderedDict, deque
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

# pythonw.exe（无控制台启动，开机自启用它）下 sys.stdout / sys.stderr 都是 None。
# BaseHTTPRequestHandler.send_response() 会先 log_request() 写 sys.stderr，再发状态行；
# 于是每个请求都抛 AttributeError，客户端只看到「连接被对端关闭、响应为空」（2026-12-09 实测）。
# 这里给标准流挂 devnull 兜底，保证无控制台启动也能正常响应。
if sys.stdout is None or sys.stderr is None:
    _devnull = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = _devnull
    if sys.stderr is None:
        sys.stderr = _devnull

import fair_ingest          # noqa: E402
import fair_bridge          # noqa: E402
import payload_contract
import cache_guard           # noqa: E402  代码指纹：判断盘上 payload 是否由当前代码生成
import job_recommend        # noqa: E402
import resume_parse         # noqa: E402
import test_sessions        # noqa: E402  v12 测试数据库（只追加的实验日志）
import portal               # noqa: E402  复用企业端搜索/补全接口（/api/filter、/api/lookup、/api/names）
import match_fill           # noqa: E402  提交画像后按新画像重算 llm_match（hit/inferred/miss）
import intent_semantics     # noqa: E402  按需补判意向岗位语义（换画像 / 现场新勾岗位）
import hit_verify           # noqa: E402  按需批量复核命中（现场新意向）
import roster_store         # noqa: E402  参会企业名单落库（企业端导入 → 榜单按名单收口）
import roster_url           # noqa: E402  企业端公开网页名单提取
import repository           # noqa: E402
import clue_inject          # noqa: E402  补充信息线索注入（在线 API 与构建共用）
import auth_srv             # noqa: E402  v8 账号 / 会话 / 场次（登录后画像按人存）
import user_marks           # noqa: E402  用户级「已去 / 已投递」标记（跨场沿用，不参与打分）
import field_feedback        # noqa: E402  现场薪酬反馈：学生提交 → 项目组审核 → 发布
import message_store        # noqa: E402  场次提醒消息（维护者发送 → 学生页内接收）
import site_records          # noqa: E402  现场拍照/原文先写 raw，赛后离线审核
import site_ocr              # noqa: E402  现场海报照片 -> 文字/候选字段（仅建议，不自动通过）
import site_review           # noqa: E402  审核事实解析（CLI 与审核页共用）
import fair_search           # noqa: E402  同批次/同地点/同校场次检索（模拟目录）
import fair_notices          # noqa: E402  南京双选会信息/公告公开检索（维护者手动触发）
import fair_ops              # noqa: E402  维护者运营自动化：定时巡检 + 变化待办
import fair_pipeline         # noqa: E402  名单审批 → 补全 → 逐人匹配 后台流水线
import reservation_store     # noqa: E402  学生预约表 + 名单就绪通知
import display_version       # noqa: E402  展示版本指纹：审核变化只刷新展示

PAGE = os.path.join(ROOT, "demo", "fair.html")
PAYLOAD = os.environ.get("FAIR_PAYLOAD_PATH") or os.path.join(
    repository.DATA, "fair_payload.json")

# 2026-12-12：线上沙箱的鉴权 cookie（__wb_rsc）是**会话级**的，杀掉 app 就丢；
# 而 portal 的 iframe 加载 /fair.html 不带 sharecode，页面内 fetch('/js/*')、
# fetch('/api/*') 也都不带 —— cookie 一没就 403，整个 app 白屏（实测：不带
# sharecode 访问 /fair.html、/js/match.js 全是 403）。
# 这里在返回 HTML 时注入一小段引导脚本：把 URL 里的 sharecode 补到所有同源相对
# 请求上，鉴权不再依赖 cookie。只补参数，不改任何页面逻辑。
_SC_BOOT = (
    b"<script>(function(){try{"
    b"var m=/[?&]sharecode=([^&#]*)/.exec(location.search||'');"
    b"var s=m?decodeURIComponent(m[1]):'';if(!s)return;window.__SC=s;"
    b"var f=window.fetch;if(f){window.fetch=function(u,o){try{"
    b"var t=(typeof u==='string')?u:(u&&u.url)||'';"
    b"if(t.charAt(0)==='/'&&t.charAt(1)!=='/'&&t.indexOf('sharecode=')<0){"
    b"var sep=t.indexOf('?')>=0?'&':'?';"
    b"var n=t+sep+'sharecode='+encodeURIComponent(s);"
    b"u=(typeof u==='string')?n:new Request(n,u);}}catch(e){}"
    b"return f.call(window,u,o);};}"
    b"}catch(e){}})();</script>"
)


def _inject_sc_boot(data: bytes) -> bytes:
    """把 sharecode 引导脚本插到 <head> 之后（先于页面自身脚本执行）。"""
    if b"window.__SC" in data:          # 页面自带（report.js 版）就不再插
        return data
    m = re.search(rb"<head[^>]*>", data, re.I)
    if not m:
        return data
    return data[:m.end()] + _SC_BOOT + data[m.end():]


# ---------------------------------------------------------------- 登录用户 payload
# 全局那份 fair_payload.json 只服务「匿名演示」（当前生效画像）。登录用户各算一份，
# 落在 data/payload/<user_id>.json，绝不写 fair_active / fair_profiles，
# 否则两个学生同时用会互相顶掉画像（这是多用户化最容易漏的坑）。
PAYLOAD_DIR = os.environ.get("FAIR_PAYLOAD_DIR") or os.path.join(repository.DATA, "payload")
_UP_LOCK = threading.Lock()
_UP_LOCKS = {}


def _up_lock(uid):
    with _UP_LOCK:
        lk = _UP_LOCKS.get(uid)
        if lk is None:
            lk = threading.Lock()
            _UP_LOCKS[uid] = lk
        return lk


def _user_payload_spec(user, event_id=None):
    """只读推导某用户该场结果的缓存路径、key 与输入指纹，不构建结果。"""
    uid = user["user_id"]
    prof = (auth_srv.effective_profile(uid, event_id) if event_id
            else auth_srv.get_profile(uid))
    if not prof:
        return {"profile_missing": True, "uid": uid}
    eid = str(prof["event_id"] or "")
    # 历史画像文档里的 fair_id 可能还是旧场次（换场沿用画像时只改了行上的
    # event_id）。本 payload 已按 event_id 取画像，文档口径必须同步盖成本场，
    # 否则严格名单上下文会把旧 fair_id 当未登记场次直接报错。
    _raw_doc = prof.get("document")
    if not isinstance(_raw_doc, dict):
        _raw_doc = {}
    if str(_raw_doc.get("fair_id") or "") != eid:
        _doc = dict(_raw_doc)
        _doc["fair_id"] = eid
        prof = dict(prof, document=_doc)
    safe_eid = re.sub(r"[^A-Za-z0-9_.-]", "_", eid)[:80] or "default"
    path = os.path.join(PAYLOAD_DIR, uid + "__" + safe_eid + ".json")
    # 匹配缓存只认画像 + 本场岗位内容 + 实际档案版本 + 代码；审核/撤销只改展示，
    # 不换 key，不重跑匹配。仅改同名企业岗位文本也必须让旧结果失效。
    _ctx = (fair_bridge.strict_event_context() if event_id
            else fair_bridge.legacy_event_context())
    with _ctx:
        _ifp = fair_bridge.input_fingerprint(eid, prof.get("document") or {})
    _k_args = [eid, prof["updated_at"]]
    if prof.get("inherited"):
        # 只有沿用往场画像时才把来源写进 key。本场自有画像保持旧 key 不变，
        # 避免“沿用画像”上线把全部老缓存判成 stale（企业端一直“等待结果”）。
        _k_args += [True, str(prof.get("from_event_id") or "")]
    _k_args += [_ifp["input_fp"], _ifp["roster_fp"], _ifp["meta_fp"],
                _ifp["archive_fp"], _ifp["profile_fp"],
                _ifp["profile_doc_fp"], _ifp["code_fp"],
                _ifp.get("match_ctx") or fair_bridge.match_context()]
    key = cache_guard.key("fair_payload_user", *_k_args)
    return {"profile_missing": False, "uid": uid, "prof": prof, "eid": eid,
            "path": path, "ifp": _ifp, "key": key,
            "profile_inherited": bool(prof.get("inherited")),
            "profile_from_event": str(prof.get("from_event_id") or ""),
            "profile_from_event_name": str(prof.get("from_event_name") or "")}


def _user_payload(user, event_id=None, *, build=True):
    """按登录用户自己的画像算 payload，带盘缓存（画像变了或代码变了才重算）。

    event_id 显式指定场次；不给则沿用「最近更新的一份」以兼容旧调用。
    缓存按 用户 + 场次 分文件，切回上一场直接命中，不拿错场次的榜单。
    build=False 时只读盘上已生成结果；缺结果返回 `_cache_missing`，
    由调用方转后台预生成，不在学生请求里同步匹配。
    """
    uid = user["user_id"]
    spec = _user_payload_spec(user, event_id)
    if spec.get("profile_missing"):
        return {"ok": False, "profile_missing": True,
                "note": "这个账号还没有提交过这场画像" if event_id
                        else "这个账号还没提交过画像"}
    os.makedirs(PAYLOAD_DIR, exist_ok=True)
    prof = spec["prof"]
    eid = spec["eid"]
    path = spec["path"]
    _ifp = spec["ifp"]
    key = spec["key"]
    disp = display_version.for_event(eid)

    def _hit():
        try:
            with open(path, encoding="utf-8") as f:
                cached = json.load(f)
            return cached if (cached.get("_user_meta") or {}).get("key") == key else None
        except Exception:
            return None

    def _attach_inherited(payload):
        if isinstance(payload, dict):
            payload["profile_inherited"] = bool(spec.get("profile_inherited"))
            payload["profile_from_event"] = spec.get("profile_from_event") or ""
            payload["profile_from_event_name"] = spec.get("profile_from_event_name") or ""
        return payload

    def _save(payload):
        _attach_inherited(payload)
        payload.setdefault("_user_meta", {}).update({
            "key": key, "user_id": uid, "event_id": prof["event_id"],
            "updated_at": prof["updated_at"], "display_fp": disp,
            "input_fp": _ifp.get("input_fp", ""),
            "roster_fp": _ifp.get("roster_fp", ""),
            "meta_fp": _ifp.get("meta_fp", ""),
            "archive_fp": _ifp.get("archive_fp", ""),
            "profile_fp": _ifp.get("profile_fp", ""),
            "profile_doc_fp": _ifp.get("profile_doc_fp", ""),
            "code_fp": _ifp.get("code_fp", "")})
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, path)
        return payload

    def _redecorate(payload):
        """同一份基础报告上重挂历史：先清后挂，无合法来源就为空。"""
        try:
            site_records.attach_history(payload.get("rows") or [], eid)
        except Exception:
            traceback.print_exc()
        payload["display_fp"] = disp
        payload.setdefault("_user_meta", {})["display_fp"] = disp
        return _save(payload)

    got = _hit()
    if got is not None:
        if (got.get("_user_meta") or {}).get("display_fp") != disp:
            return _redecorate(got)
        return _attach_inherited(got)
    if not build:
        return {"ok": False, "_cache_missing": True, "event_id": prof["event_id"],
                "profile_missing": False}
    with _up_lock(uid):
        got = _hit()
        if got is not None:
            if (got.get("_user_meta") or {}).get("display_fp") != disp:
                return _redecorate(got)
            return _attach_inherited(got)
        _bctx = (fair_bridge.strict_event_context() if event_id
                 else fair_bridge.legacy_event_context())
        with _bctx:
            payload = fair_bridge.build_preview(prof["document"])
        try:
            clue_inject.inject(payload)   # 线索库注入，和全局那份口径一致
        except Exception:
            traceback.print_exc()
        payload["display_fp"] = disp
        return _save(payload)


# ---- 匹配结果线上预生成（后台算好落盘，手机只取下放结果）----------------
_USER_GEN = {}
_USER_GEN_LOCK = threading.Lock()


def _ugen_key(uid, event_id):
    return "%s|%s" % (str(uid or ""), str(event_id or ""))


def _user_gen_busy(uid, event_id):
    with _USER_GEN_LOCK:
        st = _USER_GEN.get(_ugen_key(uid, event_id))
        return bool(st and st.get("busy"))


def _user_gen_info(uid, event_id):
    with _USER_GEN_LOCK:
        st = _USER_GEN.get(_ugen_key(uid, event_id))
        return dict(st) if st else {}


def _claim_user_gen(uid, event_id, rejudge=False):
    key = _ugen_key(uid, event_id)
    with _USER_GEN_LOCK:
        st = _USER_GEN.get(key)
        if st and st.get("busy"):
            st["pending"] = True
            if rejudge:
                st["rejudge_pending"] = True
            return False
        _USER_GEN[key] = {
            "busy": True, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
            "done": None, "error": None, "pending": False,
            "rejudge_pending": bool(rejudge),
            "event_id": str(event_id or ""), "user_id": str(uid or ""),
        }
        return True


def _gen_user_payload_once(uid, event_id, rejudge=False):
    prof = auth_srv.effective_profile(uid, event_id) or {}
    doc = prof.get("document") or {}
    if not doc:
        return None
    if rejudge:
        try:
            fair_bridge.rejudge_profile(doc, workers=10)
        except Exception as exc:                       # noqa: BLE001
            traceback.print_exc()
            print("[pregen] 重判失败（继续用现有结论）：%s: %s"
                  % (type(exc).__name__, exc))
    _invalidate_user_payload(uid, event_id)
    user = auth_srv.user_by_id(uid) or {"user_id": uid}
    return _user_payload(user, event_id)


def _run_user_gen(uid, event_id):
    key = _ugen_key(uid, event_id)
    last_err = None
    while True:
        with _USER_GEN_LOCK:
            st = _USER_GEN.get(key) or {}
            rej = bool(st.get("rejudge_pending"))
            st["rejudge_pending"] = False
        try:
            _res = _gen_user_payload_once(uid, event_id, rejudge=rej)
            last_err = None if _res else "empty_payload: profile_missing"
        except Exception as exc:                       # noqa: BLE001
            traceback.print_exc()
            _loc = ""
            try:
                _tb = traceback.extract_tb(exc.__traceback__)
                if _tb:
                    _loc = " @ %s:%d" % (os.path.basename(_tb[-1].filename),
                                         _tb[-1].lineno)
            except Exception:
                _loc = ""
            last_err = "%s: %s%s" % (type(exc).__name__, str(exc)[:200], _loc)
        with _USER_GEN_LOCK:
            st = _USER_GEN.get(key)
            if st is None:
                break
            if st.get("pending"):
                st["pending"] = False
                continue
            st["busy"] = False
            st["done"] = time.strftime("%Y-%m-%d %H:%M:%S")
            st["error"] = last_err
            break
    return last_err


def _precompute_user_async(user, event_id, rejudge=False):
    """提交画像后后台预生成该用户本场匹配结果；已在生成则排队重跑。"""
    uid = str((user or {}).get("user_id") or "").strip()
    eid = str(event_id or "").strip()
    if not uid or not eid:
        return False
    if not _claim_user_gen(uid, eid, rejudge=rejudge):
        return False
    threading.Thread(target=_run_user_gen, args=(uid, eid), daemon=True).start()
    return True


def _gen_user_for_pipeline(uid, event_id):
    """流水线逐人生成入口：复用既有生成，返回只读核对结果；不把异常当成功。"""
    uid = str(uid or "").strip()
    eid = str(event_id or "").strip()
    if not uid or not eid:
        return {"status": "unreadable", "reason": "missing_ids"}
    try:
        if not auth_srv.effective_profile(uid, eid):
            return _inspect_user_result(uid, eid)
    except Exception:                                  # noqa: BLE001
        traceback.print_exc()
    if _claim_user_gen(uid, eid, rejudge=False):
        _run_user_gen(uid, eid)
    else:
        # 同一用户正在别处生成：等它结束再核对产物，不重复并发写同一文件。
        deadline = time.time() + 60
        while time.time() < deadline:
            st = _user_gen_info(uid, eid)
            if not st.get("busy") and not st.get("pending"):
                break
            time.sleep(0.05)
    return _inspect_user_result(uid, eid)


def _pregenerate_event_payloads(event_id):
    """名单重建后，只为已预约本场且提交过画像的学生预生成并核对产物。"""
    eid = str(event_id or "").strip()
    if not eid:
        return 0
    try:
        uids = reservation_store.list_user_ids(eid)
    except Exception:                                  # noqa: BLE001
        traceback.print_exc()
        return 0
    done = 0
    for uid in uids:
        try:
            if not auth_srv.effective_profile(uid, eid):
                continue
        except Exception:                              # noqa: BLE001
            traceback.print_exc()
            continue
        if not _claim_user_gen(uid, eid, rejudge=False):
            continue
        _run_user_gen(uid, eid)
        # 生成函数返回错误/没产物都不算成功：以本场个人产物核对为准。
        try:
            info = _inspect_user_result(uid, eid) or {}
        except Exception:                              # noqa: BLE001
            traceback.print_exc()
            continue
        if info.get("status") in ("ready", "zero_hit"):
            done += 1
    return done


# ---- 企业端“等待结果”自动补算：pending/stale 的预约学生后台排队重算 ----------
_AUTO_GEN_LOCK = threading.Lock()
_AUTO_GEN_QUEUE = deque()
_AUTO_GEN_QUEUED = set()
_AUTO_GEN_LAST = {}
_AUTO_GEN_RUNNING = {"busy": False}
_AUTO_GEN_COOLDOWN = 60


def _auto_regen_collect(items, event_id="", force=False):
    """把 pending/stale 的预约学生加入后台补算队列（去重 + 冷却 + 单线程串行）。"""
    eid_filter = str(event_id or "").strip()
    now = time.time()
    added = []
    with _AUTO_GEN_LOCK:
        for it in items or []:
            if not isinstance(it, dict):
                continue
            eid = str(it.get("event_id") or "")
            if eid_filter and eid != eid_filter:
                continue
            if it.get("expired") or it.get("expired_pending"):
                continue
            if not (int(it.get("roster_count") or 0) > 0):
                continue
            if not (int(it.get("processing_count") or 0) > 0
                    or int(it.get("stale_count") or 0) > 0):
                continue
            for sub in it.get("subscribers") or []:
                if not isinstance(sub, dict):
                    continue
                if str(sub.get("result_status") or "") not in ("pending", "stale"):
                    continue
                if not sub.get("has_profile"):
                    continue
                uid = str(sub.get("user_id") or "").strip()
                if not uid:
                    continue
                k = (uid, eid)
                if k in _AUTO_GEN_QUEUED:
                    continue
                if not force and now - _AUTO_GEN_LAST.get(k, 0) < _AUTO_GEN_COOLDOWN:
                    continue
                _AUTO_GEN_LAST[k] = now
                _AUTO_GEN_QUEUED.add(k)
                _AUTO_GEN_QUEUE.append(k)
                added.append(k)
        start = bool(added) and not _AUTO_GEN_RUNNING["busy"]
        if start:
            _AUTO_GEN_RUNNING["busy"] = True
    if start:
        threading.Thread(target=_auto_regen_worker, daemon=True).start()
    return len(added)


def _auto_regen_worker():
    while True:
        with _AUTO_GEN_LOCK:
            if not _AUTO_GEN_QUEUE:
                _AUTO_GEN_RUNNING["busy"] = False
                return
            uid, eid = _AUTO_GEN_QUEUE.popleft()
            _AUTO_GEN_QUEUED.discard((uid, eid))
        try:
            if _claim_user_gen(uid, eid, rejudge=False):
                _run_user_gen(uid, eid)
        except Exception:                              # noqa: BLE001
            traceback.print_exc()


def _invalidate_user_payload(uid, event_id=None):
    """删盘上缓存；给了场次只删那份，没给就把这个用户的全部场次都删掉。"""
    try:
        pats = [os.path.join(PAYLOAD_DIR, glob.escape(uid) + ".json")]
        if event_id:
            safe_eid = re.sub(r"[^A-Za-z0-9_.-]", "_", str(event_id))[:80] or "default"
            pats.append(os.path.join(PAYLOAD_DIR,
                                     glob.escape(uid) + "__" + glob.escape(safe_eid) + ".json"))
        else:
            pats.append(os.path.join(PAYLOAD_DIR, glob.escape(uid) + "__*.json"))
        for pat in pats:
            for p in glob.glob(pat):
                try:
                    os.remove(p)
                except OSError:
                    pass
    except OSError:
        pass

# ---------------------------------------------------------------- 消息中心 / 匹配速览展示字段
_META_DATE_RE = re.compile(r"^\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?")
_META_TIME_RE = re.compile(r"\d{1,2}:\d{2}")


def _place_from_meta(meta, school=""):
    """从运营快照的 meta（日期 · 学校 · 地点）里取地点；取不到返回空串。"""
    out = []
    for part in re.split(r"[·•|]", str(meta or "")):
        part = part.strip()
        if not part:
            continue
        if _META_DATE_RE.match(part) or _META_TIME_RE.search(part):
            continue
        if school and part == school:
            continue
        if part.endswith("大学") or part.endswith("学院"):
            continue
        if part not in out:
            out.append(part)
    return " · ".join(out)[:120]


def _when_from_meta(meta, held_on=""):
    for part in re.split(r"[·•|]", str(meta or "")):
        part = part.strip()
        if part and _META_DATE_RE.match(part):
            return part[:40]
    return str(held_on or "").strip()[:40]


def _event_display_info(event_id, cache=None):
    """场次展示信息：events 表 + 运营快照 meta 里的时间/地点补充，缺项留空。"""
    eid = str(event_id or "").strip()
    if cache is not None and eid in cache:
        return cache[eid]
    ev = auth_srv.get_event(eid) if eid else None
    info = {
        "event_id": eid,
        "name": str((ev or {}).get("name") or ""),
        "school": str((ev or {}).get("school") or ""),
        "held_on": str((ev or {}).get("held_on") or ""),
        "when": str((ev or {}).get("held_on") or ""),
        "place": "",
    }
    meta = ""
    if eid:
        try:
            with repository.connect() as con:
                tables = {r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                if "fair_event_links" in tables and "fair_ops_snapshots" in tables:
                    row = con.execute(
                        "SELECT s.meta FROM fair_event_links l JOIN fair_ops_snapshots s"
                        " ON s.item_key=l.item_key WHERE l.event_id=?",
                        (eid,)).fetchone()
                    if row:
                        meta = str(row["meta"] or "")
                if not meta and "fair_ops_tasks" in tables:
                    row = con.execute(
                        "SELECT payload_json FROM fair_ops_tasks WHERE payload_json"
                        " LIKE ? ORDER BY id DESC LIMIT 1",
                        ("%\"event_id\"%: \"" + eid + "\"%",)).fetchone()
                    if row:
                        try:
                            pj = json.loads(row["payload_json"] or "{}")
                        except Exception:
                            pj = {}
                        meta = str((pj or {}).get("meta") or "")
        except Exception:
            traceback.print_exc()
    if meta:
        info["place"] = _place_from_meta(meta, info["school"])
        w = _when_from_meta(meta, info["held_on"]) or info["when"]
        if w:
            info["when"] = w
    if cache is not None:
        cache[eid] = info
    return info


def _message_category(kind, title="", is_public=False):
    """把内部通知类型映射到界面展示类别：new/reserve/ready/settled/notice。"""
    k = str(kind or "")
    t = str(title or "")
    if k == "new_event":
        return "new"
    if k == "match_ready" or k.startswith("match_ready:") \
            or k.startswith("test_match_ready:"):
        return "ready"
    if k == "reserve_ack":
        return "reserve"
    if k.startswith("reminder"):
        return "reserve"
    if "匹配结果已就绪" in t or "匹配已就绪" in t:
        return "ready"
    if "名单已定稿" in t:
        return "settled"
    if "预约提醒" in t:
        return "reserve"
    return "notice"


def _message_key(item_id):
    nid = int(item_id or 0)
    return ("n:%d" % abs(nid)) if nid < 0 else ("m:%d" % nid)


def _collect_user_messages(user_id, eid, scope="", after=0, limit=50):
    """登录用户可见消息：公共消息（当前场/已预约场）+ 个人通知，保持原去重口径。"""
    if scope == "all":
        eids = [eid]
        try:
            for sub in reservation_store.list_for_user(user_id):
                seid = str(sub.get("event_id") or "").strip()
                if seid and seid not in eids and auth_srv.event_exists(seid):
                    eids.append(seid)
        except Exception:                          # noqa: BLE001
            traceback.print_exc()
        items = message_store.list_messages_any(eids, after=after, limit=limit)
    else:
        items = message_store.list_messages(eid, after=after, limit=limit)
    notes = reservation_store.list_user_notifications(user_id, limit=limit)
    pub_sigs = {(str(it.get("event_id") or ""),
                 str(it.get("title") or ""),
                 str(it.get("body") or "")) for it in items}
    merged = []
    for n in notes:
        kind = n.get("kind") or ""
        if scope != "all" and kind != "new_event" \
                and str(n.get("event_id") or "") != eid:
            continue
        if kind.startswith("reminder:") and (
                str(n.get("event_id") or ""),
                str(n.get("title") or ""),
                str(n.get("body") or "")) in pub_sigs:
            continue
        nid = -int(n["id"])
        merged.append({
            "id": nid, "seq": nid, "event_id": n["event_id"],
            "title": n["title"], "body": n["body"],
            "sender": n.get("sender") or "系统通知",
            "created_at": n["created_at"],
            "kind": kind or "new_event",
        })
    merged.extend(items)
    last_seq = max([after] + [int(it["id"]) for it in items])
    return merged, last_seq


def _decorate_message(it, read_keys, event_cache):
    """补展示字段（类别 / 场次名 / 日期 / 地点 / 已读）并保留原有兼容键。"""
    item = dict(it)
    nid = int(item.get("id") or 0)
    kind = str(item.get("kind") or ("notice" if nid > 0 else "new_event"))
    item["kind"] = kind
    item["message_id"] = abs(nid)
    item["key"] = _message_key(nid)
    item["category"] = _message_category(kind, item.get("title"),
                                         is_public=nid > 0)
    item["read"] = item["key"] in read_keys
    info = _event_display_info(item.get("event_id"), event_cache)
    item["event_name"] = info["name"]
    item["school"] = info["school"]
    item["held_on"] = info["held_on"]
    item["when"] = info["when"]
    item["place"] = info["place"]
    return item


def _preview_off_rank(row):
    bf = row.get("biz_fit") or {}
    return bf.get("fit") == "no" and not row.get("state_recalc")


def _preview_state(row):
    st = str(row.get("state") or "").strip()
    if not st:
        st = str((row.get("decision") or {}).get("state") or "").strip()
    return st


def _preview_fit_label(row):
    state = _preview_state(row)
    recheck = row.get("biz_recheck") or {}
    infer = row.get("infer_matches_backend") or []
    if state == "hit":
        if str(recheck.get("code") or "") == "code_edge" or recheck.get("weak"):
            return "有限对口"
        return "明确对口"
    if infer:
        return "推断命中"
    return "待核实"


def _preview_primary_job(row):
    """沿用原报告顺序取代表岗：真实命中优先；非命中只能显示带来源提示的推断岗。"""
    state = _preview_state(row)
    hits = [str(x).strip() for x in (row.get("hits") or [])
            if str(x or "").strip()]
    decision = row.get("decision") or {}
    raw_matched = decision.get("matched_jobs")
    if raw_matched is None:
        raw_matched = row.get("matched_jobs") or []
    matched = []
    for x in raw_matched:
        t = x if isinstance(x, str) else (x or {}).get("title")
        if str(t or "").strip():
            matched.append(str(t).strip())
    intents = [str(m.get("job") or "").strip()
               for m in (row.get("intent_matches_backend") or [])
               if isinstance(m, dict) and str(m.get("job") or "").strip()]
    infers = [str(m.get("job") or "").strip()
              for m in (row.get("infer_matches_backend") or [])
              if isinstance(m, dict) and str(m.get("job") or "").strip()]
    if state == "hit":
        for t in (hits or matched or intents):
            if t:
                return {"title": t, "inferred": False, "source": "matched"}
    if infers:
        return {"title": infers[0], "inferred": True, "source": "inferred",
                "note": "推断岗位，非本场公布原文，请以现场为准"}
    return None


def _preview_tags(row, job):
    tags = [_preview_fit_label(row)]
    if job and job.get("inferred") and "推断岗位" not in tags:
        tags.append("推断岗位")
    for m in ((row.get("intent_matches_backend") or [])
              + (row.get("infer_matches_backend") or [])):
        if not isinstance(m, dict):
            continue
        it = str(m.get("intent") or "").strip()
        if it and it not in tags:
            tags.append(it)
        if len(tags) >= 3:
            break
    return tags[:3]


def _preview_score(row):
    raw = row.get("score")
    if isinstance(raw, bool) or raw is None or raw == "":
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if val != val or val in (float("inf"), float("-inf")):
        return None
    return int(val) if val.is_integer() else round(val, 1)


def _match_preview_item(row, idx):
    job = _preview_primary_job(row)
    score = _preview_score(row)
    return {
        "rank": idx + 1,
        "name": str(row.get("name") or ""),
        "booth": str(row.get("booth") or "").strip(),
        "score": score,
        "score_type": "composite" if score is not None else "",
        "fit_label": _preview_fit_label(row),
        "job": job,
        "inferred": bool(job and job.get("inferred")),
        "tags": _preview_tags(row, job),
    }


def _result_fingerprint(payload, event_id):
    """只按显著结果内容生成版本指纹，排除时间/代码/备注等非结果字段。"""
    rows = [r for r in (payload.get("rows") or [])
            if isinstance(r, dict) and not _preview_off_rank(r)]
    sig = []
    for r in rows:
        job = _preview_primary_job(r) or {}
        decision = r.get("decision") or {}
        raw_matched = decision.get("matched_jobs")
        if raw_matched is None:
            raw_matched = r.get("matched_jobs") or []
        matched = []
        for x in raw_matched:
            t = x if isinstance(x, str) else (x or {}).get("title")
            if str(t or "").strip():
                matched.append(str(t).strip())
        intents = [str(m.get("job") or "").strip()
                   for m in (r.get("intent_matches_backend") or [])
                   if isinstance(m, dict) and str(m.get("job") or "").strip()]
        infers = [str(m.get("job") or "").strip()
                  for m in (r.get("infer_matches_backend") or [])
                  if isinstance(m, dict) and str(m.get("job") or "").strip()]
        hits = [str(x).strip() for x in (r.get("hits") or [])
                if str(x or "").strip()]
        sig.append([
            str(r.get("name") or ""),
            str(r.get("booth") or "").strip(),
            _preview_score(r),
            _preview_state(r),
            _preview_fit_label(r),
            str(job.get("title") or ""),
            bool(job.get("inferred")),
            _preview_tags(r, job),
            sorted(hits), sorted(matched), sorted(intents), sorted(infers),
        ])
    blob = {"event_id": str(event_id or ""), "zero_hit": not sig, "rows": sig}
    raw = json.dumps(blob, ensure_ascii=False, separators=(",", ":"),
                     default=str)
    return hashlib.blake2b(raw.encode("utf-8"), digest_size=12).hexdigest()


def _inspect_user_result(uid, event_id):
    """只读核对某预约者的当前结果状态；不构建、不重判、不修改任何文件。"""
    uid = str(uid or "").strip()
    eid = str(event_id or "").strip()
    out = {"user_id": uid, "event_id": eid, "status": "pending",
           "result_fp": "", "reason": ""}
    if not eid:
        out.update(status="roster_missing", reason="missing_event")
        return out
    try:
        spec = _user_payload_spec({"user_id": uid}, eid)
    except Exception as exc:                          # noqa: BLE001
        out.update(status="unreadable",
                   reason="spec_error:%s" % type(exc).__name__)
        return out
    if spec.get("profile_missing"):
        out.update(status="profile_missing", reason="profile_missing")
        return out
    try:
        names = roster_store.get_names(eid)
    except Exception:                                 # noqa: BLE001
        names = []
    if not names:
        out.update(status="roster_missing", reason="roster_not_published")
        return out
    path = spec["path"]
    key = spec["key"]
    _ifp = spec["ifp"]
    try:
        with open(path, encoding="utf-8") as f:
            cached = json.load(f)
    except FileNotFoundError:
        gi = _user_gen_info(uid, eid)
        if gi.get("busy") or gi.get("pending"):
            out.update(status="pending", reason="generating")
        elif gi.get("error"):
            out.update(status="failed",
                       reason=str(gi.get("error") or "生成失败")[:200])
        else:
            out.update(status="pending", reason="not_generated")
        return out
    except Exception:                                 # noqa: BLE001
        out.update(status="unreadable", reason="cache_unreadable")
        return out
    if not isinstance(cached, dict):
        out.update(status="unreadable", reason="cache_not_object")
        return out
    meta = cached.get("_user_meta")
    if not isinstance(meta, dict):
        out.update(status="unreadable", reason="meta_missing")
        return out
    if meta.get("key") != key:
        out.update(status="stale", reason="result_version_changed")
        return out
    for field in ("input_fp", "roster_fp", "meta_fp", "profile_fp",
                  "profile_doc_fp", "code_fp"):
        if field in meta and str(meta.get(field) or "") != str(_ifp.get(field) or ""):
            out.update(status="stale", reason="fingerprint_changed")
            return out
    if cached.get("ok") is False:
        out.update(status="unreadable", reason="payload_not_ok")
        return out
    rows = cached.get("rows")
    roster = cached.get("roster")
    if not isinstance(rows, list) or not isinstance(roster, dict):
        out.update(status="unreadable", reason="payload_structure_invalid")
        return out
    if roster.get("pending"):
        out.update(status="pending", reason="roster_pending")
        return out
    try:
        rcount = int(roster.get("count") or 0)
    except (TypeError, ValueError):
        rcount = 0
    if rcount <= 0:
        out.update(status="roster_missing", reason="roster_count_empty")
        return out
    visible = [r for r in rows
               if isinstance(r, dict) and not _preview_off_rank(r)]
    out.update({
        "status": "ready" if visible else "zero_hit",
        "result_fp": _result_fingerprint(cached, eid),
        "roster_count": rcount,
        "visible_rows": len(visible),
    })
    return out


def _match_preview_for_user(user, event_id):
    """读该用户该场已有排名原序前五；不重打分、不混场次。"""
    uid = user["user_id"]
    eid = str(event_id or "").strip()
    info = _event_display_info(eid)
    base = {"ok": True, "event_id": eid, "event": info,
            "total_companies": 0, "matched_total": 0, "has_more": False,
            "items": [], "status": "empty"}
    try:
        total = len(roster_store.get_names(eid) or [])
    except Exception:
        traceback.print_exc()
        total = 0
    base["total_companies"] = total
    prof = auth_srv.effective_profile(uid, eid)
    if not prof:
        base["status"] = "profile_missing"
        return base
    payload = _user_payload(user, eid)
    if not isinstance(payload, dict) or payload.get("ok") is False:
        if isinstance(payload, dict) and payload.get("profile_missing"):
            base["status"] = "profile_missing"
            return base
        if isinstance(payload, dict) and payload.get("computing"):
            base["status"] = "generating"
            return base
        raise RuntimeError("payload unavailable")
    roster_block = payload.get("roster") or {}
    cnt = roster_block.get("count")
    if isinstance(cnt, int) and cnt > 0:
        base["total_companies"] = cnt
    rows = [r for r in (payload.get("rows") or [])
            if isinstance(r, dict) and not _preview_off_rank(r)]
    if not rows:
        base["status"] = "generating" if roster_block.get("pending") else "empty"
        return base
    base["status"] = "ready"
    base["matched_total"] = len(rows)
    base["has_more"] = len(rows) > 5
    base["items"] = [_match_preview_item(r, i) for i, r in enumerate(rows[:5])]
    return base


# 企业端岗位上传的隐藏台账：只收不展 —— 页面上永远不列库内企业/岗位清单。
JOBS_UPLOAD_LOG = os.path.join(repository.DATA, "job_uploads.json")
JOBS_UPLOAD_FILES = os.path.join(repository.DATA, "job_uploads_files")
SITE_PHOTOS = os.environ.get("FAIR_SITE_PHOTOS") or os.path.join(repository.DATA, "site_photos")


def _parse_multipart(content_type: str, raw: bytes):
    """从 multipart/form-data 里取文本字段与文件（Python 3.13 无 cgi 模块）。

    返回 (fields: dict[str, str], files: list[(filename, bytes)])。
    """
    fields, files = {}, []
    header = ("Content-Type: " + (content_type or "") + "\r\n"
              "MIME-Version: 1.0\r\n\r\n").encode("utf-8")
    msg = BytesParser(policy=policy.default).parsebytes(header + raw)
    parts = (list(msg.iter_parts()) if hasattr(msg, "iter_parts")
             else [p for p in msg.walk() if not p.is_multipart()])
    for part in parts:
        cd = part.get("Content-Disposition", "")
        name_m = re.search(r'name="([^"]+)"', cd)
        if not name_m:
            continue
        name = name_m.group(1)
        filename = part.get_filename()
        if filename:
            files.append((filename, part.get_payload(decode=True) or b""))
        else:
            fields[name] = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    return fields, files


def _sniff_image_ext(data: bytes) -> str:
    """按文件头识别图片类型，未知类型返回空串；不信任用户给的扩展名。"""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return ".gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith(b"BM"):
        return ".bmp"
    return ""


def _save_site_photo(filename: str, data: bytes) -> str:
    """现场照片落盘，返回相对 ent_tools 的路径；照片本身不上传云端。"""
    ext = _sniff_image_ext(data)
    if not ext:
        raise ValueError("只支持 JPG / PNG / WebP / GIF / BMP 照片。")
    os.makedirs(SITE_PHOTOS, exist_ok=True)
    stem = os.path.splitext(os.path.basename(filename or ""))[0]
    stem = re.sub(r"[^\w\-\u4e00-\u9fff]", "_", stem).strip("_")[:40] or "photo"
    ts = time.strftime("%Y%m%d-%H%M%S")
    digest = hashlib.md5(data).hexdigest()[:8]
    path = os.path.join(SITE_PHOTOS, "%s_%s_%s%s" % (ts, digest, stem, ext))
    with open(path, "wb") as f:
        f.write(data)
    return os.path.relpath(path, HERE)


def _site_ocr_worker(record_id, data):
    """后台识别，不阻塞上传；失败只记状态，不写假文字。"""
    try:
        got = site_ocr.recognize(data)
        text = (got.get("text") or "").strip()
        site_records.set_ocr(record_id, "done" if text else "failed", text or "")
        if text:
            print("[现场OCR] %s 识别 %d 字" % (record_id, len(text)))
    except Exception as exc:                     # noqa: BLE001
        try:
            site_records.set_ocr(record_id, "failed", "")
        except Exception:
            pass
        print("[现场OCR] %s 失败：%s: %s" % (record_id, type(exc).__name__, exc))


def _site_item(r):
    """审核页用的单条记录（不暴露服务器绝对路径）。"""
    try:
        cand = site_ocr.candidates(r.get("ocr_text") or "")
    except Exception:
        cand = []
    return {
        "record_id": r.get("record_id"), "fair_id": r.get("fair_id"),
        "company": r.get("company"), "kind": r.get("kind"),
        "raw_text": r.get("raw_text") or "", "ocr_text": r.get("ocr_text") or "",
        "ocr_status": r.get("ocr_status") or "none",
        "review_status": r.get("review_status"), "created_at": r.get("created_at"),
        "reviewed_at": r.get("reviewed_at") or "",
        "has_photo": bool(r.get("photo_path")),
        "photo_url": ("/api/fair/site-photo?record_id=" + urllib.parse.quote(r["record_id"]))
                     if r.get("photo_path") else "",
        "candidates": cand,
    }


def _save_job_upload(text: str, url: str, files) -> int:
    """岗位上传只进隐藏台账：正文截断存档、附件落盘，返回记录条数。

    页面只收到条数确认；库内清单、台账内容都不通过任何接口回显给企业端。
    """
    os.makedirs(JOBS_UPLOAD_FILES, exist_ok=True)
    try:
        with open(JOBS_UPLOAD_LOG, encoding="utf-8") as f:
            entries = json.load(f)
    except Exception:
        entries = []

    ts = time.strftime("%Y%m%d-%H%M%S")
    saved = []
    for i, (fname, data) in enumerate(files or [], 1):
        safe = re.sub(r"[^\w.\-\u4e00-\u9fff]", "_", os.path.basename(fname)) or "file"
        path = os.path.join(JOBS_UPLOAD_FILES, "%s_%d_%s" % (ts, i, safe))
        try:
            with open(path, "wb") as f:
                f.write(data)
            saved.append({"name": fname, "size": len(data), "saved": True})
        except Exception:
            saved.append({"name": fname, "size": len(data), "saved": False})

    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    entries.append({
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "url": url or "",
        "line_count": len(lines),
        "text_head": (text or "")[:400],
        "files": saved,
    })
    with open(JOBS_UPLOAD_LOG, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=1)
    return len(lines) + len(saved)


def _payload_titles():
    """payload 里出现过的全部企业岗位名，给按需语义补判当候选池用。"""
    try:
        with open(PAYLOAD, encoding="utf-8") as f:
            p = json.load(f)
    except Exception:
        return []
    out = set()
    for r in p.get("rows") or []:
        for t in (r.get("job_titles") or []):
            if t:
                out.add(str(t).strip())
        for t in (r.get("matched_jobs") or []):
            if t:
                out.add(str(t).strip())
    return sorted(out)


# ---- 提交画像后按新画像重算 llm_match（hit/inferred/miss）----
# 这是「画像影响命中/排除判定」的关键闭环：之前 llm_match 是某次全量重算冻结的
# 旧画像结论，换学生后只重算分数、不重算命中，导致报告里出现上一个学生的意向岗位。
# 现在提交画像即后台跑 match_fill --force，跑完再 build()，前端轮询拿到新报告。
_RECOMPUTE = {"busy": False, "started": None, "done": None,
              "error": None, "profile": None, "lock": threading.Lock()}
_SEM_LOCK = threading.Lock()      # 同一时刻只跑一次语义补判，避免并发重复调模型

# ---- 换画像预览结果缓存 ----
# 同一份画像反复预览（学生点进完整报告、再返回、再点下一家）不该每次都把
# 145 家企业重算一遍：每次 build_preview 要几秒，点一次详情就等一次。
# 按 doc 的内容哈希做键，只留最近几份，库变了或画像变了自然换键。
_PREVIEW_CACHE = OrderedDict()
_PREVIEW_CACHE_MAX = 6
_PREVIEW_CACHE_LOCK = threading.Lock()
_PREVIEW_CACHE_TTL = 600.0        # 10 分钟；库改动后由 _preview_cache_clear() 主动清


def _preview_cache_clear():
    with _PREVIEW_CACHE_LOCK:
        _PREVIEW_CACHE.clear()


def _preview_cache_get(key):
    with _PREVIEW_CACHE_LOCK:
        item = _PREVIEW_CACHE.get(key)
        if not item:
            return None
        ts, payload = item
        if time.time() - ts > _PREVIEW_CACHE_TTL:
            _PREVIEW_CACHE.pop(key, None)
            return None
        _PREVIEW_CACHE.move_to_end(key)
        return payload


def _preview_cache_put(key, payload):
    with _PREVIEW_CACHE_LOCK:
        _PREVIEW_CACHE[key] = (time.time(), payload)
        _PREVIEW_CACHE.move_to_end(key)
        while len(_PREVIEW_CACHE) > _PREVIEW_CACHE_MAX:
            _PREVIEW_CACHE.popitem(last=False)


def _recompute_worker():
    with _RECOMPUTE["lock"]:
        _RECOMPUTE["busy"] = True
        try:
            _RECOMPUTE["started"] = time.strftime("%Y-%m-%d %H:%M:%S")
            _RECOMPUTE["error"] = None
            _companies, _llm, _raw = fair_bridge.read_db()
            _raw = cache_guard.normalize_profile_doc(_raw)
            _prof = fair_bridge.profile_from(_raw)
            _RECOMPUTE["profile"] = "%s / 意向 %s" % (
                _prof.get("major"), "、".join(_prof.get("intended_jobs") or []))
            match_fill.fill(force=True, batch=8, workers=5, profile=_prof)
            fair_bridge.build()
            _RECOMPUTE["done"] = time.strftime("%Y-%m-%d %H:%M:%S")
        except Exception as e:                       # 失败不写半截结论；llm_match 保持上次良好状态
            _RECOMPUTE["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
            traceback.print_exc()
        finally:
            _RECOMPUTE["busy"] = False


def _trigger_recompute():
    """已有重算在跑就跳过，避免并发写 llm_match / payload。"""
    with _RECOMPUTE["lock"]:
        if _RECOMPUTE["busy"]:
            return False
        threading.Thread(target=_recompute_worker, daemon=True).start()
        return True


def _recompute_busy():
    return _RECOMPUTE["busy"]


# ---- 名单变更后的轻量重建（2026-11-18）--------------------------------
# 名单只影响「榜单收口」，不影响命中结论，所以不用跑 match_fill（那一步要调模型、
# 几十秒）；build 一遍即可。放后台是因为 145 家装配也要十几秒，接口不能干等。
_ROSTER_REBUILD = {"busy": False, "done": None, "error": None,
                   "notify": None, "notify_error": None, "fair_id": "",
                   "pregen": None, "pregen_error": None,
                   "lock": threading.Lock()}


def _roster_ready_notify(fid):
    """已废弃：名单重建不再自动发「匹配结果已就绪」；发送只走审核后的个人消息。"""
    return None


def _roster_rebuild_worker(fid=""):
    with _ROSTER_REBUILD["lock"]:
        _ROSTER_REBUILD["busy"] = True
        _ROSTER_REBUILD["error"] = None
        _ROSTER_REBUILD["notify"] = None
        _ROSTER_REBUILD["notify_error"] = None
        _ROSTER_REBUILD["pregen"] = None
        _ROSTER_REBUILD["pregen_error"] = None
        try:
            fair_bridge.build()
            _ROSTER_REBUILD["done"] = time.strftime("%Y-%m-%d %H:%M:%S")
            _fid = str(fid or _ROSTER_REBUILD.get("fair_id") or "").strip()
            if _fid:
                # 名单变了只为本场已提交画像的学生预生成结果；通知必须由
                # 维护者在企业端核对最新快照后显式发送，重建/失败都不得代发。
                try:
                    _ROSTER_REBUILD["pregen"] = _pregenerate_event_payloads(_fid)
                except Exception as exc:
                    traceback.print_exc()
                    _ROSTER_REBUILD["pregen_error"] = "%s: %s" % (
                        type(exc).__name__, str(exc)[:200])
        except Exception as e:
            _ROSTER_REBUILD["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
            traceback.print_exc()
        finally:
            _ROSTER_REBUILD["busy"] = False


def _trigger_roster_rebuild():
    with _ROSTER_REBUILD["lock"]:
        if _ROSTER_REBUILD["busy"]:
            return False
        fid = str(_ROSTER_REBUILD.get("fair_id") or _active_fair_id())
        _ROSTER_REBUILD["fair_id"] = fid
        threading.Thread(target=_roster_rebuild_worker, args=(fid,),
                         daemon=True).start()
        return True


def _active_fair_id():
    """当前生效画像的 fair_id；拿不到就空串（名单按空串存，等于不启用）。"""
    try:
        with repository.connect() as con:
            row = con.execute(
                "SELECT fair_id FROM fair_active WHERE id='current'").fetchone()
        return row[0] if row else ""
    except Exception:
        return ""


# ---------------------------------------------------------------- 响应压缩缓存
# payload（696 KB）和页面（1.2 MB）每次请求都重压一遍太浪费：20 并发就是 20 次
# gzip。按「ETag + 类型」缓存压好的字节，文件改了 ETag 就变，缓存自然失效。
_GZ = OrderedDict()
_GZ_LOCK = threading.Lock()
_GZ_MAX = 16


def _gz_cached(key, data):
    with _GZ_LOCK:
        hit = _GZ.get(key)
        if hit is not None:
            _GZ.move_to_end(key)
            return hit
    out = gzip.compress(data, 5)
    with _GZ_LOCK:
        _GZ[key] = out
        while len(_GZ) > _GZ_MAX:
            _GZ.popitem(last=False)
    return out


def _wants_gzip(header_value):
    """只认明确的 gzip；q=0 视为拒绝。"""
    if not header_value:
        return False
    for part in header_value.lower().split(","):
        bits = part.strip().split(";")
        if bits[0].strip() in ("gzip", "*"):
            if len(bits) > 1 and "q=0" in bits[1].replace(" ", ""):
                continue
            return True
    return False


def _events_for_client():
    """给匹配端/门户的场次列表：在基础字段上补名单状态与主按钮动作。"""
    return fair_ops.event_catalog(auth_srv.list_events())


class Handler(BaseHTTPRequestHandler):
    server_version = "FairBridge/7.0"
    # HTTP/1.1：开 keep-alive，浏览器一次连接复用多个请求（首屏 4 个请求只剩 1 次握手）。
    # 前提是每个响应都必须有准确的 Content-Length——本文件所有分支都走 _send()。
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ helpers
    def handle(self):
        # 开了 keep-alive 之后，浏览器/curl 关闭空闲连接时服务器可能正好在
        # readline()，标准库会把 ConnectionResetError 打成整段 traceback。
        # 这不是错误，静默收尾即可，否则日志会被噪声淹没。
        try:
            super().handle()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            self.close_connection = True

    def _send(self, data, ctype, status=200, etag=None, cacheable=None,
              extra_headers=None):
        """统一出口：ETag 校验（304）+ gzip + keep-alive 所需的 Content-Length。"""
        if cacheable is None:
            cacheable = (self.command == "GET" and status == 200)
        if etag is None:
            etag = '"%s"' % hashlib.blake2b(data, digest_size=8).hexdigest()

        if cacheable:
            inm = self.headers.get("If-None-Match") or ""
            if etag in [t.strip() for t in inm.split(",")]:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Vary", "Accept-Encoding")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                return

        body = data
        gz = False
        if len(data) >= 1024 and _wants_gzip(self.headers.get("Accept-Encoding")):
            body = _gz_cached(etag + "|" + ctype, data)
            gz = True

        self.send_response(status)
        self.send_header("Content-Type", ctype)
        # 带 cookie 的跨源请求不允许 ACAO:*（浏览器会直接丢掉响应），
        # 有 Origin 就回显它并放行凭证；同源访问不受影响。
        origin = self.headers.get("Origin")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Vary", "Origin")
        else:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        for _k, _v in (extra_headers or ()):
            self.send_header(_k, _v)
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-cache" if cacheable else "no-store")
        self.send_header("Vary", "Accept-Encoding")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except Exception:
                # 客户端中途断开：别让异常冒到路由里再试一次写响应
                self.close_connection = True

    def _json(self, obj, code=200, headers=None):
        out = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(out, "application/json; charset=utf-8", status=code,
                   extra_headers=headers)

    # ---------------------------------------------------------- 账号会话
    def _is_https(self):
        """请求是否来自 https（线上沙箱是 https 反代到本地 http）。

        2026-12-06：线上多层代理，页面在宿主上下文里，cookie 必须
        SameSite=None; Secure 才发得出去；但本地 http 调试时带 Secure 的
        cookie 会被浏览器直接丢弃。按 X-Forwarded-Proto / 端口 判一下。
        """
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        if proto:
            return proto == "https"
        fwd = (self.headers.get("Forwarded") or "").lower()
        if "proto=https" in fwd:
            return True
        host = (self.headers.get("Host") or "").lower()
        hostname = host.split(":")[0]
        # 本地直连 / 局域网调试：http 下带 Secure 的 cookie 会被浏览器丢弃
        if hostname in ("127.0.0.1", "localhost", "0.0.0.0", "[::1]", "::1"):
            return False
        if hostname.startswith("10.") or hostname.startswith("192.168."):
            return False
        if hostname.startswith("172."):
            try:
                second = int(hostname.split(".")[1])
                if 16 <= second <= 31:
                    return False
            except (ValueError, IndexError):
                pass
        # 其余（线上域名）一律按 https
        return True

    def _auth_user(self):
        """从 cookie 解出当前登录用户；未登录返回 None（匿名流程照旧走）。"""
        raw_cookie = self.headers.get("Cookie")
        cache = getattr(self, "_au_cache", None)
        if cache is not None and cache[0] == raw_cookie:
            return cache[2]
        tok = auth_srv.parse_cookie(raw_cookie)
        user = None
        try:
            user = auth_srv.user_of(tok) if tok else None
        except Exception:
            traceback.print_exc()
        self._au_cache = (raw_cookie, tok, user)
        return user

    def _auth_token(self):
        self._auth_user()
        cache = getattr(self, "_au_cache", None)
        return cache[1] if cache else ""

    def _maint_user(self):
        u = self._auth_user()
        if not u:
            self._json({"ok": False, "error": "请先登录。"}, 401)
            return None
        if not auth_srv.is_maintainer(u):
            self._json({"ok": False, "error": "只有维护者能操作。"}, 403)
            return None
        return u

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def _raw(self):
        n = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(n) if n else b""

    def _json_body(self, raw):
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _bytes(self, data, ctype):
        self._send(data, ctype)

    def _bytes_file(self, path, ctype):
        """按 (mtime, size) 生成 ETag——大文件不用算哈希，改版后自动失效。"""
        st = os.stat(path)
        with open(path, "rb") as f:
            data = f.read()
        if "text/html" in ctype:
            data = _inject_sc_boot(data)
        self._send(data, ctype, etag='"%x-%x"' % (st.st_mtime_ns, st.st_size))

    # ------------------------------------------------------------ routes
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        p = self.path.split("?")[0]
        try:
            # 统一入口：一个网址里用三个标签页串起问卷 / 报告 / 测试记录
            if p in ("/", "/portal.html", "/index.html"):
                self._bytes_file(os.path.join(ROOT, "demo", "portal.html"),
                                 "text/html; charset=utf-8")
                return
            # 企业端只给维护者（含管理员）打开；学生/匿名访问回到工作台。
            if p in ("/enterprises", "/enterprises.html"):
                if not auth_srv.is_maintainer(self._auth_user()):
                    self.send_response(302)
                    self.send_header("Location", "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._bytes_file(os.path.join(ROOT, "demo", "enterprises.html"),
                                 "text/html; charset=utf-8")
                return
            # 独立的测试记录管理页：只给维护者（含管理员），内部实验记录页。
            if p in ("/tests", "/tests.html"):
                if not auth_srv.is_maintainer(self._auth_user()):
                    self.send_response(302)
                    self.send_header("Location", "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._bytes_file(os.path.join(ROOT, "demo", "tests.html"),
                                 "text/html; charset=utf-8")
                return
            # 赛后审核页：现场 raw 记录 -> 字段审核（仅项目组审核员）；
            # 未登录仍给页面（页内提示登录），已登录但无权限回到工作台。
            if p in ("/review", "/review.html"):
                _u = self._auth_user()
                if _u and not auth_srv.is_reviewer(_u):
                    self.send_response(302)
                    self.send_header("Location", "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._bytes_file(os.path.join(ROOT, "demo", "review.html"),
                                 "text/html; charset=utf-8")
                return
            # 测试数据页（3 套随机画像）：工作台测试标签入口。其它 demo/*.html
            # 不再走通用静态兜底；托管为增量上传，旧文件可能仍在远端，路由层必须
            # 只放行明确登记的页面，避免历史样例/榜单/旧门户被重新访问到。
            if p in ("/test_users", "/test_users.html"):
                self._bytes_file(os.path.join(ROOT, "demo", "test_users.html"),
                                 "text/html; charset=utf-8")
                return
            if p == "/js/match.js":
                # 前端 match 模块源码（企业端名单导入块 fetch 注入用）。
                # 占位符在这边替换：COMPANIES 给空池（名单导入不依赖内置档案），
                # BUILTIN_NAMES 用库里 company_jobs 的真实参会名单。
                _msrc = open(os.path.join(ROOT, "ent_tools", "js", "match.js"),
                             encoding="utf-8").read()
                try:
                    _con = fair_ingest.connect()
                    _names = [r[0] for r in _con.execute(
                        "SELECT name FROM company_jobs ORDER BY name")]
                    _con.close()
                except Exception:
                    _names = []
                _msrc = (_msrc.replace("__COMPANIES__", "[]")
                              .replace("__NAMES__", json.dumps(_names, ensure_ascii=False)))
                _raw = _msrc.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(_raw)))
                self.end_headers()
                self.wfile.write(_raw)
                return
            if p == "/match.html":
                self._bytes_file(os.path.join(ROOT, "demo", "match.html"),
                                 "text/html; charset=utf-8")
                return
            if p == "/fair.html":
                self._bytes_file(PAGE, "text/html; charset=utf-8")
                return
            # 账号页：登录 / 注册（画像跟着账号走，换场次不重填）
            if p in ("/login", "/login.html"):
                self._bytes_file(os.path.join(ROOT, "demo", "login.html"),
                                 "text/html; charset=utf-8")
                return
            if p == "/api/auth/me":
                u = self._auth_user()
                if not u:
                    self._json({"ok": False, "login": False}, 401)
                    return
                self._json({"ok": True, "login": True, "user": u,
                            "maintainer": auth_srv.is_maintainer(u),
                            "reviewer": auth_srv.is_reviewer(u),
                            "events": _events_for_client(),
                            "event_id": auth_srv.default_event_id(),
                            "profile": auth_srv.get_profile(u["user_id"]),
                            "profiles": auth_srv.list_profiles(u["user_id"])})
                return
            if p == "/api/fair/events":
                # 登录用户：场次目录（含名单状态与「匹配 / 预约」动作），匹配端起始页用。
                if not self._auth_user():
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                self._json({"ok": True, "events": _events_for_client(),
                            "event_id": auth_srv.default_event_id()})
                return
            if p == "/api/fair/notification-prefs":
                # 登录用户：是否订阅「新增双选会信息通知我」（默认关闭，低频）。
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                try:
                    out = reservation_store.get_new_event_pref(_u["user_id"])
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json(dict({"ok": True}, **out))
                return
            if p == "/api/auth/profiles":
                # 本人全部场次的画像：换场次时拿来预填，不用从头再问一遍
                u = self._auth_user()
                if not u:
                    self._json({"ok": False, "login": False}, 401)
                    return
                self._json({"ok": True, "user_id": u["user_id"],
                            "profiles": auth_srv.list_profiles(u["user_id"])})
                return
            if p == "/api/fair/health":
                # code_fp 让「跑的是哪版代码」可被外部看见；version 保留给旧探测兼容。
                self._json({"ok": True, "service": "fair_server", "version": 7,
                            "code_fp": cache_guard.build_fp(),
                            "db": fair_ingest.DB,
                            "active": fair_ingest.stats().get("active")})
                return
            if p == "/api/fair/roster":
                # 名单状态（企业端运营台用）：按场次读取，未指定时沿用当前生效场次。
                if not self._maint_user():
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                eid = ((q.get("event_id") or q.get("fair_id") or [""])[0] or "").strip()
                fid = eid or _active_fair_id()
                names = roster_store.get_names(fid)
                self._json({"ok": True, "fair_id": fid, "event_id": fid,
                            "count": len(names),
                            "names": names, "rebuilding": _ROSTER_REBUILD["busy"],
                            "done": _ROSTER_REBUILD["done"],
                            "error": _ROSTER_REBUILD["error"],
                            "subscribers": reservation_store.count_for_event(fid),
                            "notify": _ROSTER_REBUILD.get("notify"),
                            "notify_error": _ROSTER_REBUILD.get("notify_error")})
                return
            if p == "/api/fair/notices":
                # 维护者：南京双选会信息/公告检索状态与最近一次结果。
                if not self._maint_user():
                    return
                self._json(dict({"ok": True}, **fair_notices.status()))
                return
            if p == "/api/fair/pipeline":
                # 维护者：名单审批后的后台流水线任务/进度/逐人结果（重新打开页面可看）。
                if not self._maint_user():
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                tid = ((q.get("task_id") or q.get("id") or [""])[0] or "").strip()
                eid = ((q.get("event_id") or q.get("fair_id") or [""])[0] or "").strip()
                try:
                    out = fair_pipeline.pipeline_overview(
                        event_id=eid, task_id=tid,
                        limit=(q.get("limit") or ["20"])[0])
                except LookupError as exc:
                    self._json({"ok": False, "error": str(exc)}, 404)
                    return
                except Exception as exc:               # noqa: BLE001
                    traceback.print_exc()
                    self._json({"ok": False, "error": str(exc)[:200]}, 500)
                    return
                self._json(out)
                return
            if p == "/api/fair/ops":
                # 维护者：运营自动化巡检结果（健康状态 + 开着的待办 + 场次状态快照）。
                if not self._maint_user():
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                ov = fair_ops.get_overview((q.get("limit") or ["50"])[0])
                try:
                    ov["pipelines"] = fair_pipeline.list_tasks(
                        "", limit=30)
                except Exception:                      # noqa: BLE001
                    traceback.print_exc()
                    ov["pipelines"] = []
                self._json(ov)
                return
            if p == "/api/fair/users":
                # 维护者：用户数据库（账号、角色、场次画像概要与会话概况）。
                if not self._maint_user():
                    return
                items = auth_srv.list_users()
                self._json({"ok": True, "count": len(items), "items": items})
                return
            if p == "/api/fair/reservations":
                # 维护者：按有效预约逐人汇总全部场次（结果版本、画像、发送状态）。
                if not self._maint_user():
                    return
                items = reservation_store.overview_for_ops(
                    inspector=_inspect_user_result)
                # 只读核对发现 pending/stale 时，后台自动补算，避免企业端一直“等待结果”。
                try:
                    _auto_regen_collect(items)
                except Exception:                      # noqa: BLE001
                    traceback.print_exc()
                self._json({"ok": True, "items": items,
                            "summary": reservation_store.summary_for_ops(items),
                            "total": sum(int(it["count"] or 0) for it in items)})
                return
            if p == "/api/fair/event-subscriptions":
                # 登录用户真实预约表：列出我的预约；带 event_id 时附该场预约人数与我的状态。
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                eid = ((q.get("event_id") or q.get("fair_id") or [""])[0] or "").strip()
                items = reservation_store.list_for_user(_u["user_id"])
                out = {"ok": True, "login": True, "items": items}
                if eid:
                    if not auth_srv.event_exists(eid):
                        self._json({"ok": False, "error": "场次不存在。"}, 400)
                        return
                    out["event_id"] = eid
                    out["subscribed"] = any(
                        it["event_id"] == eid for it in items)
                    out["count"] = reservation_store.count_for_event(eid)
                self._json(out)
                return
            if p == "/api/fair/messages":
                # 场次提醒：登录用户按场次增量读取；after=0 取最近一批。
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                eid = ((q.get("event_id") or q.get("fair_id") or [""])[0] or "").strip()
                eid = eid or auth_srv.default_event_id()
                if not auth_srv.event_exists(eid):
                    self._json({"ok": False, "error": "场次不存在。"}, 400)
                    return
                try:
                    after = int((q.get("after") or ["0"])[0])
                    limit = int((q.get("limit") or ["50"])[0])
                except (TypeError, ValueError):
                    self._json({"ok": False, "error": "参数有误。"}, 400)
                    return
                scope = str((q.get("scope") or [""])[0] or "").strip().lower()
                merged, last_seq = _collect_user_messages(
                    _u["user_id"], eid, scope=scope, after=after, limit=limit)
                read_keys = message_store.list_read_keys(_u["user_id"])
                ev_cache = {}
                decorated = [_decorate_message(it, read_keys, ev_cache)
                             for it in merged]
                unread = sum(1 for it in decorated if not it.get("read"))
                self._json({"ok": True, "event_id": eid, "items": decorated,
                            "last_seq": last_seq, "has_unread_state": True,
                            "unread_count": unread})
                return
            if p == "/api/fair/match-preview":
                # 匹配结果速览：读该账号该场已有排名原序前五，不重算、不混场。
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                _q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                _eid = ((_q.get("event_id") or _q.get("fair_id") or [""])[0]
                        or "").strip()
                _eid = _eid or auth_srv.default_event_id()
                if not _eid or not auth_srv.event_exists(_eid):
                    self._json({"ok": False, "error": "场次不存在。"}, 400)
                    return
                try:
                    out = _match_preview_for_user(_u, _eid)
                except ValueError as _exc:
                    self._json({"ok": False, "error": str(_exc)[:200]}, 400)
                    return
                except Exception:
                    traceback.print_exc()
                    self._json({"ok": False,
                                "error": "暂时没能加载结果，请重试。"}, 500)
                    return
                self._json(out)
                return
            if p == "/api/fair/event-roster":
                # 本场参会企业名单（学生端只读）：按名单写入顺序返回企业名与展位，缺展位留空。
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                _q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                _eid = ((_q.get("event_id") or _q.get("fair_id") or [""])[0]
                        or "").strip()
                _eid = _eid or auth_srv.default_event_id()
                if not _eid or not auth_srv.event_exists(_eid):
                    self._json({"ok": False, "error": "场次不存在。"}, 400)
                    return
                try:
                    _names = roster_store.get_names(_eid)
                    try:
                        _meta = roster_store.get_meta(_eid)
                    except Exception:
                        _meta = {}
                    _items = []
                    for _nm in _names:
                        _m = _meta.get(_nm) or {}
                        _items.append({"name": str(_nm or ""),
                                       "booth": str(_m.get("booth") or "").strip()})
                    out = {"ok": True, "event_id": _eid,
                           "event": _event_display_info(_eid),
                           "total": len(_items), "items": _items}
                except Exception:
                    traceback.print_exc()
                    self._json({"ok": False,
                                "error": "暂时没能加载企业名单，请重试。"}, 500)
                    return
                self._json(out)
                return
            if p == "/api/fair/active-profile":
                _u = self._auth_user()
                _q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                _eid = ((_q.get("event_id") or _q.get("fair_id") or [""])[0] or "").strip()
                if _u:
                    _p = auth_srv.get_profile(_u["user_id"], _eid or None)
                    if not _p:
                        self._json({"ok": False, "reason": "尚无画像", "owner": "user",
                                    "event_id": _eid})
                        return
                    self._json({"ok": True, "fair_id": _p["event_id"],
                                "event_id": _p["event_id"],
                                "document": _p["document"], "owner": "user",
                                "updated_at": _p["updated_at"]})
                    return
                s = fair_ingest.stats()
                act = s.get("active")
                if not act:
                    self._json({"ok": False, "reason": "尚无画像"})
                    return
                con = fair_ingest.connect()
                try:
                    row = con.execute(
                        "SELECT document_json FROM fair_profiles WHERE fair_id=?",
                        (act["fair_id"],)).fetchone()
                finally:
                    con.close()
                self._json({"ok": True, "fair_id": act["fair_id"],
                            "document": json.loads(row[0]) if row else None})
                return
            if p == "/api/fair/feedback":
                self._json({"ok": True, "items": fair_ingest.read_feedback()})
                return
            if p == "/api/fair/field-feedback":
                # 现场薪酬：只返回审核通过的记录。待审 / 驳回的答复对其他学生不可见，
                # 避免一条没核过的口述被当成结论传开。
                self._json({"ok": True, "items": field_feedback.published()})
                return
            if p == "/api/fair/marks":
                # 用户自己的「已去 / 已投递」标记：跨场全部返回，匿名返回空。
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": True, "login": False, "items": []})
                    return
                self._json({"ok": True, "login": True,
                            "items": user_marks.list_marks(_u["user_id"])})
                return
            if p == "/api/fair/version":
                # 报告页轻量轮询：按当前登录场次返回不透明版本号。
                # 匿名不返回画像分项指纹（profile_fp / profile_doc_fp）。
                gen = ""
                _pl = {}
                if os.path.exists(PAYLOAD):
                    try:
                        with open(PAYLOAD, encoding="utf-8") as f:
                            _pl = json.load(f) or {}
                        gen = _pl.get("generated_at") or ""
                    except Exception:
                        _pl = {}
                        gen = ""
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                _q_eid = ((q.get("event_id") or q.get("fair_id") or [""])[0]
                          or "").strip()
                eid = _q_eid or str(_pl.get("active_fair_id") or "").strip()
                if _q_eid and not roster_store.has_event(_q_eid):
                    self._json({"ok": False, "fair_id": _q_eid,
                                "error": "场次未登记：%s" % _q_eid}, 400)
                    return
                _u = self._auth_user()
                pdoc = {}
                if _u and eid:
                    _p = auth_srv.get_profile(_u["user_id"], eid)
                    if _p:
                        pdoc = _p.get("document") or {}
                elif not _u and isinstance(_pl.get("profile"), dict):
                    pdoc = _pl.get("profile") or {}
                _ctx = (fair_bridge.strict_event_context() if _u and eid
                        else fair_bridge.legacy_event_context())
                with _ctx:
                    fp = fair_bridge.input_fingerprint(eid, pdoc)
                disp = display_version.for_event(eid) if eid else ""
                _base = {
                    "fair_id": eid, "input_fp": fp.get("input_fp", ""),
                    "roster_fp": fp.get("roster_fp", ""),
                    "meta_fp": fp.get("meta_fp", ""),
                    "archive_fp": fp.get("archive_fp", ""),
                    "code_fp": fp.get("code_fp", ""),
                    "display_fp": disp, "generated_at": gen,
                    "match_ctx": fp.get("match_ctx", ""),
                }
                if _u:
                    _base["profile_fp"] = fp.get("profile_fp", "")
                    _base["profile_doc_fp"] = fp.get("profile_doc_fp", "")
                version = hashlib.sha256(json.dumps(
                    _base, ensure_ascii=False, sort_keys=True).encode("utf-8")
                ).hexdigest()[:24]
                fp_out = dict(fp)
                if not _u:
                    fp_out.pop("profile_fp", None)
                    fp_out.pop("profile_doc_fp", None)
                self._json({"ok": True, "generated_at": gen,
                            "fair_id": eid, "version": version,
                            "code_fp": cache_guard.build_fp(),
                            "display_fp": disp,
                            "input_fingerprint": fp_out})
                return
            if p == "/api/fair/site-records":
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                if not auth_srv.is_reviewer(_u):
                    self._json({"ok": False, "error": "只有项目组审核员能看审核队列。"}, 403)
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                status = (q.get("status") or [""])[0].strip()
                eid = (q.get("event_id") or [""])[0].strip()
                items = [_site_item(r) for r in
                         site_records.list_records(status=status or None,
                                                   fair_id=eid or None)]
                self._json({"ok": True, "items": items})
                return
            if p == "/api/fair/site-photo":
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                if not auth_srv.is_reviewer(_u):
                    self._json({"ok": False, "error": "只有项目组审核员能看现场照片。"}, 403)
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                rid = (q.get("record_id") or [""])[0].strip()
                rec = site_records.get(rid) if rid else None
                rel = (rec or {}).get("photo_path") or ""
                if not rel:
                    self.send_error(404, "Not Found")
                    return
                full = os.path.realpath(os.path.join(HERE, rel))
                roots = [os.path.realpath(SITE_PHOTOS),
                         os.path.realpath(os.path.join(ROOT, "demo"))]
                if not any(full == r or full.startswith(r + os.sep) for r in roots):
                    self.send_error(403, "Forbidden")
                    return
                if not os.path.isfile(full):
                    self.send_error(404, "Not Found")
                    return
                ctype = {".png": "image/png", ".jpg": "image/jpeg",
                         ".jpeg": "image/jpeg", ".webp": "image/webp",
                         ".bmp": "image/bmp", ".gif": "image/gif"}.get(
                             os.path.splitext(full)[1].lower(),
                             "application/octet-stream")
                self._bytes_file(full, ctype)
                return
            if p == "/api/fair/similar-events":
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                if not auth_srv.is_reviewer(_u):
                    self._json({"ok": False, "error": "只有项目组能查看场次检索。"}, 403)
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                eid = (q.get("event_id") or [""])[0].strip()
                self._json(fair_search.similar_events(eid))
                return
            if p == "/api/fair/coverage":
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                if not auth_srv.is_reviewer(_u):
                    self._json({"ok": False, "error": "只有项目组能查看覆盖度。"}, 403)
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                eid = (q.get("event_id") or [""])[0].strip()
                got = site_records.coverage(eid)
                self._json({"ok": True, **got})
                return
            if p == "/api/fair/payload":
                # 登录用户读自己的那份（各算各的，互不覆盖）；匿名仍读全局生效画像。
                _u = self._auth_user()
                if _u:
                    # 场次由前端显式带上（?event_id=）；不带则沿用最近一份。
                    _q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    _eid = ((_q.get("event_id") or [_q.get("fair_id") or [""]])[0]
                            or "").strip()
                    _retry = str((_q.get("retry") or [""])[0]).strip().lower() in (
                        "1", "true", "yes")
                    if _eid and not roster_store.has_event(_eid):
                        self._json({"ok": False, "fair_id": _eid,
                                    "error": "场次未登记：%s" % _eid}, 400)
                        return
                    try:
                        # 线上预生成：请求线程只读盘上已生成结果，缺结果转后台生成并让前端轮询。
                        _up = _user_payload(_u, _eid or None, build=False)
                        _eff = str(_up.get("event_id") or _eid or "")
                        _uid = _u["user_id"]
                        if _up.get("profile_missing"):
                            self._send(json.dumps(_up, ensure_ascii=False).encode("utf-8"),
                                       "application/json; charset=utf-8")
                            return
                        _busy = _user_gen_busy(_uid, _eff)
                        _gi = _user_gen_info(_uid, _eff)
                        if _busy or _up.get("_cache_missing"):
                            # 已在生成时不重复排队；仅在缺缓存且无人生成时补一次后台预生成。
                            if not _busy and _up.get("_cache_missing"):
                                if _gi.get("error") and not _retry:
                                    # 上次后台生成已失败：直接把失败告诉前端，不再每次轮询
                                    # 都重开一个线程让页面无限转圈。用户点重试带 retry=1。
                                    self._json({"ok": False, "computing": False,
                                                "failed": True, "event_id": _eff,
                                                "error": str(_gi.get("error") or "")[:300],
                                                "started": _gi.get("started"),
                                                "done": _gi.get("done"),
                                                "note": "生成匹配结果失败，请稍后重试。"})
                                    return
                                _precompute_user_async(_u, _eff, rejudge=False)
                                _gi = _user_gen_info(_uid, _eff)
                            self._json({"ok": False, "computing": True,
                                        "event_id": _eff,
                                        "started": _gi.get("started"),
                                        "note": "正在生成你的匹配结果，生成完成后会自动显示。"})
                            return
                    except ValueError as _exc:
                        self._json({"ok": False, "event_id": _eid,
                                    "error": str(_exc)[:200]}, 400)
                        return
                    except Exception as _exc:
                        traceback.print_exc()
                        self._json({"ok": False, "error": "%s: %s"
                                    % (type(_exc).__name__, str(_exc)[:200])}, 500)
                        return
                    self._send(json.dumps(_up, ensure_ascii=False).encode("utf-8"),
                               "application/json; charset=utf-8")
                    return
                if _recompute_busy():
                    self._json({"ok": False, "computing": True,
                                "started": _RECOMPUTE.get("started"),
                                "profile": _RECOMPUTE.get("profile"),
                                "note": "正在按你的画像重算全部企业的岗位匹配（约 1–3 分钟），请稍候……"})
                    return
                if not os.path.exists(PAYLOAD):
                    fair_bridge.build()
                else:
                    # 安全网：生效画像变了（现场重新采集 / 切画像）就重建，
                    # 避免报告停留在上一个画像（缓存不重建老坑）。
                    try:
                        _active = fair_ingest.stats().get("active") or {}
                        with open(PAYLOAD, encoding="utf-8") as _f:
                            _cached = json.load(_f)
                        # 两道闸：画像换了，或生成 payload 的代码不是当前代码。
                        # 只比 fair_id 会漏掉「代码改了但画像没变」这种最难察觉的陈旧
                        # （历史事故：改了推荐/复检逻辑，页面还是旧结论）。
                        if (_cached.get("active_fair_id") != _active.get("fair_id")
                                or _cached.get("code_fp") != cache_guard.build_fp()):
                            fair_bridge.build()
                    except Exception:
                        fair_bridge.build()
                # payload 是首屏最大的一块：走文件 ETag，配合 gzip 后只传 77 KB
                # 出门前过一遍契约（评审 Step 1）：盘上文件被手改/旧版本残留
                # 时在这里拦下，不给前端一份违约 JSON。
                try:
                    with open(PAYLOAD, encoding="utf-8") as _f:
                        payload_contract.ensure_valid(json.load(_f))
                except payload_contract.PayloadContractError as _pce:
                    fair_bridge.build()   # 违约 → 按当前画像重建一份合法的
                # 2026-11-29：在线 API 也要注入 clues。此前只有构建时注入到页面
                # 内嵌 payload，API 读磁盘那份不带 clues；报告页版本轮询发现版本
                # 变了就用 API 覆盖页面 → 在线访问时线索块消失（file:// 看不到）。
                # 契约校验刚已对磁盘原始 payload 通过，注入的 clues 属「加字段不违约」。
                try:
                    st = os.stat(PAYLOAD)
                    etag = '"%x-%x-clues"' % (st.st_mtime_ns, st.st_size)
                    with open(PAYLOAD, encoding="utf-8") as _f:
                        _payload = json.load(_f)
                    # 审核/目录只改展示：在盘上基础报告上重挂 history，不重跑匹配。
                    _eid = str(_payload.get("active_fair_id") or "")
                    _disp = display_version.for_event(_eid)
                    if _payload.get("display_fp") != _disp:
                        site_records.attach_history(_payload.get("rows") or [], _eid)
                        _payload["display_fp"] = _disp
                    clue_inject.inject(_payload)
                    self._send(json.dumps(_payload, ensure_ascii=False).encode("utf-8"),
                               "application/json; charset=utf-8", etag=etag)
                except Exception:
                    # 注入失败（线索库锁住 / payload 损坏）时退回原始文件，不让接口挂掉
                    self._bytes_file(PAYLOAD, "application/json; charset=utf-8")
                return
            # v12 测试记录：列表 / 单条详情（维护者内部实验记录；含学生画像快照）
            if p == "/api/fair/test-list":
                if not self._maint_user():
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                limit = int((q.get("limit") or ["50"])[0])
                self._json({"ok": True, "items": test_sessions.listing(limit=limit)})
                return
            if p == "/api/fair/test-detail":
                if not self._maint_user():
                    return
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                rid = int((q.get("id") or ["0"])[0])
                self._json({"ok": True, "item": test_sessions.detail(rid)})
                return
            self.send_error(404)
        except Exception as exc:
            self._json({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}, 500)

    def do_POST(self):
        p = self.path.split("?")[0]
        # 账号：注册 / 登录 / 登出。未登录时所有原有接口行为不变（现场演示照旧）。
        if p.startswith("/api/auth/"):
            body = self._body()
            ip = (self.client_address[0] if self.client_address else "")
            ua = self.headers.get("User-Agent", "")
            if p == "/api/auth/register":
                ok, err, _u = auth_srv.register(
                    body.get("account", ""), body.get("password", ""),
                    body.get("nickname", ""), body.get("school", ""),
                    body.get("major", ""))
                if not ok:
                    self._json({"ok": False, "error": err}, 400)
                    return
                ok, err, u, tok = auth_srv.login(
                    body.get("account", ""), body.get("password", ""), ip, ua)
                self._json({"ok": True, "user": u,
                            "events": _events_for_client(),
                            "event_id": auth_srv.default_event_id(),
                            "profile": None},
                           headers=[("Set-Cookie", auth_srv.cookie_header(tok, secure=self._is_https()))])
                return
            if p == "/api/auth/login":
                ok, err, u, tok = auth_srv.login(
                    body.get("account", ""), body.get("password", ""), ip, ua)
                if not ok:
                    self._json({"ok": False, "error": err}, 401)
                    return
                self._json({"ok": True, "user": u,
                            "events": _events_for_client(),
                            "event_id": auth_srv.default_event_id(),
                            "profile": auth_srv.get_profile(u["user_id"])},
                           headers=[("Set-Cookie", auth_srv.cookie_header(tok, secure=self._is_https()))])
                return
            if p == "/api/auth/logout":
                auth_srv.logout(self._auth_token())
                self._json({"ok": True},
                           headers=[("Set-Cookie", auth_srv.clear_cookie_header(secure=self._is_https()))])
                return
            self._json({"ok": False, "error": "未知的账号接口"}, 404)
            return
        # 简历上传是 multipart，必须在按 JSON 解析之前单独处理。
        if p == "/api/fair/resume":
            raw = self._raw()
            try:
                out = resume_parse.handle_multipart(
                    self.headers.get("Content-Type", ""), raw,
                    use_llm=("use_llm=true" in (self.path or "")))
                self._json(out)
            except Exception as exc:
                traceback.print_exc()
                self._json({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}, 500)
            return
        # 企业端岗位上传：multipart，进隐藏台账（页面不回显库内清单）。
        if p == "/api/jobs-upload":
            if not self._maint_user():
                self.close_connection = True
                return
            raw = self._raw()
            try:
                fields, files = _parse_multipart(
                    self.headers.get("Content-Type", ""), raw)
                text = (fields.get("text", "") or "").strip()
                url = (fields.get("url", "") or "").strip()
                if not text and not url and not files:
                    # 空提交不进台账：前端本有拦截，这里是防垃圾记录的最后闸
                    self._json({"ok": False,
                                "detail": "空提交：请粘贴岗位信息、招聘页链接或添加附件"}, 400)
                    return
                count = _save_job_upload(text, url, files)
                self._json({"ok": True, "count": count})
            except Exception as exc:
                traceback.print_exc()
                self._json({"ok": False, "detail": "%s: %s" % (type(exc).__name__, exc)}, 500)
            return
        # 现场记录：拍照 / 原文先写 raw，当场不审核、不改排名。
        if p == "/api/fair/marks":
            _u = self._auth_user()
            if not _u:
                self._json({"ok": False, "error": "请先登录后再保存已去/已投递标记。"}, 401)
                return
            body = self._json_body(self._raw())
            company = str(body.get("company") or "").strip()
            mark = str(body.get("mark") or "").strip()
            if not company:
                self._json({"ok": False, "error": "缺少企业名。"}, 400)
                return
            if mark not in user_marks.MARK_TYPES:
                self._json({"ok": False, "error": "标记类型只能是 visited 或 applied。"}, 400)
                return
            on = body.get("on", True)
            if isinstance(on, str):
                on = on.strip().lower() not in ("0", "false", "no", "")
            try:
                item = user_marks.set_mark(
                    _u["user_id"], company, mark,
                    event_id=str(body.get("event_id") or "").strip(),
                    on=bool(on))
            except ValueError as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
                return
            self._json({"ok": True, "company": company, "mark": mark,
                        "on": bool(on), "item": item})
            return
        if p == "/api/fair/site-record":
            _u = self._auth_user()
            if not _u:
                self._json({"ok": False, "error": "请先登录后再提交现场记录。"}, 401)
                return
            raw = self._raw()
            ctype = self.headers.get("Content-Type", "") or ""
            photo_path, raw_text, photo_data, photo_filename = "", "", b"", ""
            if ctype.startswith("multipart/"):
                fields, files = _parse_multipart(ctype, raw)
                fair_id = (fields.get("event_id") or fields.get("fair_id") or "").strip()
                company = (fields.get("company") or "").strip()
                raw_text = (fields.get("raw_text") or "").strip()
                if files:
                    fname, data = files[0]
                    if len(data) > 8 * 1024 * 1024:
                        self._json({"ok": False, "error": "照片超过 8 MB，请压缩后再传。"}, 400)
                        return
                    if data:
                        if not _sniff_image_ext(data):
                            self._json({"ok": False,
                                        "error": "只支持 JPG / PNG / WebP / GIF / BMP 照片。"}, 400)
                            return
                        photo_filename, photo_data = fname, data
                kind = "photo" if photo_data else "note"
            else:
                body = self._json_body(raw)
                fair_id = str(body.get("event_id") or body.get("fair_id") or "").strip()
                company = str(body.get("company") or "").strip()
                raw_text = str(body.get("raw_text") or "").strip()
                kind = "note"
            if not fair_id:
                self._json({"ok": False,
                            "error": "缺少场次：现场记录必须明确写进哪一场。"}, 400)
                return
            if not company:
                self._json({"ok": False, "error": "缺少企业名。"}, 400)
                return
            if len(company) > 120:
                self._json({"ok": False, "error": "企业名太长。"}, 400)
                return
            if len(raw_text) > 4000:
                self._json({"ok": False, "error": "现场原文太长，请控制在 4000 字以内。"}, 400)
                return
            if company not in roster_store.get_names(fair_id):
                self._json({"ok": False, "error": "这家企业不在本场名单里。"}, 403)
                return
            if not auth_srv.effective_profile(_u["user_id"], fair_id):
                self._json({"ok": False,
                            "error": "请先在本场生成画像，再提交现场记录。"}, 403)
                return
            if not photo_data and not raw_text:
                self._json({"ok": False, "error": "至少上传一张照片或写一句现场原文。"}, 400)
                return
            if photo_data:
                try:
                    photo_path = _save_site_photo(photo_filename, photo_data)
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
            try:
                rid = site_records.save_record(
                    fair_id, company, kind=kind, photo_path=photo_path, raw_text=raw_text)
            except ValueError as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
                return
            ocr_status = "none"
            if photo_path and photo_data:
                site_records.set_ocr(rid, "pending")
                threading.Thread(target=_site_ocr_worker, args=(rid, photo_data),
                                 daemon=True).start()
                ocr_status = "pending"
            self._json({"ok": True, "record_id": rid, "kind": kind,
                        "review_status": "raw", "ocr_status": ocr_status}, 201)
            return
        if p == "/api/fair/site-review":
            _u = self._auth_user()
            if not _u:
                self._json({"ok": False, "error": "请先登录。"}, 401)
                return
            if not auth_srv.is_reviewer(_u):
                self._json({"ok": False, "error": "只有项目组审核员能审核。"}, 403)
                return
            body = self._json_body(self._raw())
            rid = str(body.get("record_id") or "").strip()
            action = str(body.get("action") or "").strip()
            if not rid or action not in ("approve", "reject"):
                self._json({"ok": False, "error": "缺少 record_id 或 action。"}, 400)
                return
            ok, why = site_review.review_guard(site_records.get(rid))
            if not ok:
                self._json({"ok": False, "error": why}, 403)
                return
            if action == "reject":
                n = site_records.reject(rid, reviewer=_u["user_id"])
            else:
                facts = body.get("facts")
                if isinstance(facts, str):
                    try:
                        facts = site_review.parse_facts(facts)
                    except ValueError as exc:
                        self._json({"ok": False, "error": str(exc)}, 400)
                        return
                try:
                    n = site_records.approve(rid, facts or [], reviewer=_u["user_id"])
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
            if not n:
                self._json({"ok": False, "error": "记录不存在或状态未变。"}, 404)
                return
            rec = site_records.get(rid)
            self._json({"ok": True, "action": action, "record": _site_item(rec or {})})
            return
        raw = self._raw()
        body = self._json_body(raw)
        try:
            if p == "/api/fair/notices/search":
                # 维护者手动触发南京高校双选会信息/公告检索（后台跑，轮询 GET）。
                if not self._maint_user():
                    return
                started = fair_notices.trigger(body.get("query") or body.get("keyword") or "")
                self._json(dict({"ok": True, "started": started}, **fair_notices.status()))
                return
            if p == "/api/fair/ops/patrol":
                # 维护者：立即跑一轮运营巡检（后台线程，结果看 GET /api/fair/ops）。
                if not self._maint_user():
                    return
                started = fair_ops.trigger_patrol(
                    body.get("query") or body.get("keyword") or "")
                self._json(dict({"ok": True, "started": started},
                                **fair_ops.patrol_status()))
                return
            if p == "/api/fair/ops/tasks/close":
                # 维护者：处理/忽略一条待办（幂等；已处理过返回 changed=False）。
                if not self._maint_user():
                    return
                try:
                    out = fair_ops.close_task(
                        body.get("id"), str(body.get("status") or "done").strip())
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                if out is None:
                    self._json({"ok": False, "error": "待办不存在。"}, 404)
                    return
                self._json({"ok": True, "changed": out["changed"],
                            "task": out["task"]})
                return
            if p == "/api/fair/ops/tasks/remind":
                # 维护者：把待办里预生成的提醒草稿发到指定场次，并完成该待办。
                _u = self._maint_user()
                if not _u:
                    return
                try:
                    item = fair_ops.send_task_reminder(
                        body.get("id"), body.get("event_id") or body.get("fair_id"),
                        created_by=_u.get("user_id", ""),
                        created_by_name=_u.get("nickname") or _u.get("account") or "")
                except LookupError:
                    self._json({"ok": False, "error": "待办不存在。"}, 404)
                    return
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json({"ok": True, "item": item}, 201)
                return
            if p == "/api/fair/ops/tasks/reserve-remind":
                # 维护者：新场次/无名单场次自动登记并发送预约提醒给订阅学生。
                _u = self._maint_user()
                if not _u:
                    return
                try:
                    out = fair_ops.send_reservation_reminder(
                        body.get("id"),
                        created_by=_u.get("user_id", ""),
                        created_by_name=_u.get("nickname") or _u.get("account") or "")
                except LookupError:
                    self._json({"ok": False, "error": "待办不存在。"}, 404)
                    return
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json(dict({"ok": True}, **out), 201)
                return
            if p == "/api/fair/ops/test-events/reserve-remind":
                # 维护者：固定测试场次可重复发送预约提醒（不关联待办、不限次数）。
                _u = self._maint_user()
                if not _u:
                    return
                try:
                    out = fair_ops.send_test_reservation_reminder(
                        body.get("event_id") or body.get("fair_id"),
                        created_by=_u.get("user_id", ""),
                        created_by_name=_u.get("nickname") or _u.get("account") or "")
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json(dict({"ok": True}, **out), 201)
                return
            if p == "/api/fair/ops/test-events/match-results":
                # 维护者：固定测试场次可重复发送匹配结果（仅已预约且结果就绪的学生，不限次数）。
                _u = self._maint_user()
                if not _u:
                    return
                try:
                    out = reservation_store.notify_test_reservers(
                        body.get("event_id") or body.get("fair_id"),
                        inspector=_inspect_user_result)
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json(dict({"ok": True}, **out), 201)
                return
            if p == "/api/fair/ops/tasks/register":
                # 维护者：把场次类待办一键登记为正式场次（按来源幂等）。
                if not self._maint_user():
                    return
                try:
                    out = fair_ops.register_event(body.get("id"))
                except LookupError:
                    self._json({"ok": False, "error": "待办不存在。"}, 404)
                    return
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json(dict({"ok": True}, **out))
                return
            if p == "/api/fair/ops/tasks/prefill":
                # 维护者：拉取来源名单并与本场现有名单对比（只读，不落库）。
                # 既可传待办 id，也可只传 event_id（按场次来源关联取 zphid）。
                if not self._maint_user():
                    return
                try:
                    out = fair_ops.prefill_roster(
                        body.get("id") or body.get("task_id") or "",
                        body.get("event_id") or body.get("fair_id") or "")
                except LookupError:
                    self._json({"ok": False, "error": "待办不存在。"}, 404)
                    return
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json(out)
                return
            if p == "/api/fair/reservations/regenerate":
                # 维护者：手动触发本场（或全部）pending/stale 预约学生的后台补算。
                if not self._maint_user():
                    return
                eid = str(body.get("event_id") or body.get("fair_id") or "").strip()
                items = reservation_store.overview_for_ops(
                    inspector=_inspect_user_result)
                if eid:
                    items = [it for it in items
                             if str(it.get("event_id") or "") == eid]
                queued = _auto_regen_collect(items, event_id=eid, force=True)
                self._json({"ok": True, "event_id": eid, "queued": queued,
                            "pending": len(_AUTO_GEN_QUEUE)})
                return
            if p == "/api/fair/reservations/notify":
                # 维护者：核对审核快照后，只向当前可发的有效预约者写个人消息。
                if not self._maint_user():
                    return
                eid = str(body.get("event_id") or body.get("fair_id") or "").strip()
                snapshot = str(body.get("snapshot") or body.get("snapshot_token")
                               or "").strip()
                try:
                    if reservation_store.is_reserve_test_event(eid):
                        # 固定测试场次：可重复发送匹配结果，状态始终保留“未发/可发送”。
                        out = reservation_store.notify_test_reservers(
                            eid, inspector=_inspect_user_result)
                        latest = reservation_store.overview_for_event(
                            eid, inspector=_inspect_user_result, include_empty=True)
                        out.update({"already": 0, "snapshot": latest})
                        self._json(dict({"ok": True, "event_id": eid}, **out))
                        return
                    out = reservation_store.notify_reservers(
                        eid, snapshot=snapshot, inspector=_inspect_user_result)
                except reservation_store.SnapshotConflict as exc:
                    self._json({
                        "ok": False, "code": "snapshot_changed",
                        "error": str(exc),
                        "event_id": eid, "snapshot": exc.snapshot,
                    }, 409)
                    return
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json(dict({"ok": True, "event_id": eid}, **out))
                return
            if p == "/api/fair/notification-prefs":
                # 登录用户：开关「新增双选会信息通知我」；只写本人偏好。
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                raw = body.get("new_event")
                if isinstance(raw, bool):
                    enabled = raw
                elif raw in (0, 1):
                    enabled = bool(raw)
                else:
                    self._json({"ok": False, "error": "参数有误。"}, 400)
                    return
                try:
                    out = reservation_store.set_new_event_pref(
                        _u["user_id"], enabled)
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json(dict({"ok": True}, **out))
                return
            if p == "/api/fair/event-subscriptions":
                # 登录用户：预约/取消预约场次（真实预约表，幂等）。
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                eid = str(body.get("event_id") or body.get("fair_id") or "").strip()
                if not eid:
                    self._json({"ok": False, "error": "请选择场次。"}, 400)
                    return
                if not auth_srv.event_exists(eid):
                    self._json({"ok": False, "error": "场次不存在。"}, 400)
                    return
                action = str(body.get("action") or "subscribe").strip().lower()
                try:
                    if action == "unsubscribe":
                        out = reservation_store.unsubscribe(
                            _u["user_id"], eid)
                    elif action == "subscribe":
                        out = reservation_store.subscribe(_u["user_id"], eid)
                    else:
                        raise ValueError("操作只能是 subscribe 或 unsubscribe。")
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                if action == "subscribe" and out.get("subscribed"):
                    # 预约先于填画像：预约成功时若本场画像已存在，补一次线上预生成。
                    try:
                        if auth_srv.effective_profile(_u["user_id"], eid):
                            _precompute_user_async(_u, eid, rejudge=False)
                    except Exception:                  # noqa: BLE001
                        traceback.print_exc()
                    try:
                        fair_pipeline.on_reservation(_u["user_id"], eid)
                    except Exception:                  # noqa: BLE001
                        traceback.print_exc()
                    try:
                        # 预约回执保留；匹配结果必须等维护者审核发送，不再提前通知。
                        reservation_store.notify_reserved(
                            eid, _u["user_id"])
                    except Exception:              # noqa: BLE001
                        traceback.print_exc()
                self._json({"ok": True, "event_id": eid,
                            "subscribed": out["subscribed"],
                            "changed": out.get("created", out.get("removed")),
                            "count": reservation_store.count_for_event(eid)})
                return
            if p == "/api/fair/messages/read":
                # 学生端消息已读：只允许标记自己可见的消息；all=true 标记当前可见全部。
                _u = self._auth_user()
                if not _u:
                    self._json({"ok": False, "error": "请先登录。"}, 401)
                    return
                eid = str(body.get("event_id") or body.get("fair_id") or "").strip()
                eid = eid or auth_srv.default_event_id()
                if not auth_srv.event_exists(eid):
                    self._json({"ok": False, "error": "场次不存在。"}, 400)
                    return
                scope = str(body.get("scope") or "").strip().lower()
                merged, _ls = _collect_user_messages(
                    _u["user_id"], eid, scope=scope, after=0, limit=100)
                allow = {int(it["id"]) for it in merged}
                keys = []
                if body.get("all"):
                    keys = [_message_key(it["id"]) for it in merged]
                else:
                    raw_ids = body.get("ids")
                    if raw_ids is None and body.get("id") is not None:
                        raw_ids = [body.get("id")]
                    if not isinstance(raw_ids, list):
                        self._json({"ok": False, "error": "参数有误。"}, 400)
                        return
                    for x in raw_ids:
                        try:
                            nid = int(x)
                        except (TypeError, ValueError):
                            continue
                        if nid in allow:
                            keys.append(_message_key(nid))
                marked = message_store.mark_read(_u["user_id"], keys)
                self._json({"ok": True, "marked": marked, "keys": keys})
                return
            if p == "/api/fair/messages":
                # 维护者按场次发提醒；学生端通过 GET 增量拉取。
                _u = self._maint_user()
                if not _u:
                    return
                eid = str(body.get("event_id") or body.get("fair_id") or "").strip()
                eid = eid or auth_srv.default_event_id()
                if not auth_srv.event_exists(eid):
                    self._json({"ok": False, "error": "场次不存在。"}, 400)
                    return
                try:
                    item = message_store.create_message(
                        eid, body.get("title", ""), body.get("body", ""),
                        created_by=_u.get("user_id", ""),
                        created_by_name=_u.get("nickname") or _u.get("account") or "")
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                notified = reservation_store.notify_reminder(
                    eid, item["title"], item["body"], message_id=item["id"],
                    audience="reserved")
                self._json(dict({"ok": True, "item": item}, **notified), 201)
                return
            if p == "/api/fair/users/role":
                # 维护者：给用户数据库里的账号赋予/回收角色。
                # 边界：仅维护者/管理员可调用；只有管理员能授予或回收管理员；
                # 不能修改自己的角色，避免误降级把自己锁在门外。
                _u = self._maint_user()
                if not _u:
                    return
                role = str(body.get("role") or "").strip()
                if role not in auth_srv.ROLES:
                    self._json({"ok": False, "error": "角色不合法。"}, 400)
                    return
                target = None
                uid = str(body.get("user_id") or "").strip()
                account = str(body.get("account") or "").strip()
                if uid:
                    target = auth_srv.user_by_id(uid)
                elif account:
                    target = auth_srv.user_by_account(account)
                else:
                    self._json({"ok": False, "error": "缺少账号。"}, 400)
                    return
                if not target:
                    self._json({"ok": False, "error": "账号不存在。"}, 404)
                    return
                actor_role = _u.get("role") or ""
                if actor_role != "admin" and (
                        target.get("role") == "admin" or role == "admin"):
                    self._json({"ok": False,
                                "error": "只有管理员可以调整管理员角色。"}, 403)
                    return
                if target.get("user_id") == _u.get("user_id"):
                    self._json({"ok": False, "error": "不能修改自己的角色。"}, 400)
                    return
                if target.get("role") == role:
                    self._json({"ok": True, "changed": False,
                                "user": auth_srv.user_by_id(target["user_id"])})
                    return
                if not auth_srv.set_role(target["account"], role):
                    self._json({"ok": False, "error": "角色未更新。"}, 500)
                    return
                self._json({"ok": True, "changed": True,
                            "user": auth_srv.user_by_id(target["user_id"])})
                return
            if p == "/api/fair/field-feedback":
                # 现场薪酬答复：先落库待审，审核通过后才对外发布。
                # 字段校验在 field_feedback 里，这里只挡空体和超大请求。
                if not 0 < len(raw) <= 8192:
                    self._json({"ok": False, "error": "反馈内容为空或过长。"}, 400)
                    return
                try:
                    result = field_feedback.submit(body)
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json({"ok": True, **result}, 201)
                return
            # ---- 企业搜索/补全（来自 portal.py，单一来源；仅维护者运营台可用）----
            if p in ("/api/names", "/api/roster-url", "/api/filter", "/api/lookup"):
                if not self._maint_user():
                    return
            if p == "/api/names":
                # 文件名走查询串：HTTP 头只能是 ISO-8859-1，中文文件名塞进
                # X-Filename 会让浏览器直接抛 TypeError（页面显示「本地服务没起来」，
                # 服务端连请求都收不到）。头里的旧写法保留做兼容。
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                fname = (q.get("f") or [""])[0] or self.headers.get("X-Filename") or ""
                out = portal.api_names(raw, urllib.parse.unquote(fname))
                self._json(out, 200)
                return
            # 企业端：从公开名单网页提取「公司名称」列（只读一次 GET，落不了库）
            if p == "/api/roster-url":
                self._json(roster_url.api_roster_url(body), 200)
                return
            if p == "/api/filter":
                out = portal.api_filter(body)
                self._json(out, 200)
                return
            if p == "/api/lookup":
                out = portal.api_lookup(body)
                self._json(out, 200)
                return
            # ---- 按需补判意向岗位语义 ----
            # payload 里的 intent_semantics 只覆盖构建时那份生效画像。学生换画像、
            # 现场新勾一个岗位后，前端拿不到映射就只能退回本地字面规则、报告里写
            # 「本地规则判定」。这里按意向补一次大模型判定，判完写独立缓存。
            if p == "/api/fair/semantics":
                intents = body.get("intents")
                if not intents and body.get("intent"):
                    intents = [body.get("intent")]
                with _SEM_LOCK:
                    out = intent_semantics.live_map(
                        intents or [], body.get("titles") or _payload_titles())
                out["ok"] = True
                self._json(out, 200)
                return
            # ---- 按需批量复核命中 ----
            # payload 的 hit_verdicts 只覆盖构建时那份画像 + 内置测试画像的意向。
            # 学生现场新填一个意向时，本地规则仍可能被共享字骗过（食品研发 × 药品
            # 研发 只共享「研发」）。这里把页面判成规则命中的对子成批送判一次，
            # 结果进同一个 pair 缓存；判不动的对子不返回，前端继续标「未复核」。
            if p == "/api/fair/verify":
                pairs = []
                for x in (body.get("pairs") or []):
                    if isinstance(x, (list, tuple)) and len(x) >= 2:
                        it, t = str(x[0]).strip(), str(x[1]).strip()
                        if it and t:
                            pairs.append((t, it))
                with _SEM_LOCK:
                    verdicts, meta = hit_verify.verify_pairs(pairs)
                self._json({"ok": True, "verdicts": verdicts, "meta": meta}, 200)
                return
            # ---- 原有 fair 接口 ----
            if p == "/api/fair/profile":
                doc = body.get("document") or body
                doc = cache_guard.normalize_profile_doc(doc)
                user = self._auth_user()
                if user:
                    # 登录用户：只写自己那份 (user_id, event_id)，不动全局生效画像，
                    # 也不触发全局重建——否则会把演示态的榜单换成这个学生的结论。
                    eid = body.get("event_id") or auth_srv.default_event_id()
                    # 画像与场次同名：名单、缓存、证据都按 event_id 归档，
                    # 否则客户端每次随机 fair_id 会让「这场名单」落不到这场。
                    doc["fair_id"] = eid
                    persona = ((doc.get("identity") or {}).get("major") or "")
                    score = int((doc.get("quality") or {}).get("score") or 0)
                    auth_srv.save_profile(user["user_id"], eid, doc,
                                          persona=persona, completeness=score)
                    _invalidate_user_payload(user["user_id"], eid)
                    # 线上预生成只服务已预约本场的学生：后台按新画像重判并生成
                    # 结果落盘，手机端只取生成好的那份，不在设备上现场重算。
                    _reserved = False
                    try:
                        _reserved = reservation_store.is_subscribed(
                            user["user_id"], eid)
                    except Exception:                  # noqa: BLE001
                        traceback.print_exc()
                    if _reserved:
                        _precompute_user_async(user, eid, rejudge=True)
                        try:
                            fair_pipeline.on_profile_saved(user["user_id"], eid)
                        except Exception:              # noqa: BLE001
                            traceback.print_exc()
                    self._json({"ok": True, "saved": True, "owner": "user",
                                "user_id": user["user_id"], "event_id": eid,
                                "fair_id": eid, "major": persona,
                                "completeness": score, "storage": "sqlite:user_profiles",
                                "active": True, "recomputing": bool(_reserved),
                                "computing": bool(_reserved)})
                    return
                # 匿名只读：不再写全局生效画像，避免两个学生互相覆盖。
                self._json({"ok": False, "saved": False, "need_login": True,
                            "error": "匿名只读：请登录后再保存画像。"}, 403)
                return
            if p == "/api/fair/feedback":
                out = fair_ingest.save_feedback(
                    body.get("name", ""), body.get("result", ""),
                    body.get("note", ""), body.get("fair_id", ""), rebuild=False)
                self._json(out)
                return
            if p == "/api/fair/recommend-jobs":
                # v14：实习 / 竞赛 / 论文分开传，换一批按层级逐步放宽
                out = job_recommend.recommend(
                    body.get("major", ""),
                    internships=body.get("internships") or [],
                    competitions=body.get("competitions") or [],
                    papers=body.get("papers") or [],
                    skills=body.get("skills") or [],
                    use_llm=body.get("use_llm", True),
                    shown=body.get("shown") or body.get("exclude") or [],
                    tier=body.get("tier", 0),
                    accept_no_major=bool(body.get("accept_no_major")),
                    allow_relax=bool(body.get("allow_relax")),
                    experiences=body.get("experiences") or [])
                self._json(out)
                return
            if p == "/api/fair/roster/draft":
                # 维护者：来源名单草稿（绑定场次/来源/当前版本/内容摘要，去重）。
                if not self._maint_user():
                    return
                try:
                    out = fair_pipeline.create_draft(
                        task_id=body.get("task_id") or body.get("id") or "",
                        event_id=body.get("event_id") or body.get("fair_id") or "",
                        zphid=body.get("zphid") or "")
                except LookupError as exc:
                    self._json({"ok": False, "error": str(exc)}, 404)
                    return
                except fair_pipeline.PipelineError as exc:
                    out = {"ok": False, "code": exc.code,
                           "error": str(exc)}
                    out.update(exc.extra)
                    self._json(out, 400)
                    return
                except Exception as exc:               # noqa: BLE001
                    traceback.print_exc()
                    self._json({"ok": False, "code": "draft_failed",
                                "error": str(exc)[:200]}, 500)
                    return
                self._json({"ok": True, "draft": out,
                            "draft_id": out["id"], "preview": out["preview"],
                            "needs_confirm": out["needs_confirm"],
                            "duplicate": out["status"] == "approved"}, 200)
                return
            if p == "/api/fair/roster/approve":
                # 维护者：一次审批来源名单 → 冻结场次版本 → 自动跑补全/匹配任务。
                _u = self._maint_user()
                if not _u:
                    return
                try:
                    out = fair_pipeline.approve_draft(
                        draft_id=body.get("draft_id") or "",
                        task_id=body.get("task_id") or body.get("id") or "",
                        event_id=body.get("event_id") or body.get("fair_id") or "",
                        zphid=body.get("zphid") or "",
                        confirm_anomalies=bool(body.get("confirm_anomalies")),
                        reviewer=_u.get("user_id", ""))
                except LookupError as exc:
                    self._json({"ok": False, "error": str(exc)}, 404)
                    return
                except fair_pipeline.ConfirmRequired as exc:
                    out = {"ok": False, "code": exc.code, "error": str(exc)}
                    out.update(exc.extra)
                    self._json(out, 409)
                    return
                except fair_pipeline.Conflict as exc:
                    out = {"ok": False, "code": exc.code, "error": str(exc)}
                    out.update(exc.extra)
                    self._json(out, 409)
                    return
                except fair_pipeline.PipelineError as exc:
                    out = {"ok": False, "code": exc.code, "error": str(exc)}
                    out.update(exc.extra)
                    self._json(out, 400)
                    return
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)[:240]}, 400)
                    return
                except Exception as exc:               # noqa: BLE001
                    traceback.print_exc()
                    self._json({"ok": False, "code": "approve_failed",
                                "error": str(exc)[:200]}, 500)
                    return
                self._json(out, 200)
                return
            if p == "/api/fair/pipeline/retry":
                # 维护者：重试失败任务/失败学生（旧版本拒绝，重新审批）。
                if not self._maint_user():
                    return
                try:
                    out = fair_pipeline.retry_task(
                        body.get("task_id") or body.get("id") or 0,
                        body.get("user_ids") if body.get("user_ids") is not None
                        else None)
                except LookupError as exc:
                    self._json({"ok": False, "error": str(exc)}, 404)
                    return
                except fair_pipeline.Conflict as exc:
                    out = {"ok": False, "code": exc.code, "error": str(exc)}
                    out.update(exc.extra)
                    self._json(out, 409)
                    return
                except fair_pipeline.PipelineError as exc:
                    self._json({"ok": False, "code": exc.code,
                                "error": str(exc)}, 400)
                    return
                except Exception as exc:               # noqa: BLE001
                    traceback.print_exc()
                    self._json({"ok": False, "error": str(exc)[:200]}, 500)
                    return
                self._json({"ok": True, "task": out, "task_id": out["id"]}, 200)
                return
            if p == "/api/fair/roster":
                # 维护者导入的名单按场次落库 → 后台按名单重建 payload。
                # 名单为空数组 = 清空（回到全库口径）；rebuild=False 只落库不重排。
                _u = self._maint_user()
                if not _u:
                    return
                _raw_fid = str(body.get("fair_id") or body.get("event_id") or "").strip()
                fid = _raw_fid or _active_fair_id()
                if _raw_fid and not roster_store.has_event(fid):
                    self._json({"ok": False, "fair_id": fid,
                                "error": "场次未登记：%s" % fid}, 400)
                    return
                mode = str(body.get("mode") or "").strip().lower()
                if mode == "backfill":
                    # 补录：只更新已匹配名单行的岗位列，不动名单/备注/其他表。
                    _rows = body.get("rows")
                    if _rows is None:
                        _rows = body.get("positions")
                    try:
                        out = roster_store.backfill_positions(
                            fid, _rows, source=body.get("source"),
                            strict=bool(body.get("strict")))
                    except ValueError as exc:
                        self._json({"ok": False, "fair_id": fid,
                                    "error": str(exc)[:240]}, 400)
                        return
                    if body.get("rebuild") is False or not out.get("updated"):
                        started = False
                    else:
                        _ROSTER_REBUILD["fair_id"] = fid
                        started = _trigger_roster_rebuild()
                    out.update({"rebuilding": started,
                                "busy": _ROSTER_REBUILD["busy"]})
                    self._json(out)
                    return
                names = body.get("names")
                if names is None:
                    self._json({"ok": False, "error": "缺 names；查状态用 GET"}, 400)
                    return
                notes = {}
                for m in (body.get("missing") or body.get("missed") or []):
                    if isinstance(m, dict) and m.get("name"):
                        notes[m["name"]] = m.get("note") or m.get("why") or ""
                # 本场口径：rows 数组或 meta 字典二选一；缺项就是空，不继承。
                raw_rows = body.get("rows") or []
                meta = {}
                for r in raw_rows:
                    if isinstance(r, dict) and r.get("name"):
                        meta[str(r["name"]).strip()] = {
                            "booth": r.get("booth") or "",
                            "headcount": r.get("headcount"),
                            "application": r.get("application") or ""}
                for k, v in (body.get("meta") or {}).items() if isinstance(
                        body.get("meta"), dict) else []:
                    if isinstance(v, dict):
                        meta[str(k).strip()] = v
                has_positions_field = ("positions" in body)
                rows_have_positions = any(
                    isinstance(r, dict) and ("positions" in r or "raw" in r)
                    for r in raw_rows)
                if has_positions_field:
                    positions = body.get("positions")
                elif rows_have_positions:
                    positions = raw_rows
                else:
                    positions = None
                source = body.get("source")
                # 只改备注/未改动时匹配输入不变，不启动后台重算。
                _sig0 = (tuple(roster_store.get_names(fid)),
                         roster_store.positions_fp(fid),
                         roster_store.meta_fp(fid))
                try:
                    if positions is None and source is None:
                        # 只保存名单/备注/展位时保留同场已有岗位，不清空。
                        n = roster_store.set_names(fid, names, notes, meta)
                    else:
                        # 带岗位或显式来源的正式整场版：旧岗位不静默带入。
                        n = roster_store.set_names(fid, names, notes, meta,
                                                   positions=positions, source=source)
                except ValueError as exc:
                    self._json({"ok": False, "fair_id": fid,
                                "error": str(exc)[:240]}, 400)
                    return
                _sig1 = (tuple(roster_store.get_names(fid)),
                         roster_store.positions_fp(fid),
                         roster_store.meta_fp(fid))
                closed_tasks = []
                autoclose_error = None
                if n > 0:
                    try:
                        closed_tasks = fair_ops.close_roster_tasks(fid, n)
                    except Exception as exc:
                        traceback.print_exc()
                        autoclose_error = "%s: %s" % (
                            type(exc).__name__, str(exc)[:200])
                if body.get("rebuild") is False or _sig0 == _sig1:
                    started = False
                else:
                    _ROSTER_REBUILD["fair_id"] = fid
                    started = _trigger_roster_rebuild()
                out = {"ok": True, "fair_id": fid, "count": n,
                       "rebuilding": started,
                       "busy": _ROSTER_REBUILD["busy"],
                       "closed_tasks": closed_tasks}
                if autoclose_error:
                    out["autoclose_error"] = autoclose_error
                self._json(out)
                return
            if p == "/api/fair/rebuild":
                if not self._maint_user():
                    return
                payload = fair_bridge.build()
                _preview_cache_clear()      # 库变了，旧画像预览不再可信
                self._json({"ok": True, "stats": payload["stats"]})
                return
            if p == "/api/fair/preview":
                # 薄页面「换画像预览」：按请求里的画像跑一遍 装载→匹配→组装，
                # 返回与 payload 同形状的结果。不动 fair_active、不写 fair_profiles、
                # 不覆盖 data/fair_payload.json —— 生效画像仍是当前学生那份。
                doc = body.get("document") or body.get("profile") or body
                doc = cache_guard.normalize_profile_doc(doc)
                _raw_peid = str(body.get("event_id") or body.get("fair_id") or "").strip()
                _peid = str(doc.get("fair_id") or _raw_peid or "").strip()
                if _raw_peid and _peid != _raw_peid:
                    self._json({"ok": False, "fair_id": _raw_peid,
                                "error": "预览画像场次与显式场次不一致"}, 400)
                    return
                if _peid and not roster_store.has_event(_peid):
                    self._json({"ok": False, "fair_id": _peid,
                                "error": "场次未登记：%s" % _peid}, 400)
                    return
                if _peid and not doc.get("fair_id"):
                    doc = dict(doc)
                    doc["fair_id"] = _peid
                _mk_ctx = (fair_bridge.strict_event_context if _peid
                           else fair_bridge.legacy_event_context)
                # 同一份画像反复预览（点详情/返回/点下一家）直接命中缓存，
                # 不再每次重算 145 家。键走 cache_guard，且混入场次上下文与库结构。
                with _mk_ctx():
                    _pfp = fair_bridge.input_fingerprint(_peid, doc)
                    _ck = cache_guard.key(
                        "fair_preview", _peid, doc, _pfp,
                        roster_store.get_names(_peid),
                        display_version.for_event(_peid),
                        fair_bridge.match_context(),
                        roster_store.schema_status()["state"])
                _hit = _preview_cache_get(_ck)
                if _hit is not None:
                    self._json(dict(_hit, cached=True))
                    return
                try:
                    with _mk_ctx():
                        payload = fair_bridge.build_preview(doc)
                except ValueError as exc:
                    self._json({"ok": False, "fair_id": _peid,
                                "error": str(exc)[:240]}, 400)
                    return
                except Exception as exc:
                    traceback.print_exc()
                    self._json({"ok": False,
                                "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])})
                    return
                _out = {"ok": True, "rows": payload.get("rows") or [],
                        "weights": payload.get("weights") or {},
                        "profile": payload.get("profile") or {},
                        "intent_semantics": payload.get("intent_semantics") or {},
                        "campus_no_fit": payload.get("campus_no_fit") or {},
                        "biz_fit_no": payload.get("biz_fit_no") or {},
                        "stats": payload.get("stats") or {}}
                if _ck:
                    _preview_cache_put(_ck, _out)
                self._json(_out)
                return
            # v12 测试数据库：把「这次填了什么 + 排出了什么」落一条只追加的记录
            if p == "/api/fair/test-save":
                payload = json.load(open(PAYLOAD, encoding="utf-8"))
                out = test_sessions.save(
                    payload, tag=body.get("tag", ""), sid=body.get("sid", ""),
                    note=body.get("note", ""), top_n=int(body.get("top_n") or 12),
                    browser=body.get("browser") or None)
                self._json(out)
                return
            # 按 id 删除单条测试记录；不做批量清空，避免误删真人数据
            if p == "/api/fair/test-delete":
                if not self._maint_user():
                    return
                self._json(test_sessions.delete(body.get("id")))
                return
            self.send_error(404)
        except Exception as exc:
            traceback.print_exc()
            self._json({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}, 500)

    def log_message(self, fmt, *args):
        sys.stderr.write("[fair_server] %s\n" % (fmt % args))


def _already_serving(host: str, port: int, timeout: float = 0.5) -> bool:
    """启动前探测该端口是否已有服务在响应。

    Windows 的 SO_REUSEADDR 允许两个进程同时 LISTENING 同一端口
    （2026-11-15 实测：旧进程没死、新进程照常启动成功，请求随机打到旧代码上，
    表现成「改了代码不生效」「缓存指纹是新的但结果是旧的」）。光靠 bind 不报错
    发现不了，必须主动 connect 一次：连得上就说明已经有服务在跑。
    """
    import socket
    probe = "127.0.0.1" if host in ("", "0.0.0.0", "::") else host
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex((probe, port)) == 0
    except OSError:
        return False
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser()
    # 托管环境（单端口反代）会注入 PORT 并要求绑定 0.0.0.0；本地不设环境变量时
    # 行为与原来完全一致（127.0.0.1:8102）。host 不读通用的 HOST 变量——容器常把
    # 它设成主机名，会被误当成监听地址；托管场景请用 FAIR_HOST 或显式 --host。
    ap.add_argument("--host", default=os.environ.get("FAIR_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("PORT", "8102") or "8102"))
    a = ap.parse_args()
    # 单实例纪律：同端口只允许一个服务。多实例请换端口，不要重复绑定。
    if _already_serving(a.host, a.port):
        print("✗ %s:%d 已有服务在响应，拒绝启动第二个实例。" % (a.host, a.port))
        print("  Windows 允许两个进程绑定同一端口，同时跑会让请求随机打到旧代码上。")
        print("  查旧进程： netstat -ano | findstr :%d" % a.port)
        print("  停掉旧进程： taskkill /F /PID <PID>")
        print("  确认没有 LISTENING 后重新启动；确实要并行请改用另一个端口。")
        raise SystemExit(2)
    # 运行时活库不入库：仓库只放只读种子 careersafari.db.seed，
    # 首次启动复制出本地库。git pull / stash / checkout 永远不会再替换
    # 一个正在被 SQLite 写入的文件（2026-11-15 实测会写成 disk image is malformed）。
    # 复制的实现在 repository.ensure_live_db（连接层也调它），这里只负责提示。
    import repository
    repository.ensure_live_db(quiet=False)
    # 缓存同理：活缓存服务一跑就会被改写，跟踪它等于让 clone 出来的 git status
    # 永久是脏的。仓库只放 *.seed，缺活文件时在这里复制出来。
    try:
        import cache_guard
        _restored = cache_guard.restore_seeds()
        if _restored:
            print("  已从只读种子恢复缓存：%s" % "、".join(_restored))
    except Exception as exc:
        print("  缓存种子恢复失败：%s（首屏仍可读 payload，重建会重算）" % exc)
    # 2026-12-06：演示环境的两个对齐。托管沙箱的 Python 版本与本地不同，AST 指纹
    # 不一致 → payload 被误判「代码已变」；再加上有人在网页上提交过新画像，
    # 库里 current 指向了别的 fair_id → 每次请求都重建，而沙箱没有 LLM key，
    # 重建只能把大模型判定退化成 ask（网页版 30 家「待核实」就是这么来的）。
    # FAIR_PAYLOAD_FP_LOCK=1 时按 payload 对齐指纹与生效画像指针，只改指针不动画像内容。
    if os.environ.get("FAIR_PAYLOAD_FP_LOCK") == "1" and os.path.exists(PAYLOAD):
        try:
            with open(PAYLOAD, encoding="utf-8") as _pf:
                _pdata = json.load(_pf)
            _locked = (_pdata.get("code_fp") or "").strip()
            if _locked:
                try:
                    _native = cache_guard.build_fp()
                except Exception:
                    _native = ""
                if _native and _native != _locked:
                    print("  代码指纹对齐：本机 %s ≠ payload %s，以 payload 为准"
                          "（跨 Python 版本的 AST 差异）" % (_native, _locked))
                os.environ["FAIR_CODE_FP_LOCKED"] = _locked
            _want = (_pdata.get("active_fair_id") or "").strip()
            if _want:
                try:
                    import fair_ingest as _fi
                    _con = _fi.connect()
                    try:
                        _cur = _con.execute(
                            "SELECT fair_id FROM fair_active WHERE id='current'").fetchone()
                        _has = _con.execute(
                            "SELECT 1 FROM fair_profiles WHERE fair_id=?", (_want,)).fetchone()
                        if _cur and _cur[0] != _want and _has:
                            _con.execute(
                                "UPDATE fair_active SET fair_id=? WHERE id='current'", (_want,))
                            _con.commit()
                            print("  生效画像对齐：库内 %s → payload 的 %s" % (_cur[0], _want))
                    finally:
                        _con.close()
                except Exception as _exc:
                    print("  生效画像对齐失败（沿用库内当前画像）：%s" % _exc)
        except Exception as _exc:
            print("  指纹对齐失败（按本机计算）：%s" % _exc)
    if not os.path.exists(PAYLOAD):
        fair_bridge.build()
    # 企业端搜索/初筛接口复用 portal.py，需要先初始化模型；不初始化会静默降级成关键词规则
    try:
        if portal.setup_model():
            print("  模型：已配置（/api/filter 走大模型初筛）")
        else:
            print("  模型：未配置 key，/api/filter 走关键词规则")
    except Exception as exc:
        print("  模型初始化失败：%s（/api/filter 走关键词规则）" % exc)
    print("双选会助手 v6 同源服务  http://%s:%d/   （四端工作台：采集 / 企业 / 匹配）"
          % (a.host, a.port))
    print("  采集端单页 /fair.html ｜ 报告数据 GET /api/fair/payload")
    # 维护者运营自动化：后台定时巡检公告/名单状态，只把变化写进待办（GET /api/fair/ops）。
    # FAIR_OPS_PATROL_MIN=0 可关闭（测试/临时排障用）。
    try:
        _ops_min = int(os.environ.get("FAIR_OPS_PATROL_MIN", "30") or "0")
    except ValueError:
        _ops_min = 30
    if _ops_min > 0:
        try:
            fair_ops.start_scheduler(_ops_min * 60)
            print("  运营巡检：每 %d 分钟自动检查公告与名单状态" % _ops_min)
        except Exception as exc:
            print("  运营巡检启动失败：%s" % exc)
    # 第二批：恢复上次未完成的名单审批流水线（running→queued，逐人匹配可续跑）。
    try:
        _resumed = fair_pipeline.resume_all()
        if _resumed:
            print("  名单流水线：已恢复 %d 个未完成任务" % len(_resumed))
    except Exception as exc:
        print("  名单流水线恢复失败：%s" % exc)
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
