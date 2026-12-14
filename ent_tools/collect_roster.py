# -*- coding: utf-8 -*-
"""按展位表批量采集企业招聘信息（联网并行）。

链路与页面里的「企业搜索」完全一致：
    bing 多查询 -> 抓页面（JS 站用本机 Edge 无头渲染）-> page_matches 校验
    -> 大模型结构化抽取（失败退规则）-> 写回 company_jobs

并行：工作线程只负责抓取、解析、返回；协调线程按完成顺序即时做短事务入库。
单家失败只记一条回执，不中断整批；已写入的企业在中断后可续跑。

纪律：不 sleep 循环；单家失败如实记 miss，继续下一家；每批落库。

用法：
    python -X utf8 collect_roster.py --limit 1        # 冒烟
    python -X utf8 collect_roster.py --event FAIR-xxx # 按场次名单采集
    python -X utf8 collect_roster.py --names 名单.txt # 定向名单（去重保序）
    python -X utf8 collect_roster.py --no-model       # 离线规则抽取，不调模型
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

os.environ.setdefault("FAIR_JS_RENDER", "1")   # JS 招聘页用无头浏览器渲染

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import company_store  # noqa: E402
import fill_inferred_jobs  # noqa: E402
import portal  # noqa: E402
import repository  # noqa: E402
import roster_store  # noqa: E402

DATA = repository.DATA
DB = repository.LIVE_DB
TODO = os.path.join(DATA, "_roster_todo.json")
MISS = os.path.join(DATA, "_roster_miss.json")
RUNS = os.path.join(DATA, "_collect_runs")
PROGRESS = os.path.join(os.path.dirname(HERE), "PROGRESS_采集.md")

# 兼容旧调用：测试与外部脚本仍可 from collect_roster import merge_jobs
merge_jobs = company_store.merge_jobs


class InputError(Exception):
    """名单/场次输入错误：必须明确退出，不能悄悄退回全库或普通采集。"""


def _uniq(names):
    out, seen = [], set()
    for raw in names or []:
        name = str(raw or "").strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def save_item(name, item):
    """统一写入入口（短事务读改写）。失败向上抛，由协调线程记入回执。"""
    return company_store.save(DB, name, item)


def _fresh(item, max_days=365):
    date = str(item.get("date") or "")[:10]
    try:
        got = time.strptime(date, "%Y-%m-%d")
    except ValueError:
        return False
    age = (time.time() - time.mktime(got)) / 86400.0
    return 0 <= age <= max_days


def _can_skip(item):
    """已有岗位 ≠ 采集完成：只有「校招公告来源 + 有方向性真实岗 + 都带来源 +
    日期未过期」才跳过。只有推断岗、泛岗、旧届别、缺来源的都要再采。"""
    if str(item.get("jobSource") or "") != "校招公告" or not _fresh(item):
        return False
    titles = set(fill_inferred_jobs.directed_real(item))
    if not titles:
        return False
    got = {}
    for job in item.get("jobs") or []:
        if isinstance(job, dict) and str(job.get("title") or "").strip() in titles:
            got[str(job.get("title")).strip()] = job
    for title in titles:
        job = got.get(title)
        if not job or not str(job.get("source_url") or "").strip():
            return False
    return True


def _read_names_file(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return _uniq(line.strip() for line in f if line.strip())
    except OSError as exc:
        raise InputError("读不了名单文件 %s：%s" % (path, exc))


def _legacy_todo():
    if os.path.isfile(TODO):
        try:
            return _uniq(json.load(open(TODO, encoding="utf-8")))
        except Exception as exc:
            raise InputError("TODO 快照损坏 %s：%s" % (TODO, exc))
    booths = json.load(open(os.path.join(DATA, "booths.json"), encoding="utf-8"))
    todo = _uniq(b.get("name") for b in booths if b.get("name"))
    with open(TODO, "w", encoding="utf-8") as f:
        json.dump(todo, f, ensure_ascii=False, indent=1)
    print("已从展位表重建名单：%d 家" % len(todo))
    return todo


def _pick_todo(args):
    """按显式场次 / 定向名单 / 重试清单 / 旧快照 决定本轮企业。

    场次已登记但名单为空 → 报错退出（等待发布），不回退全库。
    定向名单不再拿旧 TODO 过滤，避免换名单后静默丢企业。
    """
    if args.event:
        eid = str(args.event).strip()
        if not roster_store.has_event(eid):
            raise InputError("场次未登记名单：%s" % eid)
        names = _uniq(roster_store.get_names(eid))
        if not names:
            raise InputError("场次名单为空（尚未发布）：%s" % eid)
        return names
    if args.names:
        return _read_names_file(args.names)
    if args.retry_miss:
        if not os.path.isfile(MISS):
            raise InputError("没有上次失败清单 %s，拒绝退化成普通采集" % MISS)
        try:
            return _uniq(json.load(open(MISS, encoding="utf-8")))
        except Exception as exc:
            raise InputError("失败清单损坏 %s：%s" % (MISS, exc))
    return _legacy_todo()


def _run_id(event, mode):
    """一次采集的稳定标识：同一场次/模式共用一个回执文件。

    不用企业名拼 hash：名单补一家、换一行顺序就变成新 run，中断后的
    已写入记录全丢，续跑退化成重跑。企业名只存在回执的 key 里。
    """
    raw = "|".join([mode, event or "all", "v2"])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _state_path(event, run_id):
    folder = os.path.join(RUNS, event or "all")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, run_id + ".json")


def _load_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _dump_atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _pending(todo, receipts, keep_missing=False):
    """续跑：只跳过上一轮已确认写入（且有岗位）的企业。

    0 岗不是成功：状态写进去了，但采集没拿到东西；续跑要再试。
    """
    def done(name):
        r = receipts.get(name) or {}
        if not r.get("written"):
            return False
        return keep_missing or bool(r.get("jobs"))
    return [n for n in todo if not done(n)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    # 6 个线程对 bing / 企业官网都不算压；真正上限由 portal 的 HTTP 信号量
    # （12）和浏览器信号量（2）卡住，不会把无头渲染挤爆。
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--force", action="store_true", help="已有岗位/已完成回执的也重采")
    ap.add_argument("--event", default="", help="按场次名单采集（roster_store）")
    ap.add_argument("--names", help="只采文件里列出的企业（每行一个，去重保序）")
    ap.add_argument("--retry-miss", action="store_true",
                    help="只重跑上次没抓到岗位的企业（读 _roster_miss.json）")
    ap.add_argument("--scope-only", action="store_true",
                    help="只补主营业务：有岗位但主营为空的企业，走页面缓存跑一次模型")
    ap.add_argument("--no-model", action="store_true", help="不调用大模型，只走规则抽取")
    args = ap.parse_args()

    if args.no_model:
        portal.MODEL_ON.clear()
        print("模型：已禁用（--no-model），只走规则抽取")
    elif not portal.setup_model():
        print("缺少 API key，只能走规则抽取", file=sys.stderr)
    else:
        print("模型：%s" % portal.MODEL_ON.get("model"))

    scope_only = args.scope_only
    try:
        if scope_only:
            todo = []
            with repository.connect() as con:
                for name, ij in con.execute("SELECT name,item_json FROM company_jobs"):
                    try:
                        it = json.loads(ij)
                    except Exception:
                        continue
                    if (it.get("jobs") or []) and \
                            str(it.get("biz_scope") or "").strip() in ("", "未知"):
                        todo.append(name)
            if args.event:
                allowed = set(roster_store.get_names(args.event))
                todo = [n for n in todo if n in allowed]
            print("主营为空且有岗位：%d 家" % len(todo))
        else:
            todo = _pick_todo(args)
    except InputError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if not args.force and not scope_only and not args.names and not args.retry_miss:
        with repository.connect() as con:
            have = set()
            for name, ij in con.execute("SELECT name,item_json FROM company_jobs"):
                try:
                    if _can_skip(json.loads(ij)):
                        have.add(name)
                except Exception:
                    pass
        todo = [n for n in todo if n not in have]
    if args.limit:
        todo = todo[: args.limit]
    print("待采集 %d 家，%d 线程" % (len(todo), args.workers))
    if not todo:
        return 0

    mode = "scope" if scope_only else "collect"
    rid = _run_id(args.event, mode)
    state_path = _state_path(args.event, rid)
    state = _load_state(state_path)
    receipts = state.get("receipts") if isinstance(state.get("receipts"), dict) else {}
    if not args.force and receipts:
        # 只跳过「已写入且有岗位」的；0 岗的虽然状态已落库，但采集本身失败了，
        # 续跑时要重试（是否值得重试交给 --retry-miss / 人判断）。
        done = {n for n, r in receipts.items()
                if r.get("written") and (scope_only or r.get("jobs"))}
        if done:
            todo = _pending(todo, receipts, keep_missing=scope_only)
            print("续跑：跳过已写入 %d 家，剩 %d 家" % (len(done), len(todo)))
            if not todo:
                return 0
    state = {"run_id": rid, "event": args.event or "", "mode": mode,
             "todo": todo, "receipts": receipts, "updated_at": ""}

    t0 = time.time()
    ok = miss = write_fail = 0
    errors = 0
    miss_names = []
    old_miss = []
    if not scope_only:
        try:
            old_miss = _uniq(json.load(open(MISS, encoding="utf-8")))
        except (OSError, ValueError):
            old_miss = []

    def work(name):
        st = time.time()
        if scope_only:
            try:
                got = portal.build(name)
            except Exception as exc:
                return name, {"biz_scope": "未知", "note": str(exc)[:60]}, \
                    time.time() - st, "采集异常 %s" % str(exc)[:60]
            scope = str(got.get("biz_scope") or "").strip() or "未知"
            return name, {"biz_scope": scope}, time.time() - st, ""
        item = {}
        # 搜索偶尔瞬时失败（bing 返回空页 / 渲染异常）：只对「没拿到页面」立即
        # 再试一次，不 sleep、不循环；抓到页面但没岗位说明确实没有，重试没意义。
        last = ""
        for attempt in (1, 2):
            try:
                item = portal.build(name)
            except Exception as exc:
                last = str(exc)[:60]
                item = {"name": name, "jobs": [], "note": "采集异常 %s" % last,
                        "nature": "未知", "city": "未知", "industry": "未知"}
            note = item.get("note") or ""
            if item.get("jobs") or not ("没抓到页面" in note or "采集异常" in note):
                break
        item.setdefault("id", "web-" + str(abs(hash(name)) % 10 ** 8))
        item.setdefault("name", name)
        return name, item, time.time() - st, ""

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(work, n): n for n in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            try:
                name, item, dt, err = fut.result()
            except Exception as exc:
                name, item, dt, err = futs[fut], {}, 0.0, "线程异常 %s" % str(exc)[:60]
            written = False
            if err:
                errors += 1
            elif scope_only:
                if str(item.get("biz_scope") or "") not in ("", "未知"):
                    try:
                        save_item(name, item)
                        written = True
                    except Exception as exc:
                        write_fail += 1
                        err = "写库失败 %s" % str(exc)[:60]
            else:
                try:
                    save_item(name, item)
                    written = True
                except Exception as exc:
                    write_fail += 1
                    err = "写库失败 %s" % str(exc)[:60]
            n_jobs = len(item.get("jobs") or [])
            if scope_only:
                print("[%d/%d] %-28s 主营=%s %.1fs" % (
                    i, len(todo), name[:26],
                    "有" if str(item.get("biz_scope") or "") not in ("", "未知") else "无", dt),
                    flush=True)
            else:
                good = bool(written and n_jobs)
                if good:
                    ok += 1
                else:
                    miss += 1
                    miss_names.append(name)
                line = "[%d/%d] %s %-28s jobs=%-3d %s %.0fs%s" % (
                    i, len(todo), "OK " if good else "MISS", name[:26], n_jobs,
                    item.get("city") or "?", dt, (" " + err) if err else "")
                print(line, flush=True)
                with open(PROGRESS, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            receipts[name] = {"written": written, "jobs": n_jobs, "error": err,
                              "note": item.get("note") or "", "city": item.get("city") or "",
                              "seconds": round(dt, 1),
                              "at": time.strftime("%Y-%m-%d %H:%M:%S")}
            state["receipts"] = receipts
            state["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            try:
                _dump_atomic(state_path, state)
            except OSError as exc:
                print("回执写入失败：%s" % exc, file=sys.stderr)

    if not scope_only:
        # 失败清单是「当前仍缺岗位」的全集：保留上次还没补上的（本次没跑到的），
        # 去掉这次已经抓到的，再并入本次新失败。整份原子替换。
        got_jobs = {n for n in todo if (receipts.get(n) or {}).get("jobs")}
        merged_miss = [n for n in old_miss if n not in got_jobs]
        merged_miss += [n for n in miss_names if n not in merged_miss]
        try:
            _dump_atomic(MISS, merged_miss)
            _dump_atomic(os.path.join(os.path.dirname(state_path),
                                      rid + ".miss.json"), merged_miss)
        except OSError as exc:
            print("失败清单写入失败：%s" % exc, file=sys.stderr)
    dur = time.time() - t0
    if scope_only:
        cur = [receipts[n] for n in todo if n in receipts]
        filled = sum(1 for r in cur if r.get("written"))
        summary = "\n完成：主营补出 %d 家 / 仍为未知 %d 家，用时 %.1f 分钟\n" % (
            filled, len(cur) - filled, dur / 60)
    else:
        summary = "\n完成：有岗位 %d 家 / 0 岗 %d 家，用时 %.1f 分钟" % (ok, miss, dur / 60)
        if write_fail:
            summary += "；写库失败 %d 家" % write_fail
        summary += "\n"
        if miss_names:
            summary += "未抓到岗位的名单已写入 %s（可用 --retry-miss 重跑）\n" % os.path.basename(MISS)
        if ok == 0:
            summary += "整批 0 岗：先查搜索/网络是否正常，再判断名单本身\n"
    print(summary)
    with open(PROGRESS, "a", encoding="utf-8") as f:
        f.write(summary)
    infra_fail = not scope_only and bool(todo) and ok == 0
    if write_fail or infra_fail or (errors and errors == len(todo)):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
