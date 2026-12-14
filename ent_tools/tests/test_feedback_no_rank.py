# -*- coding: utf-8 -*-
"""现场反馈只落库，不再参与本场排名/状态。"""
import os
import tempfile
import unittest

import fair_bridge
import fair_ingest


class FeedbackNoRankTest(unittest.TestCase):
    def test_read_feedback_is_empty(self):
        self.assertEqual(fair_bridge.read_feedback(), {})

    def test_save_feedback_does_not_rebuild(self):
        db = os.path.join(tempfile.mkdtemp(), "t.db")
        out = fair_ingest.save_feedback("甲", "yes", db=db)
        self.assertFalse(out.get("payload_rebuilt"))
        self.assertEqual(fair_ingest.read_feedback(db)["甲"]["result"], "yes")


if __name__ == "__main__":
    unittest.main()
