# -*- coding: utf-8 -*-
"""公告检索超时重试与中文错误提示回归测试。"""
import unittest
import urllib.error
from unittest import mock

import fair_notices as N


class _JsonResponse:
    def __init__(self, body=b'{"ok": true}'):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self._body


class FairNoticesRetryTests(unittest.TestCase):
    def test_http_retries_once_after_read_timeout(self):
        calls = []

        def fake_urlopen(req, timeout=12):
            calls.append((req.full_url, timeout))
            if len(calls) == 1:
                raise TimeoutError("The read operation timed out")
            return _JsonResponse()

        with mock.patch.object(N.urllib.request, "urlopen",
                               side_effect=fake_urlopen), \
                mock.patch.object(N.time, "sleep") as sleeper:
            got = N._http(N.JOB91_NOTICE, {"keyword": "南京"}, timeout=8)
        self.assertEqual(got, {"ok": True})
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], 8)
        sleeper.assert_called_once_with(0.4)

    def test_http_reports_timeout_after_retry_exhausted(self):
        calls = []

        def fake_urlopen(req, timeout=12):
            calls.append(req.full_url)
            raise TimeoutError("The read operation timed out")

        with mock.patch.object(N.urllib.request, "urlopen",
                               side_effect=fake_urlopen), \
                mock.patch.object(N.time, "sleep"):
            with self.assertRaises(TimeoutError):
                N._http(N.JOB91_NOTICE)
        self.assertEqual(len(calls), 2)

    def test_http_does_not_retry_client_error(self):
        calls = []

        def fake_urlopen(req, timeout=12):
            calls.append(req.full_url)
            raise urllib.error.HTTPError(
                req.full_url, 404, "not found", {}, None)

        with mock.patch.object(N.urllib.request, "urlopen",
                               side_effect=fake_urlopen), \
                mock.patch.object(N.time, "sleep") as sleeper:
            with self.assertRaises(urllib.error.HTTPError):
                N._http(N.JOB91_NOTICE)
        self.assertEqual(len(calls), 1)
        sleeper.assert_not_called()

    def test_parallel_queries_translates_timeout_error(self):
        def fetch_one(_q):
            raise TimeoutError("The read operation timed out")

        results, errors = N._parallel_queries(["南京"], fetch_one)
        self.assertEqual(results, [None])
        self.assertEqual(errors, ["查询「南京」失败：请求超时（已自动重试仍失败）"])


if __name__ == "__main__":
    unittest.main()
