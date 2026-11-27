#!/usr/bin/env python3
"""查 Steam 游戏实时在线人数、24 小时峰值、评测数与热门新游（公开页面与接口，不花钱、不用登录、只用 Python 标准库）。

解决的问题：新游戏刚发售一两周时（如 Slotbound），关键词工具里的月搜索量还是上个月的旧数，谷歌趋势也可能还没显出来。
优先用国内网络直连稳定的 steamcharts.com 与 steamspy.com 读取实时在线人数、24 小时峰值、总评测数与销量区间，再尝试补 Steam 商店页发售日期，同时提示词尾命名规律。

用法：
  python3 scripts/steam_check.py game "slotbound" "megabonk" ...
      查具体游戏的当前在线人数、24 小时峰值、历史峰值、正负评数、售价与词尾规律。
  python3 scripts/steam_check.py new [--limit 20]
      查当前在线人数飙升与热门榜前列的新晋游戏（配合浏览器看 Steam 新品页）。
"""
import concurrent.futures
import html
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def fetch(url, timeout=7, retries=2):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "en-US,en;q=0.9",
        "Cookie": "birthtime=0; mature_content=1; wants_mature_content=1",
    })
    last_err = None
    for _ in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.URLError as e:
            last_err = e
            if "CERTIFICATE_VERIFY_FAILED" in str(e):
                for ca in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
                    if os.path.exists(ca):
                        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context(cafile=ca)) as r:
                            return r.read().decode("utf-8", "replace")
        except Exception as e:
            last_err = e
    raise last_err


def search_steamcharts(query, limit=5):
    raw = fetch(f"https://steamcharts.com/search/?q={urllib.parse.quote(query)}", timeout=8)
    hits = []
    for m in re.finditer(r'<td class="left">\s*<a href="/app/(\d+)">\s*(.*?)\s*</a>\s*</td>\s*<td class="right num">([0-9,]+)</td>', raw, re.S):
        hits.append({
            "appid": m.group(1),
            "title": html.unescape(re.sub(r"<[^>]+>", "", m.group(2)).strip()),
            "current": m.group(3),
        })
        if len(hits) >= limit:
            break
    return hits


def steamcharts_stats(appid):
    try:
        raw = fetch(f"https://steamcharts.com/app/{appid}", timeout=7)
        nums = re.findall(r'<span class="num">([0-9,]+)</span>\s*<br>\s*([^<]+)', raw)
        res = {}
        for val, label in nums:
            lb = label.strip().lower()
            if "playing" in lb:
                res["playing"] = val
            elif "24-hour" in lb:
                res["peak_24h"] = val
            elif "all-time" in lb:
                res["peak_all"] = val
        return res
    except Exception:
        return {}


def steamspy_stats(appid):
    try:
        d = json.loads(fetch(f"https://steamspy.com/api.php?request=appdetails&appid={appid}", timeout=7))
        pos = int(d.get("positive") or 0)
        neg = int(d.get("negative") or 0)
        tot = pos + neg
        rate = f"{round(pos * 100 / tot)}%" if tot > 0 else "无"
        price_cents = int(d.get("price") or 0)
        price = "免费" if price_cents == 0 else f"{price_cents / 100:.2f}美元"
        return {
            "name": d.get("name") or "",
            "reviews": tot,
            "rate": rate,
            "owners": d.get("owners") or "",
            "price": price,
        }
    except Exception:
        return {}


def steam_release_date(appid):
    """尝试从 Steam 商店接口补发售日期（部分网络不代理 Steam 商店时会超时，超时只写未读出，不影响主数据）。"""
    try:
        d = json.loads(fetch(f"https://store.steampowered.com/api/appdetails?appids={appid}&cc=us&l=en", timeout=5, retries=2))
        info = ((d.get(str(appid)) or {}).get("data")) or {}
        rel = (info.get("release_date") or {}).get("date") or ""
        return rel
    except Exception:
        return "待浏览器核对"


def extract_stem_hint(name):
    clean = re.sub(r"[^a-z0-9\s]", " ", name.lower()).strip()
    parts = clean.split()
    if len(parts) == 1 and len(parts[0]) >= 7:
        for suf in ("bound", "craft", "scape", "fall", "punk", "shot", "borne", "vale", "land", "survivors", "clicker", "idle", "rogue", "arena", "tower", "bonk"):
            if parts[0].endswith(suf) and len(parts[0]) > len(suf) + 2:
                return suf
    return None


