# -*- coding: utf-8 -*-
"""用户级「已去 / 已投递」标记：跨场保留、只用于展示过滤（2026-12-14）。

锁三件事：
1. 标记按 (user_id, company, mark) 存，不绑定场次，下一场仍读得到；
2. 排行表两个选项「排除已投递 / 排除已去」只过滤展示，不改分数/名次；
3. 接口未登录只读返回空、写入 401；登录用户只能读写自己的标记。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import user_marks  # noqa: E402
import fair_server as S  # noqa: E402


class MarksStore(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self._old = user_marks.DB
        user_marks.DB = os.path.join(self.td.name, "marks.db")
        self.addCleanup(lambda: setattr(user_marks, "DB", self._old))

    def test_marks_survive_next_event_and_isolate_users(self):
        a = user_marks.set_mark("u1", "甲企业", "visited", event_id="E1")
        self.assertEqual((a["company"], a["mark"], a["event_id"]),
                         ("甲企业", "visited", "E1"))
        self.assertTrue(a["updated_at"])
        user_marks.set_mark("u1", "甲企业", "applied", event_id="E1")
        user_marks.set_mark("u1", "乙企业", "visited", event_id="E1")

        got = user_marks.list_marks("u1")
        self.assertEqual(
            {(x["company"], x["mark"]) for x in got},
            {("甲企业", "visited"), ("甲企业", "applied"), ("乙企业", "visited")})
        self.assertEqual(user_marks.list_marks("u2"), [], "不同用户标记必须隔离")
        self.assertEqual(user_marks.list_marks(""), [])

        # 下一场不带 event_id 读取 → 上一场标记全部还在（跨场记住）
        nxt = user_marks.list_marks("u1")
        self.assertIn(("甲企业", "applied"),
                      {(x["company"], x["mark"]) for x in nxt})
        # 按场次筛只用于审计最近标记场次，不参与跨场读取
        self.assertEqual(user_marks.list_marks("u1", "E2"), [])
        self.assertEqual(len(user_marks.list_marks("u1", "E1")), 3)

        # 取消只删一个标记，另一个保留
        self.assertIsNone(user_marks.set_mark("u1", "甲企业", "visited", on=False))
        left = {(x["company"], x["mark"]) for x in user_marks.list_marks("u1")}
        self.assertEqual(left, {("甲企业", "applied"), ("乙企业", "visited")})

    def test_marks_show_cross_event_and_upsert_latest_event(self):
        user_marks.set_mark("u1", "甲企业", "visited", event_id="E1")
        row = user_marks.set_mark("u1", "甲企业", "visited", event_id="E2")
        self.assertEqual(row["event_id"], "E2")
        got = user_marks.list_marks("u1")
        self.assertEqual(len(got), 1, "同一用户同一企业同一标记只能有一行")

    def test_validation(self):
        for args in (("", "甲", "visited"),
                     ("u1", "", "visited"),
                     ("u1", "甲", "other")):
            with self.assertRaises(ValueError):
                user_marks.set_mark(*args)


class MarksApi(unittest.TestCase):
    USERS = {
        "tok1": {"user_id": "u1", "account": "a1", "nickname": "甲",
                 "school": "", "major": "", "role": "student"},
        "tok2": {"user_id": "u2", "account": "a2", "nickname": "乙",
                 "school": "", "major": "", "role": "student"},
    }

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self._old = user_marks.DB
        user_marks.DB = os.path.join(self.td.name, "marks.db")
        self.addCleanup(lambda: setattr(user_marks, "DB", self._old))

        self.patches = [
            mock.patch.object(S.auth_srv, "user_of",
                              side_effect=lambda tok, db=None: self.USERS.get(tok)),
            mock.patch.object(S.Handler, "log_message", lambda *a, **k: None),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def _req(self, method, path, body=None, cookie=""):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if cookie:
            req.add_header("Cookie", "fair_uid=" + cookie)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_api_login_and_user_isolation(self):
        code, out = self._req("GET", "/api/fair/marks")
        self.assertEqual(code, 200)
        self.assertFalse(out["login"])
        self.assertEqual(out["items"], [])

        code, out = self._req("POST", "/api/fair/marks",
                              {"company": "甲企业", "mark": "visited", "on": True,
                               "event_id": "E1"})
        self.assertEqual(code, 401)

        code, out = self._req("POST", "/api/fair/marks",
                              {"company": "甲企业", "mark": "applied", "on": True,
                               "event_id": "E1"}, cookie="tok1")
        self.assertEqual(code, 200)
        self.assertTrue(out["ok"] and out["item"]["mark"] == "applied")

        code, out = self._req("GET", "/api/fair/marks", cookie="tok1")
        self.assertTrue(out["login"])
        self.assertEqual([(x["company"], x["mark"]) for x in out["items"]],
                         [("甲企业", "applied")])
        code, out = self._req("GET", "/api/fair/marks", cookie="tok2")
        self.assertEqual(out["items"], [], "u2 不应看到 u1 的标记")

        code, out = self._req("POST", "/api/fair/marks",
                              {"company": "甲企业", "mark": "applied", "on": False},
                              cookie="tok1")
        self.assertEqual(code, 200)
        self.assertFalse(out["on"])
        code, out = self._req("GET", "/api/fair/marks", cookie="tok1")
        self.assertEqual(out["items"], [])


class MarksFrontendWiring(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 Node 执行报告页筛选")
    def test_report_filter_combinations(self):
        """执行实际 JS。先按 gap/infer 筛，再按标记取交集，详情直达不受排除影响。"""
        script = r"""
