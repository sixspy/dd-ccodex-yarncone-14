"""并发双请求脚本（yarncone-14）：两人各写一头，验证争用硬闸。

场景：上筒计数器 12400 m、下筒 12380 m，差额 20 m。
两个并发请求分别只打上筒、只打下筒，正确口径（甲写法）下：
- 两个单头请求都不得成功（硬闸拒绝，禁止拆成两笔各写一头）；
- 正式米数对保持零增，不会结对通过；
- 随后同一笔提交对齐的两头，才允许原子升正。

用法：
  python -I race_yc_f14_meter_pair.py --base http://127.0.0.1:13611
脚本只用标准库，默认登录 yarn01/yarn01。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
import urllib.error
import urllib.request

UPPER_METERS = 12400.0
LOWER_METERS = 12380.0
RACE_LOT_CODE = "YC-2604-07"


def main() -> int:
    parser = argparse.ArgumentParser(description="yarncone-14 上下筒米数争用脚本")
    parser.add_argument("--base", default="http://127.0.0.1:13611")
    parser.add_argument("--user", default="yarn01")
    parser.add_argument("--password", default="yarn01")
    args = parser.parse_args()

    import http.cookiejar

    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(method: str, path: str, payload: dict | None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            args.base.rstrip("/") + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with opener.open(req, timeout=15) as resp:
                body = resp.read().decode("utf-8")
                return resp.status, json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                detail = json.loads(raw)
            except json.JSONDecodeError:
                detail = {"raw": raw}
            return exc.code, detail

    status, body = call(
        "POST", "/api/auth/login",
        {"username": args.user, "password": args.password},
    )
    if status != 200:
        print(f"[FATAL] 登录失败 {status}: {body}")
        return 2
    print(f"[LOGIN] {args.user} 登录成功")

    # 定位目标批。
    status, body = call("GET", "/api/cones", None)
    lot = next((item for item in body["items"] if item["lot_code"] == RACE_LOT_CODE), None)
    if lot is None:
        print(f"[FATAL] 找不到争用夹具批 {RACE_LOT_CODE}")
        return 2
    lot_id = lot["id"]
    print(f"[FIXTURE] 目标批 {RACE_LOT_CODE} id={lot_id}")

    # 并发双请求：一条只打上筒，一条只打下筒。
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fut_upper = pool.submit(
            call, "POST", f"/api/cones/{lot_id}/meters/upper",
            {"upper_meters": UPPER_METERS},
        )
        fut_lower = pool.submit(
            call, "POST", f"/api/cones/{lot_id}/meters/lower",
            {"lower_meters": LOWER_METERS},
        )
        up_status, up_body = fut_upper.result()
        low_status, low_body = fut_lower.result()

    print(f"[RACE] 单头上筒响应 {up_status}: {up_body.get('detail')}")
    print(f"[RACE] 单头下筒响应 {low_status}: {low_body.get('detail')}")

    # 正式米数对应零增。
    status, body = call("GET", f"/api/cones/{lot_id}", None)
    official = body["lot"]
    print(
        f"[CHECK] 正式米数对 upper={official['upper_meters']} "
        f"lower={official['lower_meters']} txn={official['meters_txn_id']} "
        f"aligned={body['lot'].get('meters_aligned')}"
    )

    split_blocked = up_status != 200 and low_status != 200
    official_untouched = (
        official["upper_meters"] is None
        and official["lower_meters"] is None
        and official["meters_txn_id"] is None
    )

    # 对照：同一笔提交对齐的两头应当成功（甲写法正向路径）。
    aligned_status, aligned_body = call(
        "POST", f"/api/cones/{lot_id}/meters",
        {"upper_meters": UPPER_METERS, "lower_meters": UPPER_METERS, "bobbin_aligned": True},
    )
    print(f"[ALIGNED] 同笔对齐提交响应 {aligned_status}: {aligned_body}")

    ok = split_blocked and official_untouched and aligned_status == 200
    if ok:
        print("[PASS] 争用硬闸生效：单头双请求均被拒，正式账零增，同笔对齐才升正。")
        return 0
    print("[FAIL] 争用防护未达标：存在单头写入成功或正式账被改写。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
