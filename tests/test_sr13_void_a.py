# -*- coding: utf-8 -*-
"""sr13 甲路径：作废三肢必须同事务——废签、清 small_reel.tag_key、写 audit_log 边。

缺任一肢则整笔回滚，正式废签零增；同一签双作废只走一路。
"""
import pytest

from db import connect


def test_void_tag_three_limbs_atomic(lab):
    from services import tags_svc
    tag_id, reel_id = lab.make_chain()

    out = tags_svc.void_tag(tag_id, "dispatcher-a")

    # 肢1：正式废签
    assert out["status"] == "作废"
    with connect() as conn:
        st = conn.execute("SELECT status FROM qc_tag WHERE id=?", (tag_id,)).fetchone()["status"]
        assert st == "作废"
        # 肢2：小籰外挂键已清
        key = conn.execute("SELECT tag_key FROM small_reel WHERE id=?", (reel_id,)).fetchone()["tag_key"]
        assert key is None
        # 肢3：审计边可核对
        edges = conn.execute(
            "SELECT action, table_name, row_id FROM audit_log WHERE table_name='qc_tag' AND row_id=? ORDER BY id",
            (tag_id,),
        ).fetchall()
    assert any(e["action"] == "void" and e["row_id"] == tag_id for e in edges)


def test_missing_limb_rolls_back_whole_void(lab, monkeypatch):
    """审计肢注入失败：废签与清键必须一并回滚，正式零增。"""
    from services import tags_svc
    tag_id, reel_id = lab.make_chain()

    def _boom(*a, **k):
        raise RuntimeError("audit limb down")

    monkeypatch.setattr(tags_svc, "_insert_audit_edge", _boom)

    with pytest.raises(RuntimeError):
        tags_svc.void_tag(tag_id, "dispatcher-a")

    with connect() as conn:
        st = conn.execute("SELECT status FROM qc_tag WHERE id=?", (tag_id,)).fetchone()["status"]
        key = conn.execute("SELECT tag_key FROM small_reel WHERE id=?", (reel_id,)).fetchone()["tag_key"]
        void_edges = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_log WHERE table_name='qc_tag' AND row_id=? AND action='void'",
            (tag_id,),
        ).fetchone()["c"]
    # 三肢全无：标签仍正式、外挂键仍在、无废签审计边
    assert st == "正式"
    assert key == "TAG-SR13-1"
    assert void_edges == 0


def test_double_void_only_one_path(lab):
    """同签双作废：第二路拒入，正式废签只增一次、审计边只一条。"""
    from services import tags_svc
    tag_id, _ = lab.make_chain()

    first = tags_svc.void_tag(tag_id, "dispatcher-a")
    assert first["status"] == "作废"
    with pytest.raises(ValueError):
        tags_svc.void_tag(tag_id, "dispatcher-b")

    with connect() as conn:
        void_n = conn.execute(
            "SELECT COUNT(*) AS c FROM qc_tag WHERE id=? AND status='作废'", (tag_id,)
        ).fetchone()["c"]
        edge_n = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_log WHERE table_name='qc_tag' AND row_id=? AND action='void'",
            (tag_id,),
        ).fetchone()["c"]
    assert void_n == 1
    assert edge_n == 1


def test_list_strips_voided_detail_carries_reject_reason(lab):
    """列表摘废签；详情带缺肢拒因；进度附页可核审计边。"""
    from services import tags_svc, reel_gate
    tag_id, _ = lab.make_chain()
    tags_svc.void_tag(tag_id, "dispatcher-a")

    listing = tags_svc.list_items()
    assert all(r["id"] != tag_id for r in listing), "页面列表必须摘除废签"
    full = tags_svc.list_items(include_voided=True)
    assert any(r["id"] == tag_id for r in full)

    detail = tags_svc.get_item(tag_id)
    assert detail is not None
    diag = detail.get("void_diagnosis") or {}
    assert diag.get("voided") is True
    # 三肢齐套时拒因应为空
    assert not diag.get("reject_reason")

    snap = reel_gate.snapshot(ref="SR13-A")
    edges = snap.get("void_audit_edges") or []
    assert any(e.get("row_id") == tag_id and e.get("action") == "void" for e in edges)


def test_detail_reports_missing_limb_reason_before_void(lab):
    """未作废标签的详情应能给出三肢体检：当前挂键情况与一旦作废的缺肢拒因。"""
    from services import tags_svc
    tag_id, _ = lab.make_chain()
    detail = tags_svc.get_item(tag_id)
    diag = detail.get("void_diagnosis") or {}
    assert diag.get("voided") is False
    assert "reel_tag_key" in diag
