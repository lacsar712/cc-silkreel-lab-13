# -*- coding: utf-8 -*-
"""联读门闩 · 缫丝茧检台。"""
from __future__ import annotations
from typing import Any
from db import connect


def void_audit_edges(limit: int = 200) -> list[dict[str, Any]]:
    """进度附页：可核对的作废审计边（正式轨 void + 影子轨 shadow_void）。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, table_name, row_id, action, detail, actor, created_at "
            "FROM audit_log WHERE table_name='qc_tag' AND action='void' "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        shadows = conn.execute(
            "SELECT id, table_name, row_id, action, detail, actor, created_at "
            "FROM shadow_audit_log WHERE table_name='qc_tag' AND action='shadow_void' "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out = [dict(r) for r in rows]
    out.extend({**dict(r), "track": "shadow"} for r in shadows)
    return out


def shipment_lights(limit: int = 500) -> list[dict[str, Any]]:
    """出厂灯：逐小籰判定可出厂绿/红。

    红判因：
      - 小籰自身失败档；
      - 外挂 tag_key 指向的公检标签已作废（假绿）；
      - 挂着标签键却查无对应签（悬空键）。
    """
    with connect() as conn:
        reels = conn.execute("SELECT * FROM small_reel ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        tags = conn.execute("SELECT id, tag_no, status FROM qc_tag").fetchall()
        edges = conn.execute(
            "SELECT row_id FROM audit_log WHERE table_name='qc_tag' AND action='void'"
        ).fetchall()
    tag_by_no = {t["tag_no"]: dict(t) for t in tags}
    edge_ids = {e["row_id"] for e in edges}
    # 缺肢废签：已作废但没有审计边（半修态），全局红灯，禁止单点救齐三红
    limb_broken_ids = {
        t["id"] for t in tags
        if dict(t).get("status") == "作废" and t["id"] not in edge_ids
    }
    lights: list[dict[str, Any]] = []
    for r in reels:
        reel = dict(r)
        reasons: list[str] = []
        if reel.get("status") == "失败":
            reasons.append("小籰失败档禁止出厂")
        tag = tag_by_no.get(reel.get("tag_key")) if reel.get("tag_key") else None
        if reel.get("tag_key") and tag is None:
            reasons.append("外挂标签键悬空，查无公检标签")
        if tag is not None and tag.get("status") == "作废":
            reasons.append("外挂公检标签已作废，不得当可出厂绿")
        if tag is not None and tag["id"] in limb_broken_ids:
            reasons.append("废签缺审计边，三肢不完整")
        # 籰键已清但同批存在缺肢废签：第三红仍在，灯不得转绿
        if not reasons and limb_broken_ids:
            broken = [dict(t)["tag_no"] for t in tags if t["id"] in limb_broken_ids]
            reasons.append("在仓缺肢废签未补齐审计边：" + "、".join(broken))
        lights.append({
            "reel_id": reel["id"],
            "reel_no": reel["reel_no"],
            "tag_key": reel.get("tag_key"),
            "ship_green": not reasons,
            "reasons": reasons,
        })
    return lights


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
            "cocoons": conn.execute("SELECT * FROM cocoon_intake ORDER BY id DESC LIMIT 8").fetchall(),
            "cooks": conn.execute("SELECT * FROM cook_batch ORDER BY id DESC LIMIT 8").fetchall(),
            "brushings": conn.execute("SELECT * FROM brushing_desk ORDER BY id DESC LIMIT 8").fetchall(),
            "deniers": conn.execute("SELECT * FROM denier_test ORDER BY id DESC LIMIT 8").fetchall(),
            "drops": conn.execute("SELECT * FROM drop_end ORDER BY id DESC LIMIT 8").fetchall(),
            "splices": conn.execute("SELECT * FROM splice_desk ORDER BY id DESC LIMIT 8").fetchall(),
            "reels": conn.execute("SELECT * FROM small_reel ORDER BY id DESC LIMIT 8").fetchall(),
            "tags": conn.execute("SELECT * FROM qc_tag ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "void_audit_edges": void_audit_edges(),
        "shipment_lights": shipment_lights(limit=8),
        "readiness": {
            "summary_zh": "联读齐套概览（作废三肢门闩已钉：废签/清籰键/审计边）",
            "checks": checks,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    # 出厂红灯进阻断队列：列表/详情/队列三面同废
    for light in snap["shipment_lights"]:
        if not light["ship_green"]:
            items.append({
                "kind": "出厂红",
                "ref": light["reel_no"],
                "text": "；".join(light["reasons"]),
            })
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '缫丝茧检台', "triage": t, "chain": '鲜茧点收 → 煮茧锅次 → 索绪台 → 纤度检定 → 切断落绪 → 捻接台 → 小籰成绞 → 公检标签', "rules": rules_bundle()}
