# -*- coding: utf-8 -*-
"""匹配端开始页：场次状态（有名单→匹配，无名单/更新中→预约）与低频新场次通知。"""
import os
import sys
import tempfile
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import auth_srv  # noqa: E402
import fair_ops as OPS  # noqa: E402
import repository  # noqa: E402
import reservation_store as RS  # noqa: E402
import roster_store  # noqa: E402


def _ev(zid, title, date="2099-12-20", state="rolling", n=10, **kw):
    it = {
        "kind": "event", "zphid": zid, "title": title,
        "url": "https://example.com/fair/" + zid,
        "source": "江苏91job",
        "meta": date + " · 南京大学 · 体育馆",
        "date": date, "roster_state": state, "roster_count": n,
        "final_basis": "", "signup_deadline": "",
        "announcement_to": "unknown",
    }
    it.update(kw)
    return it


class _IsoBase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "isolated.db")
        self._old = (repository.LIVE_DB, repository._live_ready, auth_srv.DB)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        auth_srv.DB = self.db
        self.addCleanup(self._restore)
        auth_srv.init()

    def _restore(self):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = self._old


class EventCatalogTests(_IsoBase):
    def test_catalog_states_and_actions(self):
        e_ready = auth_srv.add_event("南京大学冬季双选会", "南京大学", "2099-12-20")
        roster_store.set_names(e_ready, ["甲企业", "乙企业"], {}, {})
        e_past = auth_srv.add_event("往期双选会", "南京大学", "2020-01-01")
        e_future = auth_srv.add_event("未来无快照双选会", "东南大学", "2099-12-22")

        t0 = datetime(2026, 12, 16, 1, 0)
        OPS.apply_results(
            {"items": [_ev("z0", "基线场次")], "scanned": 1, "errors": []},
            now=t0)
        res = OPS.apply_results(
            {"items": [
                _ev("z0", "基线场次"),
                _ev("zr", "东南大学冬季双选会", state="rolling", n=5,
                    meta="2099-12-22 · 东南大学 · 体育馆"),
                _ev("zf", "南京师范大学冬季双选会", state="final", n=8,
                    final_basis="announcement_list",
                    meta="2099-12-23 · 南京师范大学 · 体育馆"),
                _ev("ze", "河海大学冬季双选会", state="empty",
                    meta="2099-12-24 · 河海大学 · 体育馆"),
                _ev("zc", "南京理工大学冬季双选会", state="closed",
                    meta="2099-12-25 · 南京理工大学 · 体育馆"),
            ], "scanned": 5, "errors": []}, now=t0)
        by_key = {}
        for t in res["tasks_created"]:
            key = t["payload"].get("item_key") or t["event_ref"]
            by_key[key] = t
        e_roll = OPS.register_event(by_key["z:zr"]["id"], now=t0)["event_id"]
        e_final = OPS.register_event(by_key["z:zf"]["id"], now=t0)["event_id"]
        e_empty = OPS.register_event(by_key["z:ze"]["id"], now=t0)["event_id"]
        e_closed = OPS.register_event(by_key["z:zc"]["id"], now=t0)["event_id"]

        cat = {e["event_id"]: e for e in OPS.event_catalog(today="2026-12-16")}
        self.assertEqual(cat[e_ready]["action"], "match")
        self.assertEqual(cat[e_ready]["action_label"], "匹配")
        self.assertEqual(cat[e_ready]["state_label"], "有名单")
        self.assertEqual(cat[e_ready]["roster_count"], 2)
        self.assertTrue(cat[e_ready]["has_roster"])

        self.assertEqual(cat[e_roll]["action"], "reserve")
        self.assertEqual(cat[e_roll]["action_label"], "预约")
        self.assertEqual(cat[e_roll]["state_label"], "名单更新中")
        self.assertEqual(cat[e_final]["state_label"], "名单已定稿，待发布")
        self.assertEqual(cat[e_final]["action"], "reserve")
        self.assertEqual(cat[e_empty]["state_label"], "未开始 · 名单待公布")
        self.assertEqual(cat[e_closed]["state_label"], "报名已截止")

        self.assertEqual(cat[e_future]["state_label"], "未开始 · 名单更新中")
        self.assertEqual(cat[e_future]["action"], "reserve")
        self.assertEqual(cat[e_past]["state_label"], "名单待公布")
        self.assertEqual(cat[e_past]["action"], "reserve")
        for e in cat.values():
            self.assertEqual(e["action"] == "match", e["has_roster"])

        # 只读：再次读取不改变结果，也不写快照/名单。
        again = {e["event_id"]: e for e in OPS.event_catalog(today="2026-12-16")}
        self.assertEqual(set(cat), set(again))
        self.assertEqual(again[e_ready]["roster_count"], 2)


