#!/usr/bin/env python3
"""读苹果应用商店里用户写的评价，看真人嫌同类应用哪里不好。
用的是苹果公开的接口，不花钱，不用登录。

用法：
  python3 appstore_reviews.py --search "pore clogging checker"    # 搜这个词，读评分最多的 3 个应用
  python3 appstore_reviews.py 1526314570 1630768985               # 直接给应用编号：应用商店网址里 id 后面那串数字
  python3 appstore_reviews.py --all 1526314570                    # 几星的都打印。不加只打印 1 到 3 星的
  python3 appstore_reviews.py --country gb --search "wallpaper"   # 换国家，默认美国

每个应用最多读最近的 150 条。先打印各星级有几条，再一条一行：日期、几星、标题、正文。

怎么用这些结果：
  - 1 到 3 星的评价里是真人嫌它哪里不好：结果不准、少哪个功能、怎么收的钱。给 SKILL.md 第 7 步找差别用。
  - 要引用的原话，写明是哪个应用、评价日期、几星。不是英文写的不引用。
  - 评价里说到价格和扣费的，只当线索。它怎么收费，仍然以它自己的页面为准。
  - 应用不等于网页工具。应用里被嫌弃的地方，网页版的对手不一定有，引用时写明这是应用的评价。
"""
import datetime
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0"}


def open_url(req, timeout):
    """打开一个网址。有的 Python 没带根证书（苹果电脑上常见），会报 CERTIFICATE_VERIFY_FAILED：换系统自带的证书再试一次。"""
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
        for ca in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
            if os.path.exists(ca):
                return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context(cafile=ca))
        raise


def get(url):
    return json.loads(open_url(urllib.request.Request(url, headers=UA), 25).read().decode("utf-8", "replace"))


def search(term, country):
    """搜一个词，返回评分最多的 3 个应用：[(编号, 名字, 评分数)]。"""
    rows = get("https://itunes.apple.com/search?entity=software&limit=25&country=" + country +
               "&term=" + urllib.parse.quote(term)).get("results", [])
    rows = [r for r in rows if r.get("userRatingCount")]
    rows.sort(key=lambda r: r.get("userRatingCount", 0), reverse=True)
    return [(str(r["trackId"]), r.get("trackName") or "", r.get("userRatingCount", 0)) for r in rows[:3]]


def lookup(app_id, country):
    try:
        rows = get(f"https://itunes.apple.com/lookup?id={app_id}&country={country}").get("results", [])
        if rows:
            return rows[0].get("trackName") or "", rows[0].get("userRatingCount", 0)
    except Exception:
        pass
    return "", None


def reviews(app_id, country):
    """最近的评价，最多 3 页、约 150 条。返回 [(日期, 星级, 标题, 正文)]。"""
    out = []
    for page in (1, 2, 3):
        try:
            d = get(f"https://itunes.apple.com/{country}/rss/customerreviews/page={page}/id={app_id}/sortby=mostrecent/json")
        except Exception:
            break
        entries = d.get("feed", {}).get("entry", [])
        if isinstance(entries, dict):
            entries = [entries]
        got = [e for e in entries if "im:rating" in e]
        if not got:
            break
        for e in got:
            out.append(((e.get("updated", {}).get("label") or "")[:10], e["im:rating"]["label"],
                        (e.get("title", {}).get("label") or "").strip(),
                        re.sub(r"\s+", " ", e.get("content", {}).get("label") or "").strip()))
        time.sleep(0.6)
    return out


def main():
    args = sys.argv[1:]
    country, show_all, apps = "us", False, []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--country" and i + 1 < len(args):
            country = args[i + 1].lower()
            i += 2
        elif a == "--all":
            show_all = True
            i += 1
        elif a == "--search" and i + 1 < len(args):
            try:
                found = search(args[i + 1], country)
            except Exception as e:
                print(f"## 搜 {args[i + 1]}\n没查成：{e}")
                found = []
            if not found:
                print(f"## 搜 {args[i + 1]}\n没搜到有评分的应用")
            apps += found
            i += 2
        else:
            m = re.search(r"id(\d{6,})", a) or re.fullmatch(r"(\d{6,})", a)
            if m:
                apps.append((m.group(1), "", None))
            else:
                print(f"看不懂这个参数：{a}。应用编号是应用商店网址里 id 后面那串数字")
            i += 1
    if not apps:
        sys.exit(__doc__)
    print(f"# 应用商店的用户评价｜国家 {country}｜{datetime.date.today()} 查｜" + ("全部星级" if show_all else "只打印 1 到 3 星的"))
    seen = set()
    for app_id, name, ratings in apps:
        if app_id in seen:
            continue
        seen.add(app_id)
        if not name:
            name, ratings = lookup(app_id, country)
        rows = reviews(app_id, country)
        count = {s: sum(1 for r in rows if r[1] == s) for s in "12345"}
        title = f"\n## {name or '名字没查到'}（编号 {app_id}" + (f"，{ratings} 个评分" if ratings is not None else "") + "）"
        if not rows:
            hint = "（该应用已有大量评分，若连续为空可能是苹果 RSS 接口对当前代理 IP 限流，换直连网络或在浏览器打开应用页查看）" if (ratings and ratings >= 50) else ""
            print(title + "\n没读到评价：这个应用还没有人写评价，或者接口没给" + hint)
            continue
        print(title + f"读到最近的 {len(rows)} 条：" + "，".join(f"{s} 星 {count[s]} 条" for s in "12345"))
        for date, star, head, body in rows:
            if show_all or star in ("1", "2", "3"):
                print(f"{date}\t{star} 星\t{head}\t{body}")


if __name__ == "__main__":
    main()
