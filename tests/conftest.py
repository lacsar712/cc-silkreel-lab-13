# -*- coding: utf-8 -*-
"""sr13 作废三肢测试共享夹具：每测一库、后端入路、模块全新导入。"""
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("SILKREEL_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(BACKEND.parents[0] / "frontend"))
    # 清掉以旧环境变量缓存的模块，保证 db.DB_PATH 按新临时目录重建
    for name in list(sys.modules):
        if name == "db" or name.startswith("services") or name in {"seed", "auth", "http_core", "main", "session_util", "policy"}:
            sys.modules.pop(name, None)
    import db  # noqa: E402,F401
    import seed  # noqa: E402
    from services import tags_svc, reels_svc, reel_gate  # noqa: E402,F401
    import http_core  # noqa: E402,F401  必须在临时 SILKREEL_DATA 之后导入

    class _Lab:
        def make_chain(self, tag_no="TAG-SR13-1", reel_no="REEL-SR13-1", tag_status="正式"):
            """造一条小籰+挂同一标签键的公检标签，返回 (tag_id, reel_id)。"""
            reel = reels_svc.create_item(
                {"reel_no": reel_no, "brush_no": "BRUS-SR13", "hank_m": 12.5, "status": "已完成"},
                "fixture",
            )
            tag = tags_svc.create_item(
                {"tag_no": tag_no, "reel_no": reel_no, "tag_code": tag_no, "status": tag_status},
                "fixture",
            )
            with db.connect() as conn:
                conn.execute(
                    "UPDATE small_reel SET tag_key=? WHERE id=?",
                    (tag_no, reel["id"]),
                )
                conn.commit()
            return tag["id"], reel["id"]

    seed.seed_data()
    return _Lab()
