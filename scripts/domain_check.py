#!/usr/bin/env python3
"""押注时查候选域名（复用 whois_date.py 本地缓存）：查注册状态、Porkbun 普通价、Wayback 存档与同名后缀。

用法：
  python3 scripts/domain_check.py [--no-cache] domain1.com domain2.ai ...
  python3 scripts/domain_check.py [--no-cache] --file candidates.txt
"""
import concurrent.futures
import json
import os
import sys
import time
import urllib.request

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from whois_date import open_url, query_one  # noqa: E402

SIBLING_TLDS = ["com", "net", "org", "io", "app", "ai", "co"]
UA = {"User-Agent": "Mozilla/5.0"}
_prices = None


def get(url, timeout=30, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    return open_url(req, timeout).read()


def registered(domain, use_cache=True):
    _, res, _ = query_one(domain, use_cache=use_cache)
    return res or "没查到"


def tld_price(tld):
    global _prices
    if _prices is None:
        try:
            raw = get("https://api.porkbun.com/api/json/v3/pricing/get", data=b"{}",
                      headers={"Content-Type": "application/json"})
            _prices = json.loads(raw).get("pricing", {})
        except Exception:
            _prices = {}
    p = _prices.get(tld)
    if not p:
        return "没查成"
    return f"首年 {p.get('registration')}，续费 {p.get('renewal')} 美元"


def archive_history(domain):
    url = ("https://web.archive.org/cdx/search/cdx?url=" + domain +
           "&output=json&fl=timestamp,statuscode,mimetype,original&collapse=timestamp:6&limit=800")
    rows = None
    for _ in range(2):
        try:
            rows = json.loads(get(url, timeout=40).decode("utf-8", "replace") or "[]")[1:]
            break
        except Exception:
            time.sleep(3)
    if rows is None:
        return "没查成", ""
    if not rows:
        return "没有存档", ""
    first, last = rows[0][0], rows[-1][0]
    line = f"有 {len(rows)} 个月存档，最早 {first[:4]}-{first[4:6]}，最晚 {last[:4]}-{last[4:6]}"
    title = ""
    good = [r for r in rows if r[1] == "200" and "html" in (r[2] or "")]
    if good:
        ts, _, _, original = good[-1]
        title = f"最近正常存档 {ts[:4]}-{ts[4:6]}：https://web.archive.org/web/{ts}/{original}"
    return line, title


def main():
    args = sys.argv[1:]
    use_cache = True
    if "--no-cache" in args:
        use_cache = False
        args = [a for a in args if a != "--no-cache"]
    if args[:1] == ["--file"] and len(args) > 1:
        domains = [l.strip() for l in open(args[1], encoding="utf-8") if l.strip() and not l.startswith("#")]
    else:
        domains = args
    if not domains:
        sys.exit(__doc__)
    summary = []
    for d in domains:
        d = d.lower().replace("https://", "").replace("http://", "").split("/")[0]
        if d.startswith("www."):
            d = d[4:]
        name, tld = d.rsplit(".", 1)
        print(f"\n## {d}", flush=True)
        reg = registered(d, use_cache=use_cache)
        print(f"注册状态：{reg}", flush=True)
        price = tld_price(tld)
        print(f".{tld} 普通价：{price}", flush=True)
        others = [t for t in SIBLING_TLDS if t != tld]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            f_hist = pool.submit(archive_history, d)
            f_sib = [pool.submit(registered, f"{name}.{t}", use_cache) for t in others]
            hist, title = f_hist.result()
            sib_res = [f.result() for f in f_sib]
        print(f"历史存档：{hist}" + (f"；{title}" if title else ""), flush=True)
        sib = [f".{t} {r}" for t, r in zip(others, sib_res) if r not in ("没人注册", "没查到")]
        sib_line = "；".join(sib) if sib else "都没人注册"
        print(f"同名后缀：{sib_line}", flush=True)
        summary.append((d, reg, price, hist + (f"；{title}" if title else ""), sib_line))
    print("\n| 域名 | 注册状态 | 普通价 | 历史存档 | 同名后缀 |")
    print("|---|---|---|---|---|")
    for row in summary:
        print("| `" + row[0] + "` | " + " | ".join(row[1:]) + " |")


if __name__ == "__main__":
    main()
