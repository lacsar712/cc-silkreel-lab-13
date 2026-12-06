#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sr13 三肢跨表联查 + 双写对账脚本（走 HTTP，只读）。

拉取 /api/tags/reconcile 与 /api/gate/shipment，核：
  1) 正式废签三肢（废签状态/小籰外挂键/审计边）有无缺肢漂移；
  2) 影子废签是否已升正；
  3) 出厂灯是否还把废签当绿。
退出码非 0 即存在漂移或假绿。
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request


def _req(url: str, token: str | None = None):
    req = urllib.request.Request(url, method="GET")
    if token:
        req.add_header("X-Silkreel-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or "{}")


def _post(url: str, body: dict, token: str):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("X-Silkreel-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or "{}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:14012")
    ap.add_argument("--user", default="dispatcher")
    ap.add_argument("--password", default="silkreel")
    args = ap.parse_args()

    st, payload = _post(f"{args.base}/api/login",
                        {"username": args.user, "password": args.password}, token="")
    if st != 200:
        print("登录失败", st, payload)
        return 2
    token = payload["token"]

    _, recon = _req(f"{args.base}/api/tags/reconcile", token)
    _, ship = _req(f"{args.base}/api/gate/shipment", token)
    false_green = [l for l in ship.get("lights", []) if l["tag_key"] and l["ship_green"]
                   and any("作废" in r for r in l.get("reasons", []))]

    report = {
        "balanced": recon.get("balanced"),
        "drift_count": len(recon.get("drift", [])),
        "drift": recon.get("drift", []),
        "false_green_count": len(false_green),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = report["balanced"] and not false_green
    print("RECONCILE_RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