def cmd_game(queries):
    if not queries:
        sys.exit("请给至少一个游戏名，例如：python3 scripts/steam_check.py game slotbound")
    print("查询词\t匹配游戏\tAppID\t当前在线\t24小时峰值\t历史峰值\t总评测数(好评率)\t预估拥有量\t售价\t发售日")
    for q in queries:
        q = q.strip()
        if not q:
            continue
        try:
            hits = search_steamcharts(q, limit=3)
        except Exception as e:
            print(f"{q}\t查询失败：{e}\t\t\t\t\t\t\t\t")
            continue
        if not hits:
            print(f"{q}\tSteamCharts 未搜到同名游戏（可能尚未上架 Steam 或为纯网页小游戏）\t\t\t\t\t\t\t\t")
            continue
        for it in hits:
            aid = it["appid"]
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                f_sc = ex.submit(steamcharts_stats, aid)
                f_sp = ex.submit(steamspy_stats, aid)
                f_rel = ex.submit(steam_release_date, aid)
                sc, sp, rel = f_sc.result(), f_sp.result(), f_rel.result()
            rev_str = f"{sp['reviews']} ({sp['rate']})" if sp.get("reviews") is not None else "未知"
            print(f"{q}\t{sp.get('name') or it['title']}\t{aid}\t{sc.get('playing') or it['current']}\t"
                  f"{sc.get('peak_24h', '未知')}\t{sc.get('peak_all', '未知')}\t{rev_str}\t"
                  f"{sp.get('owners', '')}\t{sp.get('price', '')}\t{rel}")
        suf = extract_stem_hint(q)
        if suf:
            try:
                sibs = [x["title"] for x in search_steamcharts(suf, limit=8) if suf in x["title"].lower() and x["title"].lower() != q.lower()][:5]
                if sibs:
                    print(f"# 词尾规律提示：「{q}」带词尾 -{suf}，Steam 同类命名还有：{' / '.join(sibs)}")
            except Exception:
                pass


def cmd_new(args):
    limit = 20
    if "--limit" in args:
        i = args.index("--limit")
        if i + 1 < len(args):
            limit = max(5, min(50, int(args[i + 1])))
    print("# Steam 当前在线与近期飙升榜（公开页面实时读取；最新两周刚上架的小游戏建议同时看浏览器 store.steampowered.com/explore/new）")
    print("榜单\tAppID\t游戏名\t当前在线\t峰值或涨幅\t总评测数(好评率)")
    raw = fetch("https://steamcharts.com/top", timeout=8)
    home = fetch("https://steamcharts.com/", timeout=8)
    seen = set()
    rows = []
    # 首页 Trending 飙升榜（最容易抓到刚发售几天正在暴涨的新游戏）
    m_tr = re.search(r'id="trending-recent"[^>]*>(.*?)</table>', home, re.S | re.I)
    if m_tr:
        for m in re.finditer(r'<td class="game-name left">\s*<a href="/app/(\d+)">\s*(.*?)\s*</a>\s*</td>\s*<td class="gain">([^<]+)</td>.*?<td class="num">([0-9,]+)</td>', m_tr.group(1), re.S):
            aid, title, gain, cur = m.group(1), html.unescape(re.sub(r"<[^>]+>", "", m.group(2)).strip()), html.unescape(m.group(3).strip()), m.group(4).strip()
            if aid not in seen:
                seen.add(aid)
                rows.append(("近期飙升", aid, title, cur, f"24h变化 {gain}"))
    # Top 榜补充
    for m in re.finditer(r'<a href="/app/(\d+)">\s*(.*?)\s*</a>\s*</td>\s*<td class="num">([0-9,]+)</td>.*?<td class="num period-col peak-concurrent">([0-9,]+)</td>', raw, re.S):
        if len(rows) >= limit:
            break
        aid, title, cur, pk = m.group(1), html.unescape(re.sub(r"<[^>]+>", "", m.group(2)).strip()), m.group(3), m.group(4)
        if aid not in seen:
            seen.add(aid)
            rows.append(("在线前列", aid, title, cur, f"峰值 {pk}"))
    for kind, aid, title, cur, extra in rows[:limit]:
        sp = steamspy_stats(aid)
        rev_str = f"{sp['reviews']} ({sp['rate']})" if sp.get("reviews") is not None else "未知"
        print(f"{kind}\t{aid}\t{title}\t{cur}\t{extra}\t{rev_str}")


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        sys.exit(__doc__.strip())
    if args[0] == "new":
        cmd_new(args[1:])
    elif args[0] == "game":
        cmd_game(args[1:])
    else:
        cmd_game(args)


if __name__ == "__main__":
    main()