class NewEventNotifyTests(_IsoBase):
    def test_pref_default_off_and_notify_only_opted_in_users(self):
        e_new = auth_srv.add_event("东南大学冬季双选会", "东南大学", "2099-12-22")
        self.assertFalse(RS.get_new_event_pref("u_no")["new_event"])
        self.assertEqual(RS.new_event_subscriber_ids(), [])
        off = RS.notify_new_event(e_new, event_name="东南大学冬季双选会")
        self.assertEqual(off["skipped"], "no_subscribers")
        self.assertEqual(off["notified"], 0)

        on = RS.set_new_event_pref("u_on", True,
                                   now=datetime(2026, 12, 16, 2, 0))
        self.assertTrue(on["new_event"])
        self.assertTrue(RS.get_new_event_pref("u_on")["new_event"])
        RS.set_new_event_pref("u_off", False)
        self.assertEqual(RS.new_event_subscriber_ids(), ["u_on"])

        out = RS.notify_new_event(e_new, event_name="东南大学冬季双选会",
                                  school="东南大学", held_on="2099-12-22",
                                  now=datetime(2026, 12, 16, 2, 1))
        self.assertEqual(out["notified"], 1)
        self.assertEqual(out["recipients"], 1)
        self.assertIn("新增双选会", out["title"])
        self.assertEqual(RS.list_user_notifications("u_off"), [])
        got = RS.list_user_notifications("u_on")
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["event_id"], e_new)
        self.assertEqual(got[0]["sender"], "系统通知")
        self.assertIn("东南大学", got[0]["body"])

        again = RS.notify_new_event(e_new, event_name="东南大学冬季双选会")
        self.assertEqual(again["skipped"], "already_notified")
        self.assertEqual(again["notified"], 0)
        self.assertEqual(len(RS.list_user_notifications("u_on")), 1)

        RS.set_new_event_pref("u_on", False)
        e_next = auth_srv.add_event("河海大学冬季双选会", "河海大学", "2099-12-24")
        off2 = RS.notify_new_event(e_next, event_name="河海大学冬季双选会")
        self.assertEqual(off2["skipped"], "no_subscribers")
        self.assertEqual(len(RS.list_user_notifications("u_on")), 1)
        with self.assertRaises(ValueError):
            RS.set_new_event_pref("", True)
        with self.assertRaises(ValueError):
            RS.notify_new_event("")


class FrontendWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "js", "report.js"), encoding="utf-8") as f:
            cls.report = f.read()
        with open(os.path.join(ROOT, "js", "match.js"), encoding="utf-8") as f:
            cls.match = f.read()

    def test_report_start_page_flow_is_wired(self):
        src = self.report
        for name in (
            "function isMatchView()", "function isMatchStart()",
            "function matchStartHtml()", "function bindMatchStart(box)",
            "function loadReserveState(", "function loadNotifyPref(",
            "function toggleNotifyPref()", "function toggleReserve(ev)",
            "function updateMatchStartState()", "function enterMatchRanking()",
            "function exitMatchRanking()", "function matchHeaderEventHtml()",
        ):
            self.assertIn(name, src)
        self.assertIn("新增双选会信息通知我", src)
        self.assertNotIn("只在新出双选会信息时提醒", src)
        self.assertIn("/api/fair/notification-prefs", src)
        self.assertIn("/api/fair/event-subscriptions", src)
        self.assertIn("选择场次，开始匹配", src)
        self.assertIn("正在准备你的匹配结果", src)
        self.assertIn("_eventTitle(it)+' · '+_eventStatusLabel(it)", src)
        self.assertIn("matchHeaderEventHtml();", src)
        self.assertIn("id=\"block-change-event\"", src)
        # 起始页不显示隐藏采集卡后残留的排行，也不让版本轮询把它顶掉
        self.assertIn("if(isMatchStart()) return;", src)
        self.assertIn("if(isMatchStart() || (matchPreparing && isMatchView())) return;", src)

    def test_match_style_hides_collect_box_on_landing(self):
        src = self.match
        self.assertIn("body.match-landing #matchbox>.mb-card{display:none}", src)
        self.assertIn(".match-start-card", src)
        self.assertIn(".match-switch", src)
        self.assertIn(".ms-notify-toggle.is-on", src)
        self.assertNotIn("😀", src)


if __name__ == "__main__":
    unittest.main()