const assert = require('node:assert/strict');
const src = require('node:fs').readFileSync(process.argv[1], 'utf8');
function load(name) {
  const start = src.indexOf('function ' + name + '(');
  assert.ok(start >= 0, name);
  let i = src.indexOf('{', start);
  let depth = 0, quote = null, esc = false, line = false, block = false;
  for (; i < src.length; i++) {
    const c = src[i], n = src[i + 1];
    if (line) { if (c === '\n') line = false; continue; }
    if (block) { if (c === '*' && n === '/') { block = false; i++; } continue; }
    if (quote) {
      if (esc) esc = false;
      else if (c === '\\') esc = true;
      else if (c === quote) quote = null;
      continue;
    }
    if (c === '/' && n === '/') { line = true; i++; continue; }
    if (c === '/' && n === '*') { block = true; i++; continue; }
    if (c === "'" || c === '"' || c === '`') { quote = c; continue; }
    if (c === '{') depth++;
    else if (c === '}' && --depth === 0) return src.slice(start, i + 1);
  }
  assert.fail('unterminated ' + name);
}
const parts = ['markOn', 'offRank', 'filterReportRows'].map(load).join('\n');
function runner(marks) {
  return Function('userMarks', parts + '\nreturn filterReportRows;')(marks);
}
function row(name, state, gaps, fit) {
  return {name, state, gaps, biz_fit: {fit: fit || 'yes'}};
}
function names(out) { return out.rows.map(r => r.name).join(''); }

// 合成双推断 + 非空短板：只把 A 标为已去，三种模式都应只剩 B（交集，不是并集）
const ab = [row('A', 'inferred', [{}]), row('B', 'inferred', [{}])];
const runAB = runner({A: {visited: {}}, B: {}});
for (const mode of ['all', 'gap', 'infer']) {
  for (const [flags, want, hidden, tag] of [
    [{visited: false, applied: false}, 'AB', 0, '都不勾'],
    [{visited: false, applied: true}, 'AB', 0, '只勾已投递'],
    [{visited: true, applied: false}, 'B', 1, '只勾已去'],
    [{visited: true, applied: true}, 'B', 1, '两个都勾'],
  ]) {
    const out = runAB(ab, mode, flags, false);
    assert.equal(names(out), want, mode + ' ' + tag);
    assert.equal(out.hiddenCount, hidden, mode + ' ' + tag + ' hidden');
  }
  const detail = runAB(ab, mode, {visited: true, applied: true}, 'A');
  assert.equal(names(detail), 'AB', mode + ' detail');
  assert.equal(detail.hiddenCount, 0, mode + ' detail hidden');
}
assert.deepEqual(runAB([], 'all', {visited: true, applied: true}, false),
                 {rows: [], hiddenCount: 0});

