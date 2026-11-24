#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Fetch / verify the APMCM benchmark corpus described by benchmarks/apmcm/manifest.json.

纯标准库，无第三方依赖。设计约束：
  * 缺件是常态：单个条目失败不影响其它条目，整体始终 exit 0（除 manifest 本身不可用时 exit 2）。
  * 幂等：文件已存在且 sha256 与 manifest 一致则跳过；--force 强制重下。
  * 走代理：--proxy 优先，其次环境变量 HTTPS_PROXY / HTTP_PROXY（大小写都认）。
  * 条目失败写回 manifest 的 status / error 字段，成功写 fetched_at。

用法:
  python scripts/fetch_apmcm_corpus.py --check          # 只核对，不下载，不写 manifest
  python scripts/fetch_apmcm_corpus.py                  # 补齐 store=true 的缺件
  python scripts/fetch_apmcm_corpus.py --force          # 全部重下并校验
  python scripts/fetch_apmcm_corpus.py --include-remote # 连同题面 PDF / 整本手册一起下（不入库，仅本地核对）
  python scripts/fetch_apmcm_corpus.py --only award_pdf # 只处理某一 kind
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 APMCM-bench/1.0")
MANIFEST_REL = os.path.join("benchmarks", "apmcm", "manifest.json")


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def human(n) -> str:
    if n is None:
        return "-"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return str(n)


def build_opener(proxy: str | None):
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    # 未显式给 proxy 时，urllib 默认读取 HTTPS_PROXY / HTTP_PROXY
    return urllib.request.build_opener(*handlers)


def download(url: str, dest: str, opener, timeout: int, retries: int, log) -> tuple[bool, str]:
    """下载到 dest.part 后原子替换。返回 (ok, error)。"""
    last = ""
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            })
            with opener.open(req, timeout=timeout) as r:
                ctype = (r.headers.get("Content-Type") or "").lower()
                if "text/html" in ctype and not url.lower().endswith((".html", ".htm")):
                    raise ValueError("服务器返回 HTML 而非文件（Content-Type: %s），多半是网盘/登录页" % ctype)
                tmp = dest + ".part"
                os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
                n = 0
                with open(tmp, "wb") as f:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        n += len(chunk)
                os.replace(tmp, dest)
                return True, ""
        except (urllib.error.URLError, urllib.error.HTTPError, socket.timeout,
                ConnectionError, TimeoutError, ValueError, OSError) as e:
            last = "%s: %s" % (type(e).__name__, e)
            log("    重试 %d/%d 失败: %s" % (attempt, retries, last))
            time.sleep(min(2 * attempt, 6))
    return False, last


