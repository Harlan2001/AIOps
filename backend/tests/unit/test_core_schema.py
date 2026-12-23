"""仅使用临时库验证阶段建表和跨范围约束。"""
import sqlite3

import pytest

from ai_ops.ops.core_schema import TABLES, offline_build, statements


def test_staged_schema_and_scope(tmp_path):
    path = tmp_path / "core.db"
    offline_build(path, 1)
    with sqlite3.connect(path) as db:
        assert len(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()) == 5
    offline_build(path)
    offline_build(path)
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        names = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        assert {row[0] for row in names} == {"aiops_" + key for key in TABLES}
        db.execute("INSERT INTO aiops_user(provider,subject_id,display_name) VALUES ('dev','a','A')")
        db.execute("INSERT INTO aiops_platform(code,adapter) VALUES ('a','a'),('b','b')")
        db.execute("INSERT INTO aiops_environment(platform_id,code) VALUES (1,'test')")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO aiops_user_platform(user_id,platform_id,environment_id,role_code)"
                       " VALUES (1,2,1,'ops')")
        db.execute("INSERT INTO aiops_conversation(owner_id,platform_id,environment_id,mode,title)"
                   " VALUES (1,1,1,'rule','A'), (1,1,1,'rule','B')")
        sql = ("INSERT INTO aiops_diagnosis_task(conversation_id,initiator_id,request_key,"
               "question,status) VALUES (1,1,'k','q','open')")
        db.execute(sql)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO aiops_message(conversation_id,seq_no,task_id,role_code,"
                       "body,request_key) VALUES (2,1,1,'user','q','k')")
    db.close()


def test_mysql_ddl_only_manages_planned_tables():
    assert len(list(statements(1))) == 5
    assert len(list(statements())) == 12
    for sql in statements():
        assert sql.startswith("CREATE TABLE IF NOT EXISTS aiops_")
        assert "error_record" not in sql and ";" not in sql and "ENGINE=InnoDB" in sql


def test_demo_repeat_does_not_duplicate_or_grant(tmp_path):
    path = tmp_path / "demo.db"
    offline_build(path, demo=True)
    offline_build(path, demo=True)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM aiops_diagnosis_result").fetchone() == (2,)
        assert db.execute("SELECT count(*) FROM aiops_message").fetchone() == (4,)
        assert db.execute("SELECT DISTINCT status FROM aiops_user_platform").fetchall() == [
            ("disabled",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    db.close()
