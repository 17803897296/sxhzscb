# -*- coding: utf-8 -*-
"""词表判据自洽：biz_recheck.FIELDS / FIELD_EXTRA。

原有一条前后端 parity 测试（页面 BIZ_FIELDS ↔ 后端 FIELDS），补的是两份
手写副本漂移的真实翻车。2026-11-29 去掉离线运行后，页面本地引擎整块删除，
BIZ_FIELDS 只留在 Python 一份 —— 没有第二份实现，漂移风险归零，parity
测试完成历史使命，删除。剩下的自洽测试（细分词不混进强词等）保留。
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import biz_recheck as B  # noqa: E402


class TestBizTableParity(unittest.TestCase):
    def test_extra_words_are_not_in_strong(self):
        """细分词与强词不能重复：重复会让「别的行业」判定把自家词算进去。"""
        for field, extra in B.FIELD_EXTRA.items():
            dup = set(extra) & set(B._STRONG_BY_FIELD.get(field) or ())
            self.assertFalse(dup, "%s 细分词与强词重复：%s" % (field, dup))


if __name__ == "__main__":
    unittest.main()
