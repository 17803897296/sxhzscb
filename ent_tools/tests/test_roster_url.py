# -*- coding: utf-8 -*-
"""企业端网页名单提取：只从「名称」列取企业名，别把序号/性质当公司名。

2026-11-29 同学加的企业端「贴网址 → 自动提取名单」依赖 roster_url，这里钉住
三件事：

1. 表头写法不止「公司名称」一种 —— 参会单位 / 用人单位 / 单位 都算；
2. 名单页第一行常是 colspan 合并的标题（「…双选会参会单位名录」），
   按标题取列会把「序号」列当公司名，抽出一堆 "10" "11"；
3. 「单位性质」这种列不能被当成名称列（只认整格相等的「单位」）。
"""
import unittest

import roster_url as R


def _table(rows, header_cols=None):
    head = ""
    if header_cols:
        head = "<tr>" + "".join("<td>%s</td>" % c for c in header_cols) + "</tr>"
    body = "".join("<tr>" + "".join("<td>%s</td>" % c for c in row) + "</tr>"
                   for row in rows)
    return "<html><body><table>" + head + body + "</table></body></html>"


class RosterUrlTests(unittest.TestCase):
    def test_company_name_header(self):
        html = _table([["1", "南京会心升学科技有限公司", "数学老师"],
                       ["2", "江苏鱼跃医疗设备股份有限公司", "研发"]],
                      ["序号", "公司名称", "岗位"])
        self.assertEqual(R.names_from_html(html),
                         ["南京会心升学科技有限公司", "江苏鱼跃医疗设备股份有限公司"])

    def test_attendee_unit_header(self):
        html = _table([["1", "格力电器（成都）有限公司", "A01"]],
                      ["序号", "参会单位", "展位号"])
        self.assertEqual(R.names_from_html(html), ["格力电器（成都）有限公司"])

    def test_bare_unit_header(self):
        html = _table([["1", "上汽大众汽车有限公司仪征分公司", "A01"]],
                      ["序号", "单位", "展位"])
        self.assertEqual(R.names_from_html(html), ["上汽大众汽车有限公司仪征分公司"])

    def test_title_row_is_not_header(self):
        """标题行（colspan 合并成单格）不能被当表头，否则抓到的是序号。"""
        html = ("<table><tr><td colspan=\"3\">2026 年某某大学双选会参会单位名录</td></tr>"
                "<tr><td>序号</td><td>单位</td><td>展位</td></tr>"
                "<tr><td>10</td><td>南京圣和药业股份有限公司</td><td>A10</td></tr></table>")
        self.assertEqual(R.names_from_html(html), ["南京圣和药业股份有限公司"])

    def test_nature_column_not_taken_as_name(self):
        """「单位性质」含「单位」二字，不能被当名称列（只认整格相等）。"""
        html = _table([["1", "民营", "南京圣和药业股份有限公司"]],
                      ["序号", "单位性质", "单位名称"])
        self.assertEqual(R.names_from_html(html), ["南京圣和药业股份有限公司"])

    def test_no_header_no_names(self):
        """没有名称表头的表格不乱猜。"""
        html = _table([["1", "A01", "2026-12-01"]], ["序号", "展位号", "时间"])
        self.assertEqual(R.names_from_html(html), [])

    def test_duplicate_and_blank_names_dropped(self):
        html = _table([["1", "南京圣和药业股份有限公司"],
                       ["2", " 南京圣和药业股份有限公司 "],
                       ["3", ""]], ["序号", "公司名称"])
        self.assertEqual(R.names_from_html(html), ["南京圣和药业股份有限公司"])

    def test_reject_non_public_url(self):
        """只放行 http(s)，且不给访问本机（file:// 也进不来）。"""
        for url in ("", "file:///c:/a.html", "ftp://x/y.html",
                    "http://127.0.0.1:8102/enterprises.html", "http://localhost/a"):
            out = R.api_roster_url({"url": url})
            self.assertFalse(out["ok"], url)
            self.assertTrue(out["error"])


if __name__ == "__main__":
    unittest.main()