def entry_state(entry: dict, root: str) -> tuple[str, str]:
    """返回 (state, detail)。state ∈ ok / missing / mismatch / remote-only / no-url。"""
    path = entry.get("path") or ""
    full = os.path.join(root, path.replace("/", os.sep))
    if not entry.get("store", True):
        if os.path.isfile(full) and entry.get("sha256"):
            if sha256_of(full) == entry["sha256"]:
                return "ok", "remote-only 但已手工存在且 sha256 一致"
        return "remote-only", "按设计不入库（%s）" % (entry.get("kind") or "?")
    if not entry.get("url"):
        return "failed", entry.get("error") or "manifest 中无 url"
    if not os.path.isfile(full):
        return "failed", "文件不存在（reason: %s）" % (entry.get("error") or "从未下载")
    if entry.get("sha256"):
        got = sha256_of(full)
        if got != entry["sha256"]:
            return "failed", "sha256 不一致：期望 %s… 实际 %s…" % (entry["sha256"][:12], got[:12])
    if entry.get("bytes") is not None and os.path.getsize(full) != entry["bytes"]:
        return "failed", "字节数不一致：期望 %s 实际 %s" % (entry["bytes"], os.path.getsize(full))
    return "ok", "sha256/bytes 一致"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="APMCM 基准语料抓取/校验器（纯标准库）")
    ap.add_argument("--check", action="store_true", help="只核对状态，不下载、不写 manifest")
    ap.add_argument("--force", action="store_true", help="忽略已有文件，全部重下")
    ap.add_argument("--proxy", default=None, help="代理地址，如 http://127.0.0.1:12334（默认读 HTTPS_PROXY）")
    ap.add_argument("--include-remote", "--sources", dest="include_remote", action="store_true",
                    help="同时下载 store=false 的条目（题面 PDF、整本手册）")
    ap.add_argument("--only", default=None, help="只处理指定 kind，如 award_pdf / problem_attachment")
    ap.add_argument("--root", default=".", help="仓库根，默认当前目录")
    ap.add_argument("--timeout", type=int, default=90, help="单次请求超时秒数（默认 90）")
    ap.add_argument("--retries", type=int, default=3, help="单个条目最大尝试次数（默认 3）")
    ap.add_argument("--quiet", action="store_true", help="只打汇总表")
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    mpath = os.path.join(root, MANIFEST_REL)
    if not os.path.isfile(mpath):
        print("找不到 manifest：%s" % mpath, file=sys.stderr)
        return 2
    with open(mpath, encoding="utf-8") as f:
        manifest = json.load(f)
    entries = manifest.get("entries") or []

    def log(msg):
        if not args.quiet:
            print(msg, flush=True)

    opener = build_opener(args.proxy)
    proxy_used = args.proxy or os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") \
        or os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or "(直连)"
    log("manifest: %s" % mpath)
    log("条目 %d 个；代理：%s；模式：%s" % (
        len(entries), proxy_used, "check" if args.check else ("force" if args.force else "补齐缺件")))

    rows = []
    attempts = 0
    changed = False
    for e in entries:
        kind = e.get("kind") or "?"
        if args.only and kind != args.only:
            continue
        state, detail = entry_state(e, root)
        remote = not e.get("store", True)
        if args.check:
            rows.append((e.get("id"), kind, state, detail))
            continue
        need = False
        if state == "failed" and e.get("url"):
            need = True
        elif remote and args.include_remote and state == "remote-only":
            need = True
        if args.force and e.get("url"):
            need = True
        if not need:
            rows.append((e.get("id"), kind, state, detail))
            continue
        if not e.get("url"):
            rows.append((e.get("id"), kind, "failed", e.get("error") or "无可下载 url"))
            continue
        attempts += 1
        dest = os.path.join(root, e["path"].replace("/", os.sep))
        log("  ↓ %-42s %s" % (e.get("id"), e["path"]))
        ok, err = download(e["url"], dest, opener, args.timeout, args.retries, log)
        if ok:
            got = sha256_of(dest)
            nbytes = os.path.getsize(dest)
            problems = []
            if e.get("sha256") and got != e["sha256"]:
                problems.append("sha256 不符：期望 %s… 实际 %s…" % (e["sha256"][:12], got[:12]))
            if e.get("bytes") is not None and nbytes != e["bytes"]:
                problems.append("字节数不符：期望 %d 实际 %d" % (e["bytes"], nbytes))
            if e["path"].lower().endswith(".pdf"):
                with open(dest, "rb") as f:
                    if f.read(5) != b"%PDF-":
                        problems.append("不是 PDF（缺 %PDF- 头）")
            if problems:
                if remote:
                    # store=false 的条目按设计不入库：不把 manifest 状态改成 failed，
                    # 只记录最近一次核对结果，避免污染“remote-only”这一设计状态。
                    e["last_error"] = "；".join(problems)
                else:
                    e["status"] = "failed"
                    e["error"] = "；".join(problems)
                changed = True
                rows.append((e.get("id"), kind, "failed", e["last_error"] if remote else e["error"]))
            else:
                if remote:
                    e["status"] = "remote-only"
                    e["verified_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
                    e["last_error"] = None
                else:
                    e["status"] = "ok"
                    e["error"] = None
                    e["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
                e["bytes"] = nbytes
                changed = True
                rows.append((e.get("id"), kind, "ok", "已下载 %s" % human(nbytes)))
        else:
            if remote:
                e["last_error"] = err
                rows.append((e.get("id"), kind, "failed", err))
            else:
                e["status"] = "failed"
                e["error"] = err
                rows.append((e.get("id"), kind, "failed", err))
            changed = True

    if changed and not args.check:
        tmp = mpath + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, mpath)

    # ---- 汇总 ----
    stored = [e for e in entries if e.get("store", True)]
    remote_entries = [e for e in entries if not e.get("store", True)]
    state_of = {r[0]: r[2] for r in rows}
    ok = [e for e in stored if state_of.get(e.get("id")) == "ok"]
    bad = [e for e in stored if state_of.get(e.get("id"), "?") not in ("ok",)]
    print("")
    print("=" * 92)
    print("%-46s %-20s %-9s %s" % ("id", "kind", "state", "bytes"))
    print("-" * 92)
    for eid, kind, state, detail in rows:
        e = next(x for x in entries if x.get("id") == eid)
        if not args.quiet or state != "ok":
            b = e.get("bytes")
            if not os.path.isfile(os.path.join(root, (e.get("path") or "").replace("/", os.sep))):
                b = None
            print("%-46s %-20s %-9s %-9s %s" % (eid[:46], kind[:20], state, human(b), "" if state == "ok" else detail[:60]))
    print("-" * 92)
    remote_done = [e for e in remote_entries if state_of.get(e.get("id")) == "ok"]
    print("入库条目(stored): ok %d/%d    remote-only %d（已核验 %d，未下载 %d）    本次尝试下载 %d 个"
          % (len(ok), len(stored), len(remote_entries), len(remote_done),
             len(remote_entries) - len(remote_done), attempts))
    if bad:
        print("未通过（%d）：" % len(bad))
        for e in bad:
            print("  - %-44s %s" % (e.get("id"), (state_of.get(e.get("id")) or "") + " " + str(e.get("error") or "")[:80]))
    if not args.check and not bad:
        print("全部入库条目校验通过。")
    print("exit 0（缺件不影响退出码；完整缺口清单见 benchmarks/apmcm/MISSING.md）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
