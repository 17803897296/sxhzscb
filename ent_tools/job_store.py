"""岗位数据库接入点。

历史：这里原来只有接口 + NullJobStore（lookup 永远未命中、save 空操作），
所以「先查库再联网」的链条虽然接上了，但库里从来没有数据。

现在：默认挂 SqliteJobStore，读 repository.LIVE_DB（默认 ent_tools/data/
careersafari.db，可用 FAIR_DB / FAIR_DATA_DIR 换到演示隔离目录）。

写入不再整条覆盖：统一走 company_store.save（读-合并-写），与夜批采集共用
同一套规则——旧岗位不被抹掉，跨城同名岗分开保留。

仍可替换：
    job_store.set_store(MyJobStore())     # 换 Postgres / 现有服务

链条只依赖两个方法：
- lookup(company) -> dict | None  命中返回企业岗位记录，未命中返回 None
- save(company, item) -> None     把在线搜索结果写回数据库
"""
from __future__ import annotations

import json
import os
import threading

import company_store
import repository

DB_PATH = repository.LIVE_DB


class JobStore:
    """岗位数据库接口。"""

    def lookup(self, company: str):
        raise NotImplementedError

    def save(self, company: str, item: dict):
        raise NotImplementedError


class NullJobStore(JobStore):
    """占位实现：不读、不写，所有请求都回退到在线搜索。"""

    def lookup(self, company):
        return None

    def save(self, company, item):
        return None


class SqliteJobStore(JobStore):
    """真实实现：company_jobs 表，name 为主键，item_json 存整条企业记录。"""

    def __init__(self, path: str = DB_PATH):
        self.path = path
        self.lock = threading.Lock()

    def lookup(self, company: str):
        if not company or not os.path.isfile(self.path):
            return None
        try:
            row = repository.one(
                self.path, "SELECT item_json FROM company_jobs WHERE name=?", (company,))
            return json.loads(row["item_json"]) if row else None
        except (ValueError, TypeError):
            return None

    def save(self, company: str, item: dict):
        if not company or not item:
            return None
        # 串行化同进程写入；跨进程由 company_store 的 BEGIN IMMEDIATE 兜底。
        # 失败向上抛：调用方必须能区分「写成功」和「只是没报错」。
        with self.lock:
            company_store.save(self.path, company, item)
        return None


_STORE = None


def get_store() -> JobStore:
    global _STORE
    if _STORE is None:
        _STORE = SqliteJobStore()
    return _STORE


def set_store(store: JobStore):
    """给组员/测试替换数据库实现用。"""
    global _STORE
    _STORE = store
    return _STORE
