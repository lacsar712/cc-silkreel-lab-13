#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sr13 作废扇出并发双请求脚本。

对同一张公检标签并发打两路 POST /api/tags/{id}/void，
断言：恰好一路 200，另一路 400；正式废签与 void 审计边各只一份。

用法（先启动后端，dispatcher 账号）：
  python scripts_sr13/void_fanout.py --base http://127.0.0.1:14012 \
      --user dispatcher --password silkreel --tag-id 1
不传 --tag-id 时脚本会自行造一条小籰+挂键标签再扇出。
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

# 独立脚本目录，避免与后端代码目录互污；sys.path 仅在需要直连造数时追加
HERE = Path(__file__).resolve().parent


def _req(method: str, url: str, token: str | None = None, body: dict | None = None):
    data = json.dumps(body or {}).encode("utf-8")
    req = urllib.request.Request(url, data=data if method == "POST" else None, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Silkreel-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or "{}")


def login(base: str, user: str, password: str) -> str:
    st, payload = _req("POST", f"{base}/api/login", body={"username": user, "password": password})
    if st != 200:
        raise SystemExit(f"登录失败: {st} {payload}")
    return payload["token"]


def ensure_tag(base: str, token: str) -> int:
    reel_no = "REEL-FANOUT-1"
    tag_no = "TAG-FANOUT-1"
    _req("POST", f"{base}/api/reels", token,
         {"reel_no": reel_no, "brush_no": "BRUS-FANOUT", "hank_m": 9.9, "status": "已完成",
          "tag_key": tag_no})
    st, payload = _req("POST", f"{base}/api/tags", token,
                       {"tag_no": tag_no, "reel_no": reel_no, "tag_code": tag_no, "status": "正式"})
    if st != 200:
        raise SystemExit(f"造标签失败: {st} {payload}")
    return payload["item"]["id"]


def fanout(base: str, token: str, tag_id: int) -> dict:
    url = f"{base}/api/tags/{tag_id}/void"
    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        outs = list(pool.map(lambda _: _req("POST", url, token, {}), range(2)))
    statuses = sorted(st for st, _ in outs)
    return {"tag_id": tag_id, "statuses": statuses, "bodies": [b for _, b in outs]}


def verify(base: str, token: str, tag_id: int) -> dict:
    _, detail = _req("GET", f"{base}/api/tags/{tag_id}/detail", token)
    _, lights = _req("GET", f"{base}/api/gate/shipment", token)
    diag = detail.get("item", {}).get("void_diagnosis", {})
    return {
        "voided": diag.get("voided"),
        "missing_limbs": diag.get("missing_limbs"),
        "reject_reason": diag.get("reject_reason"),
        "red_lights": [l for l in lights.get("lights", []) if not l["ship_green"]],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:14012")
    ap.add_argument("--user", default="dispatcher")
    ap.add_argument("--password", default="silkreel")
    ap.add_argument("--tag-id", type=int, default=0)
    args = ap.parse_args()

    token = login(args.base, args.user, args.password)
    tag_id = args.tag_id or ensure_tag(args.base, token)
    report = fanout(args.base, token, tag_id)
    print(json.dumps(report, ensure_ascii=False, indent=2))

    ok = report["statuses"] == [200, 400]
    check = verify(args.base, token, tag_id)
    print(json.dumps(check, ensure_ascii=False, indent=2))
    ok = ok and check["voided"] is True and not check["missing_limbs"]
    print("FANOUT_RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