// 反例与组合：无标记时 gap/infer 不变；不同标记只藏对应企业；双标记只计一家
const base = [
  row('A', 'inferred', [{kind: 'gaps'}]),
  row('B', 'inferred', []),
  row('C', 'hit', [{kind: 'gaps'}]),
  row('D', 'hit', []),
  row('E', 'inferred', [{}], 'no'),
];
const runBase = runner({A: {visited: {}, applied: {}}, B: {applied: {}},
                        C: {}, D: {}, E: {visited: {}}});
assert.equal(names(runBase(base, 'all', {visited: false, applied: false}, false)), 'ABCDE');
assert.equal(names(runBase(base, 'gap', {visited: false, applied: false}, false)), 'ACE');
assert.equal(names(runBase(base, 'infer', {visited: false, applied: false}, false)), 'ABE');
assert.equal(names(runBase(base, 'all', {visited: true, applied: true}, 'A')), 'ABCDE');

const hideApplied = runBase(base, 'all', {visited: false, applied: true}, false);
assert.equal(names(hideApplied), 'CDE');
assert.equal(hideApplied.hiddenCount, 2, 'A/B 各计一次');
const hideVisited = runBase(base, 'all', {visited: true, applied: false}, false);
assert.equal(names(hideVisited), 'BCD');
assert.equal(hideVisited.hiddenCount, 1, 'A 计入，E 不上榜不计');
const bothMarks = runBase(base, 'all', {visited: true, applied: true}, false);
assert.equal(names(bothMarks), 'CD');
assert.equal(bothMarks.hiddenCount, 2, 'A 同时有两个标记只计一家');
assert.equal(runBase(base, 'all', {visited: true, applied: true}, true).hiddenCount, 0);

// 交集反例：gap 先取 A/C/E 再排除 C/E；infer 先取 A/B/E 再排除 B/E，E 本就不上榜不计数
const runMix = runner({B: {applied: {}}, C: {visited: {}}, E: {visited: {}}});
const gapMix = runMix(base, 'gap', {visited: true, applied: true}, false);
assert.equal(names(gapMix), 'A');
assert.equal(gapMix.hiddenCount, 1, '只计 C，不上榜的 E 不计');
const inferMix = runMix(base, 'infer', {visited: true, applied: true}, false);
assert.equal(names(inferMix), 'A');
assert.equal(inferMix.hiddenCount, 1, '只计 B，不上榜的 E 不计');

// 无关企业被标记隐藏时也不计入「已隐藏」
const offOut = runner({E: {applied: {}}})([base[4]], 'all', {applied: true}, false);
assert.equal(offOut.rows.length, 0);
assert.equal(offOut.hiddenCount, 0);

const booth = Function(load('boothLabel') + '\nreturn boothLabel;')();
for (const absent of ['-', ' — ', ' - ', '', null, undefined]) {
  assert.equal(booth(absent), '展位未提供');
}
assert.equal(booth('体育中心-240'), '展位 体育中心-240');
assert.equal(booth(' A-1 '), '展位 A-1');
"""
        result = subprocess.run(
            ["node", "-e", script, os.path.join(ROOT, "js", "report.js")],
            capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_report_has_mark_buttons_and_two_independent_filters(self):
        src = open(os.path.join(ROOT, "js", "report.js"), encoding="utf-8").read()
        for needle in ("/api/fair/marks", "排除已投递", "排除已去",
                       "data-hide-mark", "data-mark", "hideMarks.applied",
                       "hideMarks.visited", "markOn(r.name,'applied')",
                       "markOn(r.name,'visited')"):
            self.assertIn(needle, src)
        # 过滤必须在 render 的展示过滤阶段；calcOne/recompute 不得读标记
        calc = src[src.index("function thinCalcOne"):src.index("var PREVIEW=null")]
        self.assertNotIn("hideMarks", calc)
        self.assertNotIn("userMarks", calc)


if __name__ == "__main__":
    unittest.main()
