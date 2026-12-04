"""薪酬现场反馈。提交待审，审核由能访问本地活库的项目组执行。"""

import argparse
from contextlib import contextmanager
from datetime import date
import json
import re
from uuid import UUID

try:
    from . import repository
except ImportError:
    import repository


DDL = """
CREATE TABLE IF NOT EXISTS fair_salary_feedback (
    id INTEGER PRIMARY KEY,
    submission_id TEXT NOT NULL UNIQUE,
    company TEXT NOT NULL,
    job TEXT NOT NULL,
    city TEXT NOT NULL,
    batch TEXT NOT NULL,
    amount_min INTEGER NOT NULL,
    amount_max INTEGER NOT NULL,
    pay_period TEXT NOT NULL,
    tax TEXT NOT NULL,
    pay_scope TEXT NOT NULL,
    event_date TEXT NOT NULL,
    note TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_fair_salary_feedback_status
    ON fair_salary_feedback(status, company, job);
"""
PUBLIC_FIELDS = ("id", "company", "job", "city", "batch", "amount_min", "amount_max",
                 "pay_period", "tax", "pay_scope", "event_date")


@contextmanager
def _connect(db=None):
    with repository.connect(db) as con:
        con.executescript(DDL)
        yield con


def _text(body, key, label, limit, required=True):
    raw = body.get(key, "")
    if not isinstance(raw, str):
        raise ValueError(f"{label}格式有误。")
    value = raw.strip()
    if required and not value:
        raise ValueError(f"请填写{label}。")
    if len(value) > limit:
        raise ValueError(f"{label}最多填写 {limit} 个字符。")
    return value


def _choice(body, key, label, choices):
    value = body.get(key)
    if value not in choices:
        raise ValueError(f"请选择{label}。")
    return value


def _amount(body, key):
    value = body.get(key)
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,8}", value):
        value = int(value)
    if type(value) is not int or not 0 < value <= 99_999_999:
        raise ValueError("请以元为单位填写正整数金额。")
    return value


def submit(body, db=None):
    if not isinstance(body, dict):
        raise ValueError("提交格式有误。")
    try:
        submission_id = str(UUID(body.get("submission_id", "")))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("提交编号无效，请重新打开表单。") from None
    company = _text(body, "company", "企业名称", 160)
    job = _text(body, "job", "岗位名称", 100)
    city = _text(body, "city", "工作城市", 40)
    batch = _text(body, "batch", "招聘批次", 48)
    amount_min, amount_max = _amount(body, "amount_min"), _amount(body, "amount_max")
    if amount_max < amount_min:
        raise ValueError("薪酬上限应大于或等于下限。")
    pay_period = _choice(body, "pay_period", "薪酬周期", ("month", "year"))
    tax = _choice(body, "tax", "税前税后口径", ("before", "after", "unknown"))
    pay_scope = _choice(body, "pay_scope", "金额包含的内容", ("base", "total", "unknown"))
    try:
        event_date = date.fromisoformat(_text(body, "event_date", "双选会日期", 10)).isoformat()
    except ValueError:
        raise ValueError("请选择有效的双选会日期。") from None
    note = _text(body, "note", "审核备注", 240, required=False)
    values = (company, job, city, batch, amount_min, amount_max, pay_period,
              tax, pay_scope, event_date, note)
    with _connect(db) as con:
        if not con.execute("SELECT 1 FROM company_jobs WHERE name=?", (company,)).fetchone():
            raise ValueError("企业档案不存在，请从该企业的报告进入。")
        con.execute(
            """INSERT INTO fair_salary_feedback
               (submission_id, company, job, city, batch, amount_min, amount_max,
                pay_period, tax, pay_scope, event_date, note)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(submission_id) DO NOTHING""", (submission_id, *values))
        row = con.execute(
            "SELECT * FROM fair_salary_feedback WHERE submission_id=?", (submission_id,)
        ).fetchone()
        if tuple(row[k] for k in (*PUBLIC_FIELDS[1:], "note")) != values:
            raise ValueError("这个提交编号已用于另一条记录，请重新打开表单。")
        return {"id": row["id"], "status": row["status"]}


def published(db=None):
    with _connect(db) as con:
        fields = ", ".join(PUBLIC_FIELDS)
        return [dict(row) for row in con.execute(
            f"SELECT {fields} FROM fair_salary_feedback WHERE status='approved' "
            "ORDER BY event_date DESC, id DESC")]


def pending(db=None):
    with _connect(db) as con:
        return [dict(row) for row in con.execute(
            "SELECT * FROM fair_salary_feedback WHERE status='pending' ORDER BY id")]


def review(record_id, approved, db=None):
    status = "approved" if approved else "rejected"
    with _connect(db) as con:
        cursor = con.execute(
            """UPDATE fair_salary_feedback SET status=?, reviewed_at=CURRENT_TIMESTAMP
               WHERE id=? AND status='pending'""", (status, record_id))
        if cursor.rowcount != 1:
            raise ValueError("这条记录不存在或已审核。")
    return {"id": record_id, "status": status}


def main():
    parser = argparse.ArgumentParser(description="审核双选会现场薪酬反馈")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="查看待审核记录")
    for action in ("approve", "reject"):
        commands.add_parser(action).add_argument("id", type=int)
    args = parser.parse_args()
    try:
        result = pending() if args.command == "list" else review(args.id, args.command == "approve")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
