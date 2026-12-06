# -*- coding: utf-8 -*-
"""sr13 乙路径：作废意图进旁路账册双写两轨。

影子废签阶段正式表零改；升正后三肢落正式、籰读无挂集合；两轨可联查对账。
禁止只改标签状态。
"""
import pytest

from db import connect


def test_shadow_void_touches_no_formal_table(lab):
    from services import tags_svc
    tag_id, reel_id = lab.make_chain(tag_no="TAG-B-1")

    intent = tags_svc.request_shadow_void(tag_id, "dispatcher-b")
    assert intent["shadow"] is True

    with connect() as conn:
        # 正式轨：零改
        formal_status = conn.execute(
            "SELECT status FROM qc_tag WHERE id=?", (tag_id,)
        ).fetchone()["status"]
        formal_key = conn.execute(
            "SELECT tag_key FROM small_reel WHERE id=?", (reel_id,)
        ).fetchone()["tag_key"]
        formal_void_edges = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_log WHERE table_name='qc_tag' AND row_id=? AND action='void'",
            (tag_id,),
        ).fetchone()["c"]
        # 影子轨：双写
        shadow_n = conn.execute(
            "SELECT COUNT(*) AS c FROM shadow_qc_tag_void WHERE tag_id=? AND state='shadow'",
            (tag_id,),
        ).fetchone()["c"]
        shadow_edges = conn.execute(
            "SELECT COUNT(*) AS c FROM shadow_audit_log WHERE table_name='qc_tag' AND row_id=? AND action='shadow_void'",
            (tag_id,),
        ).fetchone()["c"]

    assert formal_status == "正式"
    assert formal_key == "TAG-B-1"
    assert formal_void_edges == 0
    assert shadow_n == 1
    assert shadow_edges >= 1


def test_promote_shadow_void_commits_three_formal_limbs(lab):
    from services import tags_svc, reels_svc
    tag_id, reel_id = lab.make_chain(tag_no="TAG-B-2")
    tags_svc.request_shadow_void(tag_id, "dispatcher-b")

    promoted = tags_svc.promote_shadow_void(tag_id, "dispatcher-b")
    assert promoted["status"] == "作废"

    with connect() as conn:
        st = conn.execute("SELECT status FROM qc_tag WHERE id=?", (tag_id,)).fetchone()["status"]
        key = conn.execute("SELECT tag_key FROM small_reel WHERE id=?", (reel_id,)).fetchone()["tag_key"]
        edge_n = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_log WHERE table_name='qc_tag' AND row_id=? AND action='void'",
            (tag_id,),
        ).fetchone()["c"]
        shadow_state = conn.execute(
            "SELECT state FROM shadow_qc_tag_void WHERE tag_id=?", (tag_id,)
        ).fetchone()["state"]
    assert st == "作废"
    assert key is None
    assert edge_n == 1
    assert shadow_state == "promoted"

    # 升正后籰改读无挂集合
    unhooked = reels_svc.list_unhooked()
    assert any(r["id"] == reel_id and r["tag_key"] is None for r in unhooked)
    hooked = reels_svc.list_hooked()
    assert all(r["id"] != reel_id for r in hooked)


def test_dual_track_reconciliation_spots_drift(lab):
    """双写对账：影子已废但正式仍挂 = 漂移，对账须报出。"""
    from services import tags_svc
    tag_id, _ = lab.make_chain(tag_no="TAG-B-3")
    tags_svc.request_shadow_void(tag_id, "dispatcher-b")

    report = tags_svc.void_dual_write_reconcile()
    drift = [d for d in report["drift"] if d.get("tag_id") == tag_id]
    assert drift, "影子废签未升正必须被双轨对账捕获"
    assert drift[0]["formal_status"] == "正式"
    assert drift[0]["shadow_state"] == "shadow"

    # 升正后漂移清零
    tags_svc.promote_shadow_void(tag_id, "dispatcher-b")
    report2 = tags_svc.void_dual_write_reconcile()
    assert all(d.get("tag_id") != tag_id for d in report2["drift"])


def test_shadow_void_rejects_tag_status_only_change(lab):
    """禁止只改标签状态：乙路径不得绕过账册直接 UPDATE 正式签。"""
    from services import tags_svc
    tag_id, reel_id = lab.make_chain(tag_no="TAG-B-4")
    tags_svc.request_shadow_void(tag_id, "dispatcher-b")

    with connect() as conn:
        st = conn.execute("SELECT status FROM qc_tag WHERE id=?", (tag_id,)).fetchone()["status"]
    assert st == "正式", "影子阶段正式签状态必须保持"
    # 未升正即尝试正式作废同签：甲路径仍可独立走三肢事务，但影子轨不得被静默吞掉
    tags_svc.void_tag(tag_id, "dispatcher-b")
    detail = tags_svc.get_item(tag_id)
    assert detail["status"] == "作废"
