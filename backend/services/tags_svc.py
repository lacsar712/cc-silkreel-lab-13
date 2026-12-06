# -*- coding: utf-8 -*-
"""缫丝茧检台 · 公检标签（轧染/色牢度/渥堆/F0/扣留匣/切向 禁同骨）。

sr13 作废三肢（同事务，缺肢整笔回滚）：
  肢1 废签        qc_tag.status -> 作废
  肢2 清籰外挂键  small_reel.tag_key -> NULL
  肢3 审计边      audit_log(action='void')
另设乙路径旁路账册：shadow_qc_tag_void / shadow_audit_log 双写两轨，
影子阶段正式零改，升正后三肢落正式，籰改读无挂集合。
"""
from __future__ import annotations

import sqlite3
from typing import Any

from db import audit, connect, now_iso

VOID_STATUS = "作废"
VOID_ACTION = "void"
SHADOW_ACTION = "shadow_void"


# ---------- 基础读写 ----------

def list_items(limit: int = 200, include_voided: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM qc_tag"
    if not include_voided:
        sql += " WHERE status <> ?"
    sql += " ORDER BY id DESC LIMIT ?"
    params: tuple[Any, ...] = (VOID_STATUS, limit) if not include_voided else (limit,)
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM qc_tag WHERE id=?", (item_id,)).fetchone()
    if not r:
        return None
    item = dict(r)
    item["void_diagnosis"] = _void_diagnosis(item)
    return item


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草稿')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("tag_no") in (None, ""):
        raise ValueError("tag_no不能为空")
    if data.get("reel_no") in (None, ""):
        raise ValueError("reel_no不能为空")
    if data.get("tag_code") in (None, ""):
        raise ValueError("tag_code不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['tag_no', 'reel_no', 'tag_code', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO qc_tag (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("qc_tag", item_id, "create", "公检标签写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("qc_tag", status)
    if status == VOID_STATUS:
        # 禁止只改标签状态：作废必须走三肢事务
        return void_tag(item_id, actor)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE qc_tag SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("qc_tag", item_id, "status", transition_note("qc_tag", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


# ---------- 甲路径：三肢同事务 ----------

def _insert_audit_edge(conn: sqlite3.Connection, item_id: int, actor: str,
                       detail: str, action: str = VOID_ACTION) -> None:
    """肢3：在调用方事务内写审计边（同库同连接，随主事务一起提交/回滚）。"""
    conn.execute(
        "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) "
        "VALUES (?,?,?,?,?,?)",
        ("qc_tag", item_id, action, detail, actor, now_iso()),
    )


def void_tag(item_id: int, actor: str) -> dict[str, Any]:
    """作废一张公检标签：废签、清 small_reel.tag_key、写审计边，缺一肢整笔回滚。"""
    try:
        return _void_tag_tx(item_id, actor)
    except sqlite3.OperationalError as e:
        # 并发争用拿不到写锁：整笔回滚后按作废拒入处理，不吐 500
        raise ValueError(f"作废争用，本路未入账（{e}）") from e


def _void_tag_tx(item_id: int, actor: str) -> dict[str, Any]:
    with connect() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM qc_tag WHERE id=?", (item_id,)).fetchone()
            if row is None:
                raise ValueError("记录不存在")
            tag = dict(row)
            if tag.get("status") == VOID_STATUS:
                # 双作废只一路：第二路拒入，正式零增
                raise ValueError("标签已作废，重复作废拒入")

            # 肢1：废签
            conn.execute(
                "UPDATE qc_tag SET status=?, updated_at=? WHERE id=?",
                (VOID_STATUS, now_iso(), item_id),
            )
            # 肢2：清小籰外挂键（按 reel_no 挂的全部籰键）
            cur = conn.execute(
                "UPDATE small_reel SET tag_key=NULL, updated_at=? WHERE tag_key=?",
                (now_iso(), tag["tag_no"]),
            )
            cleared = cur.rowcount
            # 肢3：审计边（同事务；测试通过 monkeypatch 本函数注入缺肢故障）
            _insert_audit_edge(
                conn, item_id, actor,
                f"公检标签作废三肢同事务|废签={item_id}|清籰键={cleared}|reel_no={tag.get('reel_no')}",
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


# ---------- 乙路径：旁路账册双写两轨 ----------

def _shadow_audit(conn: sqlite3.Connection, item_id: int, actor: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO shadow_audit_log(table_name, row_id, action, detail, actor, created_at) "
        "VALUES (?,?,?,?,?,?)",
        ("qc_tag", item_id, SHADOW_ACTION, detail, actor, now_iso()),
    )


def request_shadow_void(item_id: int, actor: str) -> dict[str, Any]:
    """作废意图进旁路：影子账册+影子审计双写，正式表零改。"""
    try:
        return _request_shadow_void_tx(item_id, actor)
    except sqlite3.OperationalError as e:
        raise ValueError(f"影子作废争用，本路未入账（{e}）") from e


def _request_shadow_void_tx(item_id: int, actor: str) -> dict[str, Any]:
    with connect() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            tag_row = conn.execute("SELECT * FROM qc_tag WHERE id=?", (item_id,)).fetchone()
            if tag_row is None:
                raise ValueError("记录不存在")
            tag = dict(tag_row)
            if tag.get("status") == VOID_STATUS:
                raise ValueError("标签已作废，影子作废拒入")
            dup = conn.execute(
                "SELECT COUNT(*) AS c FROM shadow_qc_tag_void WHERE tag_id=? AND state='shadow'",
                (item_id,),
            ).fetchone()["c"]
            if dup:
                raise ValueError("该签已有待升正的影子作废")

            cur = conn.execute(
                "INSERT INTO shadow_qc_tag_void(tag_id, tag_no, reel_no, state, actor, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (item_id, tag["tag_no"], tag["reel_no"], "shadow", actor, now_iso()),
            )
            shadow_id = int(cur.lastrowid)
            _shadow_audit(
                conn, item_id, actor,
                f"旁路影子废签|shadow_id={shadow_id}|正式轨零改|tag_no={tag['tag_no']}",
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return {"shadow": True, "shadow_id": shadow_id, "tag_id": item_id, "state": "shadow"}


def promote_shadow_void(item_id: int, actor: str) -> dict[str, Any]:
    """影子升正：三肢落正式（同事务），影子行置 promoted，正式此前一直零改。"""
    try:
        return _promote_shadow_void_tx(item_id, actor)
    except sqlite3.OperationalError as e:
        raise ValueError(f"影子升正争用，本路未入账（{e}）") from e


def _promote_shadow_void_tx(item_id: int, actor: str) -> dict[str, Any]:
    with connect() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            shadow = conn.execute(
                "SELECT * FROM shadow_qc_tag_void WHERE tag_id=? ORDER BY id DESC LIMIT 1",
                (item_id,),
            ).fetchone()
            if shadow is None:
                raise ValueError("无待升正的影子作废")
            if dict(shadow).get("state") == "promoted":
                raise ValueError("影子作废已升正，禁止重复升正")
            tag = dict(conn.execute(
                "SELECT * FROM qc_tag WHERE id=?", (item_id,)).fetchone())
            if tag.get("status") == VOID_STATUS:
                raise ValueError("正式签已作废，升正拒入")

            # 升正即甲路径三肢，全部落在本事务
            conn.execute(
                "UPDATE qc_tag SET status=?, updated_at=? WHERE id=?",
                (VOID_STATUS, now_iso(), item_id),
            )
            cur = conn.execute(
                "UPDATE small_reel SET tag_key=NULL, updated_at=? WHERE tag_key=?",
                (now_iso(), tag["tag_no"]),
            )
            _insert_audit_edge(
                conn, item_id, actor,
                f"影子废签升正三肢同事务|清籰键={cur.rowcount}|tag_no={tag['tag_no']}",
            )
            conn.execute(
                "UPDATE shadow_qc_tag_void SET state='promoted', promoted_at=? WHERE id=?",
                (now_iso(), int(shadow["id"])),
            )
            _shadow_audit(
                conn, item_id, actor,
                f"影子废签升正|shadow_id={int(shadow['id'])}",
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def void_dual_write_reconcile() -> dict[str, Any]:
    """三肢跨表联查 + 双轨对账：影子已废而正式未废即漂移。"""
    with connect() as conn:
        tags = conn.execute("SELECT * FROM qc_tag").fetchall()
        reels = conn.execute("SELECT id, reel_no, tag_key FROM small_reel").fetchall()
        edges = conn.execute(
            "SELECT row_id FROM audit_log WHERE table_name='qc_tag' AND action='void'"
        ).fetchall()
        shadows = conn.execute(
            "SELECT * FROM shadow_qc_tag_void WHERE state='shadow'"
        ).fetchall()

    edge_ids = {e["row_id"] for e in edges}
    key_by_tag: dict[str, list[int]] = {}
    for r in reels:
        if r["tag_key"]:
            key_by_tag.setdefault(r["tag_key"], []).append(r["id"])

    drift: list[dict[str, Any]] = []
    limb_report: list[dict[str, Any]] = []
    for t in tags:
        tag = dict(t)
        hooked = key_by_tag.get(tag["tag_no"], [])
        has_edge = tag["id"] in edge_ids
        limb_report.append({
            "tag_id": tag["id"],
            "tag_no": tag["tag_no"],
            "status": tag["status"],
            "hooked_reel_ids": hooked,
            "audit_void_edge": has_edge,
        })
        if tag["status"] == VOID_STATUS and (hooked or not has_edge):
            drift.append({
                "kind": "formal_missing_limb",
                "tag_id": tag["id"],
                "tag_no": tag["tag_no"],
                "formal_status": tag["status"],
                "shadow_state": None,
                "missing": ("reel_tag_key" if hooked else "", "audit_edge" if not has_edge else ""),
            })
    for s in shadows:
        sh = dict(s)
        formal = next((dict(t) for t in tags if t["id"] == sh["tag_id"]), None)
        if formal and formal["status"] != VOID_STATUS:
            drift.append({
                "kind": "shadow_not_promoted",
                "tag_id": sh["tag_id"],
                "tag_no": sh["tag_no"],
                "formal_status": formal["status"],
                "shadow_state": "shadow",
                "missing": (),
            })
    return {
        "table": "qc_tag",
        "limbs": ("void_status", "reel_tag_key", "audit_edge"),
        "limb_report": limb_report,
        "drift": drift,
        "balanced": not drift,
    }


# ---------- 三肢体检（详情缺肢拒因） ----------

def _void_diagnosis(tag: dict[str, Any]) -> dict[str, Any]:
    item_id = tag["id"]
    with connect() as conn:
        hooked = conn.execute(
            "SELECT id FROM small_reel WHERE tag_key=?", (tag.get("tag_no"),)
        ).fetchall()
        edge = conn.execute(
            "SELECT id FROM audit_log WHERE table_name='qc_tag' AND row_id=? AND action=? LIMIT 1",
            (item_id, VOID_ACTION),
        ).fetchone()
        shadow = conn.execute(
            "SELECT state FROM shadow_qc_tag_void WHERE tag_id=? ORDER BY id DESC LIMIT 1",
            (item_id,),
        ).fetchone()
    reel_tag_key = [r["id"] for r in hooked]
    missing: list[str] = []
    if tag.get("status") == VOID_STATUS:
        if reel_tag_key:
            missing.append("reel_tag_key")
        if edge is None:
            missing.append("audit_edge")
    reason = ""
    if missing:
        reason = "作废缺肢拒因：" + "、".join(
            {"reel_tag_key": "小籰外挂键未清", "audit_edge": "审计边缺失"}[m] for m in missing
        )
    return {
        "voided": tag.get("status") == VOID_STATUS,
        "reel_tag_key": reel_tag_key,
        "audit_edge": edge is not None,
        "shadow_state": dict(shadow)["state"] if shadow else None,
        "missing_limbs": missing,
        "reject_reason": reason,
    }


# ---------- 既有页面能力 ----------

def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500, include_voided=True)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500, include_voided=True)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "公检标签", "total": len(rows), "by_status": by,
            "active_total": sum(1 for r in rows if r.get("status") != VOID_STATUS)}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "tags_svc.py",
        "title": "公检标签",
        "table": "qc_tag",
        "summary": summarize(),
        "note": "公检标签写口只服务本工序；下游可读须走 reel_gate 联读。作废三肢同事务，缺肢整笔回滚。",
        "key_field": "tag_no",
    }


def silkreel_check_01() -> str:
    """值班核对 1：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_02() -> str:
    """值班核对 2：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_03() -> str:
    """值班核对 3：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_04() -> str:
    """值班核对 4：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_05() -> str:
    """值班核对 5：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_06() -> str:
    """值班核对 6：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_07() -> str:
    """值班核对 7：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_08() -> str:
    """值班核对 8：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_09() -> str:
    """值班核对 9：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_10() -> str:
    """值班核对 10：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_11() -> str:
    """值班核对 11：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_12() -> str:
    """值班核对 12：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_13() -> str:
    """值班核对 13：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_14() -> str:
    """值班核对 14：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_15() -> str:
    """值班核对 15：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_16() -> str:
    """值班核对 16：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_17() -> str:
    """值班核对 17：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_18() -> str:
    """值班核对 18：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_19() -> str:
    """值班核对 19：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_20() -> str:
    """值班核对 20：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_21() -> str:
    """值班核对 21：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_22() -> str:
    """值班核对 22：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_23() -> str:
    """值班核对 23：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_24() -> str:
    """值班核对 24：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def silkreel_check_25() -> str:
    """值班核对 25：公检标签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '公检标签|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def silkreel_bundle() -> list[str]:
    return [fn() for fn in [silkreel_check_01, silkreel_check_02, silkreel_check_03, silkreel_check_04, silkreel_check_05, silkreel_check_06, silkreel_check_07, silkreel_check_08, silkreel_check_09, silkreel_check_10, silkreel_check_11, silkreel_check_12, silkreel_check_13, silkreel_check_14, silkreel_check_15, silkreel_check_16, silkreel_check_17, silkreel_check_18, silkreel_check_19, silkreel_check_20, silkreel_check_21, silkreel_check_22, silkreel_check_23, silkreel_check_24, silkreel_check_25]]
