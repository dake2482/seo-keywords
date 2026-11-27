#!/usr/bin/env python3
"""查 Google Play 商店同类安卓应用与安装量级（公开网页，不花钱、不用登录、只用 Python 标准库）。

用途：当某个词需要对比网页端和手机应用哪边需求大、或者看安卓端有没有成熟对手时，
配合 appstore_new.py（苹果商店）一起看。苹果商店公开接口不给下载量，Google Play 公开页面直接显示安装量级（如 10K+、100K+、1M+）。

用法：
  python3 scripts/playstore_check.py "ai landscape design" "tirzepatide tracker"
"""
import concurrent.futures
import html
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            for ca in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
                if os.path.exists(ca):
                    with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context(cafile=ca)) as r:
                        return r.read().decode("utf-8", "replace")
        raise


def search_packages(query, limit=5):
    url = f"https://play.google.com/store/search?q={urllib.parse.quote(query)}&c=apps&hl=en&gl=US"
    raw = fetch(url)
    pkgs = []
    for m in re.finditer(r'/store/apps/details\?id=([a-zA-Z0-9._]+)', raw):
        pkg = m.group(1)
        if pkg not in pkgs:
            pkgs.append(pkg)
        if len(pkgs) >= limit:
            break
    return pkgs


def app_info(pkg):
    url = f"https://play.google.com/store/apps/details?id={urllib.parse.quote(pkg)}&hl=en&gl=US"
    raw = fetch(url)
    m_title = re.search(r'<meta property="og:title" content="([^"]+)"', raw) or re.search(r"<title>(.*?)</title>", raw)
    title = html.unescape(m_title.group(1)).replace(" - Apps on Google Play", "").strip() if m_title else pkg

    # 安装量级：页面上形如 >100K+</div>Downloads 或 "10,000+"
    m_dl = (re.search(r'>([0-9.,]+[KMB]?\+)</div><div[^>]*>Downloads<', raw)
            or re.search(r'"([0-9,]+\+)"\s*,\s*[0-9]+\s*,\s*\[[0-9]+', raw)
            or re.search(r'>([0-9.,]+[KMB]?\+)\s*Downloads<', raw, re.I))
    installs = m_dl.group(1) if m_dl else "未读出"

    m_star = (re.search(r'aria-label="Rated ([0-9.]+) stars out of five stars"', raw)
              or re.search(r'"ratingValue"\s*:\s*"?([0-9.]+)"?', raw))
    rating = m_star.group(1) if m_star else "无"

    m_cnt = re.search(r'"ratingCount"\s*:\s*"?([0-9,]+)"?', raw)
    reviews = m_cnt.group(1) if m_cnt else "无"

    m_upd = re.search(r'Updated on</div><div[^>]*>([^<]+)</div>', raw)
    updated = html.unescape(m_upd.group(1).strip()) if m_upd else ""

    iap = "含内购" if ("In-app purchases" in raw or "in-app purchases" in raw) else "无内购标记"
    return {
        "pkg": pkg,
        "title": title,
        "installs": installs,
        "rating": rating,
        "reviews": reviews,
        "updated": updated,
        "iap": iap,
    }


def check_one(query):
    pkgs = search_packages(query, limit=5)
    if not pkgs:
        return query, []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        infos = list(ex.map(app_info, pkgs))
    return query, infos


def main():
    queries = [a.strip() for a in sys.argv[1:] if a.strip() and not a.startswith("-")]
    if not queries or "-h" in sys.argv or "--help" in sys.argv:
        sys.exit(__doc__.strip())
    print("查询词\t应用名\t包名\t安装量级\t评分\t评价数\t内购\t最近更新")
    for q in queries:
        try:
            _, infos = check_one(q)
        except Exception as e:
            print(f"{q}\t查询失败：{e}\t\t\t\t\t\t")
            continue
        if not infos:
            print(f"{q}\t未搜到对应安卓应用\t\t\t\t\t\t")
            continue
        for info in infos:
            print(f"{q}\t{info['title']}\t{info['pkg']}\t{info['installs']}\t{info['rating']}\t{info['reviews']}\t{info['iap']}\t{info['updated']}")


if __name__ == "__main__":
    main()
