from uuid import uuid4

import pytest

from ent_tools import field_feedback, repository
import fair_bridge


@pytest.fixture
def feedback_db(tmp_path):
    db = tmp_path / "feedback.db"
    with repository.connect(db) as con:
        con.execute("CREATE TABLE company_jobs (name TEXT PRIMARY KEY)")
        con.execute("INSERT INTO company_jobs VALUES (?)", ("测试企业",))
    return db


def _form(**changes):
    data = {
        "submission_id": str(uuid4()), "company": "测试企业", "job": "数据分析师",
        "city": "武汉", "batch": "2027 届秋招", "amount_min": "10000",
        "amount_max": "13000", "pay_period": "month", "tax": "before",
        "pay_scope": "base", "event_date": "2026-12-02", "note": "供内部审核",
    }
    return {**data, **changes}


def test_pending_and_rejected_are_private_and_retries_are_idempotent(feedback_db):
    form = _form()
    original = field_feedback.submit(form, feedback_db)
    assert original == field_feedback.submit(form, feedback_db)
    rejected = field_feedback.submit(_form(city="上海"), feedback_db)
    assert len(field_feedback.pending(feedback_db)) == 2
    assert field_feedback.published(feedback_db) == []

    field_feedback.review(original["id"], True, feedback_db)
    field_feedback.review(rejected["id"], False, feedback_db)
    public = field_feedback.published(feedback_db)
    assert [row["id"] for row in public] == [original["id"]]
    assert public[0]["city"] == "武汉"
    assert "note" not in public[0]
    assert field_feedback.pending(feedback_db) == []
    with pytest.raises(ValueError, match="已审核"):
        field_feedback.review(original["id"], False, feedback_db)


def test_salary_submission_validates_range_and_company(feedback_db):
    with pytest.raises(ValueError, match="上限"):
        field_feedback.submit(_form(amount_max="9999"), feedback_db)
    with pytest.raises(ValueError, match="企业档案"):
        field_feedback.submit(_form(company="未收录企业"), feedback_db)


def test_salary_gap_is_based_on_target_job():
    company = {
        "name": "测试企业",
        "jobs": [{"title": "数据分析师", "salary": "面议"},
                 {"title": "软件工程师", "salary": "12K"}],
    }
    target = {"state": "hit", "matched_jobs": ["数据分析师"]}
    other = {"state": "hit", "matched_jobs": ["软件工程师"]}
    assert "薪资" in {g["kind"] for g in fair_bridge.dynamic_gaps(company, target, None)}
    assert "薪资" not in {g["kind"] for g in fair_bridge.dynamic_gaps(company, other, None)}
