#!/usr/bin/env python3
"""查域名注册日期，内置 14 天本地 JSON 缓存防重复请求限流。不花钱，只读公开登记信息。

用法：
  python3 scripts/whois_date.py [--no-cache] 域名1 域名2 ...
  python3 scripts/whois_date.py [--no-cache] --file domains.txt
"""
import concurrent.futures
import json
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_PATH = os.path.join(SKILL_DIR, ".cache", "whois_cache.json")
try:
    with open(os.path.join(SKILL_DIR, "config", "rules.json"), encoding="utf-8") as _f:
        CACHE_TTL_SEC = int(json.load(_f).get("cache_ttl_days", 14)) * 86400
except Exception:
    CACHE_TTL_SEC = 14 * 86400

RDAP_404_IS_FREE = {"com", "net", "org", "app", "dev"}
DATE_KEYS = r"(?:Creation Date|Created On|Registered on|Registration Time|Domain Registration Date|created)"
NOT_FOUND = r"no match|not found|no data found|is available|no entries found|domain not found|no object found|is free"

_cache_lock = threading.Lock()
_cache = None


def load_cache():
    global _cache
    if _cache is not None:
        return _cache
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            _cache = json.load(f)
    except Exception:
        _cache = {}
    return _cache


def save_cache():
    if _cache is None:
        return
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    tmp = CACHE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE_PATH)


def open_url(req, timeout):
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
        for ca in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
            if os.path.exists(ca):
                return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context(cafile=ca))
        raise


def rdap(domain):
    try:
        req = urllib.request.Request(
            "https://rdap.org/domain/" + domain,
            headers={"Accept": "application/rdap+json", "User-Agent": "Mozilla/5.0"},
        )
        data = json.loads(open_url(req, 10).read().decode("utf-8", "replace"))
        for ev in data.get("events", []):
            if ev.get("eventAction") == "registration" and ev.get("eventDate"):
                return ev["eventDate"][:10], "rdap"
    except urllib.error.HTTPError as e:
        if e.code == 404 and domain.rsplit(".", 1)[-1] in RDAP_404_IS_FREE:
            return "没人注册", "rdap"
    except Exception:
        pass
    return None, None


def run_whois(args):
    try:
        return subprocess.run(["whois"] + args, capture_output=True, text=True, timeout=12).stdout or ""
    except Exception:
        return ""


def whois(domain):
    out = run_whois([domain])
    if "IANA WHOIS server" in out[:400]:
        parts = re.split(r"\n# whois\.[^\n]*\n", out)
        body = "\n".join(parts[1:]) if len(parts) > 1 else ""
        if not body.strip():
            body = run_whois(["-h", "whois.nic." + domain.rsplit(".", 1)[-1], domain])
    else:
        body = out
    m = re.search(r"(?im)^\s*" + DATE_KEYS + r"\s*:\s*(\d{4}-\d{2}-\d{2})", body)
    if m:
        return m.group(1), "whois"
    if re.search("(?i)" + NOT_FOUND, body):
        return "没人注册", "whois"
    return None, None


def query_one(raw, use_cache=True):
    d = raw.lower().replace("https://", "").replace("http://", "").split("/")[0]
    if d.startswith("www."):
        d = d[4:]
    if use_cache:
        with _cache_lock:
            c = load_cache()
            entry = c.get(d)
            if entry and (time.time() - entry.get("ts", 0) < CACHE_TTL_SEC):
                return d, entry["result"], entry.get("src", "cache") + "(cache)"
    result, src = rdap(d)
    if not result:
        result, src = whois(d)
    if result and use_cache:
        with _cache_lock:
            c = load_cache()
            c[d] = {"result": result, "src": src or "", "ts": time.time()}
            save_cache()
    time.sleep(0.25)
    return d, result or "没查到", src or ""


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
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for d, res, src in ex.map(lambda x: query_one(x, use_cache=use_cache), domains):
            print(f"{d}\t{res}\t{src}", flush=True)


if __name__ == "__main__":
    main()
