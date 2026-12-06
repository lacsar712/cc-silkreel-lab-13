# -*- coding: utf-8 -*-
"""sr13 争用与假红：同签双废只一路；废签不得被出厂灯当绿；三红跨 tags/reels/gate。"""
import threading

import pytest

from db import connect


def _make_inconsistent_void(lab, tag_no="TAG-C-1", reel_no="REEL-C-1"):
    """手工构造半修态：标签已废、小籰外挂键仍挂、无审计边。"""
    tag_id, reel_id = lab.make_chain(tag_no=tag_no, reel_no=reel_no)
    with connect() as conn:
        conn.execute("UPDATE qc_tag SET status='作废' WHERE id=?", (tag_id,))
        conn.commit()
    return tag_id, reel_id


def test_red_one_tag_voided_but_reel_key_remains(lab):
    """红1（tags_svc）：标签已废而籰键仍在，体检必须报红，列表不得当正常签。"""
    from services import tags_svc
    tag_id, reel_id = _make_inconsistent_void(lab)

    detail = tags_svc.get_item(tag_id)
    diag = detail.get("void_diagnosis") or {}
    assert diag.get("voided") is True
    missing = diag.get("missing_limbs") or []
    assert "reel_tag_key" in missing, "废签仍挂籰键必须判为缺肢"
    assert "audit_edge" in missing, "无审计边必须判为缺肢"
    assert diag.get("reject_reason"), "详情必须写明缺肢拒因"

    # 出厂视图里该签必须被摘除
    assert all(r["id"] != tag_id for r in tags_svc.list_items())


def test_red_two_shipment_light_treats_voided_as_red(lab):
    """红2（reels_svc + reel_gate）：废签挂键的小籰不得给可出厂绿灯。"""
    from services import reel_gate, reels_svc
    tag_id, reel_id = _make_inconsistent_void(lab)

    lights = reel_gate.shipment_lights()
    mine = [l for l in lights if l["reel_id"] == reel_id]
    assert mine, "出厂灯必须覆盖该小籰"
    assert mine[0]["ship_green"] is False
    assert mine[0]["reasons"], "红灯须带判因"

    # reels_svc 无挂集合：挂着废键的籰不能算可出厂
    ready = reels_svc.list_ship_ready()
    assert all(r["id"] != reel_id for r in ready)


def test_red_three_half_fix_key_clear_without_audit_still_red(lab):
    """红3：半修——清了键但不写审计边，第三红仍在，禁止单点救齐三红。"""
    from services import tags_svc, reel_gate
    tag_id, reel_id = _make_inconsistent_void(lab)
    with connect() as conn:
        conn.execute("UPDATE small_reel SET tag_key=NULL WHERE id=?", (reel_id,))
        conn.commit()

    detail = tags_svc.get_item(tag_id)
    diag = detail.get("void_diagnosis") or {}
    missing = diag.get("missing_limbs") or []
    assert "reel_tag_key" not in missing
    assert "audit_edge" in missing, "缺审计边时第三红必须仍亮"
    assert diag.get("reject_reason")

    lights = reel_gate.shipment_lights()
    mine = [l for l in reel_gate.shipment_lights() if l["reel_id"] == reel_id]
    assert mine[0]["ship_green"] is False


def test_concurrent_double_void_only_one_wins(lab):
    """争用：同签并发双作废，恰好一路成功，废签与审计边各只有一份。"""
    from services import tags_svc
    tag_id, _ = lab.make_chain(tag_no="TAG-C-CONC", reel_no="REEL-C-CONC")

    results: list[dict] = []
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def worker(actor):
        try:
            barrier.wait()
            out = tags_svc.void_tag(tag_id, actor)
            results.append(out)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    t1 = threading.Thread(target=worker, args=("dispatcher-1",))
    t2 = threading.Thread(target=worker, args=("dispatcher-2",))
    t1.start(); t2.start()
    t1.join(timeout=30); t2.join(timeout=30)

    assert len(results) == 1, f"只允许一路成功，实际成功 {len(results)} 路"
    assert len(errors) == 1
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


def test_http_void_three_surfaces_share_fate(lab):
    """HTTP 面：列表、详情、队列三面对废；缺肢作废正式零增并回 400。"""
    from http_core import handle
    from auth import login
    from db import connect as db_connect

    # 先造半修态（标签已废、籰键仍挂、无审计边）：出厂灯必须红
    tag_id, reel_id = _make_inconsistent_void(lab, tag_no="TAG-C-HTTP", reel_no="REEL-C-HTTP")
    token = login("dispatcher", "silkreel")
    headers = {"X-Silkreel-Token": token}
    import json

    st, body, *_ = handle("GET", "/api/gate/shipment", None, {}, headers)
    lights = json.loads(body.decode("utf-8"))["lights"]
    mine = [l for l in lights if l["reel_id"] == reel_id]
    assert mine and mine[0]["ship_green"] is False

    # 半修态再点作废：标签已是作废态，双作废只一路 -> 400 且不新增任何边
    st, body, *_ = handle("POST", f"/api/tags/{tag_id}/void", {}, {}, headers)
    assert st == 400
    with db_connect() as conn:
        edge_n = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_log WHERE table_name='qc_tag' AND row_id=? AND action='void'",
            (tag_id,),
        ).fetchone()["c"]
    assert edge_n == 0

    # 修复为正常签后走正规作废：三肢同事务成功
    with db_connect() as conn:
        conn.execute("UPDATE qc_tag SET status='正式' WHERE id=?", (tag_id,))
        conn.commit()
    st, body, *_ = handle("POST", f"/api/tags/{tag_id}/void", {}, {}, headers)
    assert st == 200
    payload = json.loads(body.decode("utf-8"))
    assert payload["item"]["status"] == "作废"

    # 列表面：废签被摘
    st, body, *_ = handle("GET", "/api/tags", None, {}, headers)
    items = json.loads(body.decode("utf-8"))["items"]
    assert all(r["id"] != tag_id for r in items)

    # 详情面：带三肢体检
    st, body, *_ = handle("GET", f"/api/tags/{tag_id}/detail", None, {}, headers)
    detail = json.loads(body.decode("utf-8"))["item"]
    assert detail["void_diagnosis"]["voided"] is True

    # 队列面：三肢齐套后该籰不再红
    st, body, *_ = handle("GET", "/api/gate/shipment", None, {}, headers)
    lights = json.loads(body.decode("utf-8"))["lights"]
    mine = [l for l in lights if l["reel_id"] == reel_id]
    assert mine and mine[0]["ship_green"] is True

    # 重复作废：正式零增、400、审计边仍只有一条
    st, body, *_ = handle("POST", f"/api/tags/{tag_id}/void", {}, {}, headers)
    assert st == 400
    with db_connect() as conn:
        edge_n = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_log WHERE table_name='qc_tag' AND row_id=? AND action='void'",
            (tag_id,),
        ).fetchone()["c"]
    assert edge_n == 1
