#!/usr/bin/env python3
"""查数：每月的搜索量、出价（CPC）、点击流难度和后备趋势接口。支持 DataForSEO 官方直连与 Glasser（glasser.ai）按次接口，只用 Python 标准库。

钱该花在 volume 和 overview 上。related、compare、curve 这三种看趋势的用法，每次只要 1 美分多，
但一轮要发几十上百次：能操作浏览器的，先在浏览器里看趋势，不花钱；操作不了浏览器、或者趋势页被限了的，才用这三种。

用法：
  python3 dfs.py status
      不花钱：检查当前文件夹或上一级文件夹的 .env 配了哪种通道（DataForSEO 直连 / Glasser / 未配）；配了 Glasser 时顺带查可用余额。
  python3 dfs.py volume 词1 词2 ...            或者  python3 dfs.py volume --file 词表.txt
      每月的搜索量和出价（CPC），带最近 6 个月每月的量。一批最多 1000 个词，约 0.09 美元。
      会自动把大词参照物与候选小词拆开查，避免小词空着回来多花重查费；空着回来的候选词会自动重查一次（不想重查加 --no-retry）。
  python3 dfs.py overview 词1 词2 ...          或者  --file 词表.txt
      点击流校正后的量、难度、出价。一批最多 700 个词，约 0.03–0.04 美元。
  python3 dfs.py related [--days 7|30] [--geo us|world] [--type web|images|youtube] 词根1 词根2 ...
      后备趋势相关查询：上升栏和热门栏。每个词根约 0.011 美元。
  python3 dfs.py compare [--small] 词1 词2 ...
      后备趋势比热度，粗估每月档位。一次最多 4 个词，约 0.011 美元。
  python3 dfs.py curve [--5y] 词1 词2 ...
      后备趋势曲线（过去 12 个月或 5 年）。每个词约 0.011 美元。
  python3 dfs.py cost
      当前文件夹到现在一共花了多少美元。

凭证（在当前文件夹或上一级工作文件夹的 .env 里二选一）：
  方式一（DataForSEO 直连）：
    DATAFORSEO_LOGIN=接口登录名
    DATAFORSEO_PASSWORD=接口密码
  方式二（Glasser 按次网关，无 50 美元起充门槛，原价调同一套 DataForSEO 官方接口）：
    GLASSER_API_KEY=在 app.glasser.ai/keys 生成的密钥

脚本只读上述键值，不打印、不存到别处。累计花费达到 3.00 美元时自动停下询问用户（确认继续后加 --allow-over-3）。
"""
import base64
import concurrent.futures
import datetime
from decimal import Decimal
import json
import os
import re
import shutil
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    with open(os.path.join(SKILL_DIR, "config", "rules.json"), encoding="utf-8") as _f:
        _RULES = json.load(_f)
except Exception:
    _RULES = {}

GEOS = _RULES.get("geos") or {"US": {"location_code": 2840, "language_code": "en"}}
DEFAULT_GEO = _RULES.get("default_geo", "US")
US = {"location_code": 2840, "language_code": "en"}
COST_FILE = "花费.tsv"
BUDGET_LIMIT = Decimal(str((_RULES.get("gates") or {}).get("budget_limit_usd", "3.00")))


def resolve_geo(code):
    key = (code or DEFAULT_GEO).strip().upper()
    if key == "WORLD":
        return {}, "WORLD"
    cfg = GEOS.get(key)
    if not cfg:
        sys.exit(f"不支持的地区代码：{code}（支持：{', '.join(sorted(GEOS.keys()))} 或 world）")
    return {"location_code": cfg["location_code"], "language_code": cfg["language_code"]}, key
# 第二十五轮实测校准：image splitter 广告口径把同义说法并成 14,800，而谷歌趋势按字面宽匹配，按 14,000 算会偏高 1.7–2.5 倍，校准为 7,000
RULERS = {False: ("personality test", 180000), True: ("image splitter", 7000)}
BIG_REFERENCE_WORDS = {"personality test", "image splitter", "gpts", "chatgpt", "google"}

_lock = threading.Lock()
_spent = Decimal("0")
_dead = None
_glasser_shapes = {}  # endpoint -> ("array" | "object", version)


def _read_env_files():
    vals = {}
    for p in (".env", os.path.join("..", ".env")):
        if not os.path.exists(p):
            continue
        for line in open(p, encoding="utf-8", errors="ignore"):
            m = re.match(r"\s*(DATAFORSEO_LOGIN|DATAFORSEO_PASSWORD|GLASSER_API_KEY)\s*=\s*(.*)", line)
            if m:
                k, v = m.group(1), m.group(2).strip().strip("\"'")
                if v and k not in vals:
                    vals[k] = v
    return vals


def creds(exit_if_missing=True):
    """返回 ('dataforseo', (login, pw)) 或 ('glasser', api_key) 或 (None, None)。"""
    fvals = _read_env_files()
    login = os.environ.get("DATAFORSEO_LOGIN") or fvals.get("DATAFORSEO_LOGIN")
    pw = os.environ.get("DATAFORSEO_PASSWORD") or fvals.get("DATAFORSEO_PASSWORD")
    if login and pw:
        return "dataforseo", (login, pw)
    gkey = os.environ.get("GLASSER_API_KEY") or fvals.get("GLASSER_API_KEY")
    if gkey:
        return "glasser", gkey
    if exit_if_missing:
        sys.exit("没有找到查量凭证。请在工作文件夹的 .env 里配置 GLASSER_API_KEY=（Glasser，无 50 美元起充）"
                 "或 DATAFORSEO_LOGIN= 与 DATAFORSEO_PASSWORD=（DataForSEO 直连）；不想花钱请改走浏览器 + Ahrefs 免费路线。")
    return None, None


def open_url(req, timeout):
    """打开网址；苹果电脑上部分 Python 缺根证书报 CERTIFICATE_VERIFY_FAILED 时，自动换系统根证书重试。"""
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
        for ca in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
            if os.path.exists(ca):
                return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context(cafile=ca))
        raise


def stop_all(why, note):
    global _dead
    with _lock:
        if _dead:
            return
        _dead = why
    print(f"!! 没发成（{note}）：{why}。凭证不对、账户未验证或余额不足时重试无用，后续请求已停止。"
          "DataForSEO 报 verify your account 的可找官网右下角客服激活或改用 Glasser；Glasser 余额不足请去 app.glasser.ai 查看。", file=sys.stderr)


def total_cost():
    tot = Decimal("0")
    if os.path.exists(COST_FILE):
        for line in open(COST_FILE, encoding="utf-8", errors="replace"):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            p = line.split("\t")
            if len(p) >= 2:
                try:
                    tot += Decimal(str(p[1]).strip())
                except Exception:
                    pass
    return tot


def write_cost_row(cost_dec, via_path, note):
    """追加本次花费并刷新文件末尾的 `# 累计合计` 行（total_cost 会跳过 # 行，不会重复累计）。"""
    rows = []
    if os.path.exists(COST_FILE):
        for line in open(COST_FILE, encoding="utf-8", errors="replace"):
            if not line.lstrip().startswith("# 累计合计"):
                rows.append(line if line.endswith("\n") else line + "\n")
    if not rows:
        rows.append("# 时间\t花费(美元)\t接口\t说明\n")
    rows.append(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{cost_dec:.4f}\t{via_path}\t{note}\n")
    tot = Decimal("0")
    for r in rows:
        if not r.strip() or r.lstrip().startswith("#"):
            continue
        parts = r.split("\t")
        if len(parts) >= 2:
            try:
                tot += Decimal(parts[1].strip())
            except Exception:
                pass
    rows.append(f"# 累计合计\t{tot:.4f}\t美元\t当前目录全部请求合计\n")
    with open(COST_FILE, "w", encoding="utf-8") as f:
        f.writelines(rows)


def check_budget(est_usd, allow_over):
    cur = total_cost()
    est = Decimal(str(est_usd))
    print(f"# 预估本次花费约 {est:.3f} 美元（当前目录此前已花 {cur:.4f} 美元）", file=sys.stderr)
    if not allow_over and (cur >= BUDGET_LIMIT or cur + est > BUDGET_LIMIT):
        sys.exit(f"!! 达到 3 美元保护上限：当前目录已花 {cur:.4f} 美元，加上本次预估 {est:.3f} 美元将超过 3.00 美元。"
                 "请先停下来告诉用户已花金额与剩余步骤；用户明确同意继续后，再带 --allow-over-3 运行。")


def _glasser_inspect(gkey, path):
    with _lock:
        if path in _glasser_shapes:
            return _glasser_shapes[path]
    req = urllib.request.Request(
        "https://api.glasser.ai/v1/endpoints/inspect",
        data=json.dumps({"provider": "dataforseo", "endpoint": path}).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {gkey}", "Content-Type": "application/json", "User-Agent": "money-keywords-dfs/1.2"},
    )
    shape, ver = "array", None
    try:
        with open_url(req, 30) as r:
            info = json.load(r)
        schema = info.get("input_schema") or {}
        if isinstance(schema, dict) and schema.get("type") == "object":
            shape = "object"
        ver = info.get("endpoint_version")
    except urllib.error.HTTPError as e:
        if e.code in (401, 402, 403):
            stop_all(f"Glasser HTTP {e.code}", f"inspect {path}")
            return None, None
    except Exception:
        pass
    with _lock:
        _glasser_shapes[path] = (shape, ver)
    return shape, ver


def _post_glasser(gkey, path, body, note):
    global _spent
    shape, ver = _glasser_inspect(gkey, path)
    if _dead:
        return None
    inp = (body[0] if (shape == "object" and isinstance(body, list) and len(body) == 1) else body)
    payload = {"provider": "dataforseo", "endpoint": path, "input": inp}
    if ver:
        payload["endpoint_version"] = ver
    idem = str(uuid.uuid4())
    headers = {
        "Authorization": f"Bearer {gkey}",
        "Content-Type": "application/json",
        "Idempotency-Key": idem,
        "User-Agent": "money-keywords-dfs/1.2",
    }
    run_obj = None
    for i in range(3):
        req = urllib.request.Request("https://api.glasser.ai/v1/runs", data=json.dumps(payload).encode("utf-8"), method="POST", headers=headers)
        try:
            with open_url(req, 190) as r:
                run_obj = json.load(r)
            break
        except urllib.error.HTTPError as e:
            raw_err = ""
            try:
                raw_err = e.read().decode("utf-8", "replace")[:240]
            except Exception:
                pass
            if e.code in (401, 402, 403):
                stop_all(f"Glasser HTTP {e.code} {raw_err}", note)
                return None
            # 若 inspect 没拿到 schema 而服务端报 input 类型不对，自动切换一次 object/array
            if e.code in (400, 422) and i == 0 and isinstance(body, list) and len(body) == 1:
                payload["input"] = body[0] if isinstance(payload["input"], list) else body
                idem = str(uuid.uuid4())
                headers["Idempotency-Key"] = idem
                continue
            if i == 2:
                print(f"!! Glasser 请求失败（{note}）：HTTP {e.code} {raw_err}", file=sys.stderr)
                return None
            time.sleep(4 * (i + 1))
        except Exception as e:
            if i == 2:
                print(f"!! Glasser 请求失败（{note}）：{e}", file=sys.stderr)
                return None
            time.sleep(4 * (i + 1))

    # 若返回 QUEUED / RUNNING，轮询 GET /v1/runs/{id}
    run_id = run_obj.get("id")
    deadline = time.time() + 180
    while run_obj.get("status") in ("QUEUED", "RUNNING") and run_id and time.time() < deadline:
        time.sleep(2)
        greq = urllib.request.Request(f"https://api.glasser.ai/v1/runs/{run_id}",
                                      headers={"Authorization": f"Bearer {gkey}", "User-Agent": "money-keywords-dfs/1.2"})
        with open_url(greq, 30) as r:
            run_obj = json.load(r)

    charge_str = run_obj.get("charge_usd") or "0"
    cost_dec = Decimal(str(charge_str))
    with _lock:
        _spent += cost_dec
        write_cost_row(cost_dec, f"glasser:{path}", note)

    if run_obj.get("status") != "COMPLETED":
        print(f"!! Glasser 运行未完成（{note}）：status={run_obj.get('status')} failure={run_obj.get('failure')}", file=sys.stderr)
        return None
    pr = run_obj.get("provider_response") or {}
    if pr.get("http_status", 200) >= 400:
        print(f"!! Glasser 上游报错（{note}）：{pr}", file=sys.stderr)
        return None
    out = run_obj.get("output")
    rf = run_obj.get("response_file") or {}
    if out is None and rf.get("body_field") == "output":
        dl = rf.get("download_url")
        if not dl and run_id:
            greq = urllib.request.Request(f"https://api.glasser.ai/v1/runs/{run_id}",
                                          headers={"Authorization": f"Bearer {gkey}", "User-Agent": "money-keywords-dfs/1.2"})
            with open_url(greq, 30) as r:
                dl = ((json.load(r).get("response_file")) or {}).get("download_url")
        if dl:
            with open_url(urllib.request.Request(dl, headers={"User-Agent": "money-keywords-dfs/1.2"}), 60) as r:
                out = json.load(r)
    if isinstance(out, dict) and "tasks" in out:
        return out
    if isinstance(out, dict) and "result" in out:
        return {"status_code": 20000, "tasks": [{"status_code": 20000, "result": out["result"]}]}
    if isinstance(out, list):
        return {"status_code": 20000, "tasks": [{"status_code": 20000, "result": out}]}
    return out


def post(path, body, note):
    """按已配置的凭证（DataForSEO 直连或 Glasser）发一次请求，记进 花费.tsv。"""
    global _spent
    if _dead:
        return None
    mode, auth = creds()
    if mode == "glasser":
        return _post_glasser(auth, path, body, note)
    login, pw = auth
    tok = base64.b64encode(f"{login}:{pw}".encode()).decode()
    req = urllib.request.Request("https://api.dataforseo.com" + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Basic " + tok, "Content-Type": "application/json"})
    d = None
    for i in range(3):
        try:
            with open_url(req, 180) as r:
                d = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code in (401, 402, 403):
                try:
                    b = json.loads(e.read().decode("utf-8", "replace"))
                    why = f"HTTP {e.code}，{b.get('status_code')} {b.get('status_message')}"
                except Exception:
                    why = f"HTTP {e.code}"
                stop_all(why, note)
                return None
            if i == 2:
                print(f"!! 没发成（{note}）：{e}", file=sys.stderr)
                return None
            time.sleep(5 * (i + 1))
        except Exception as e:
            if i == 2:
                print(f"!! 没发成（{note}）：{e}", file=sys.stderr)
                return None
            time.sleep(5 * (i + 1))
    cost_dec = Decimal(str(d.get("cost") or 0))
    with _lock:
        _spent += cost_dec
        write_cost_row(cost_dec, path, note)
    bad = [(t.get("status_code"), t.get("status_message")) for t in (d.get("tasks") or []) if t.get("status_code") != 20000]
    if d.get("status_code") != 20000 or bad:
        for code, msg in [(d.get("status_code"), d.get("status_message"))] + bad:
            if isinstance(code, int) and 40100 <= code < 40300:
                stop_all(f"{code} {msg}", note)
                return None
        print(f"!! 接口报错（{note}）：{d.get('status_code')} {d.get('status_message')} {bad[:2]}", file=sys.stderr)
        return None
    return d


def results(d):
    return [r for t in (d or {}).get("tasks") or [] for r in (t.get("result") or [])]


def footer():
    tot = total_cost()
    print(f"\n# 这次花了 {_spent:.4f} 美元；当前目录累计 {tot:.4f} 美元（明细与合计见 {COST_FILE}）")


def flag(args, name, default=None):
    if name not in args:
        return False if default is None else default
    i = args.index(name)
    if default is None:
        args.pop(i)
        return True
    if i + 1 >= len(args):
        sys.exit(f"参数 {name} 缺少取值")
    v = args[i + 1]
    del args[i:i + 2]
    return v


def reject_unknown_flags(args):
    bad = [a for a in args if a.startswith("-")]
    if bad:
        sys.exit(f"不认识的参数：{' '.join(bad)}（请检查命令行，避免把参数当成关键词发出去扣费；查看用法请运行 dfs.py --help）")


def words(args):
    f = flag(args, "--file", "")
    reject_unknown_flags(args)
    raw = open(f, encoding="utf-8").read().splitlines() if f else args
    seen, out = set(), []
    for x in raw:
        w = re.sub(r"\s+", " ", x.split("#")[0].split("\t")[0]).strip().lower()
        if w and w not in seen:
            seen.add(w)
            out.append(w)
    return out


def together(fn, items, workers=4):
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, items))


def cmd_status():
    mode, auth = creds(exit_if_missing=False)
    if mode == "dataforseo":
        print(f"STATUS: dataforseo_direct（已检测到 DATAFORSEO_LOGIN 凭证；当前目录累计已花 {total_cost():.4f} 美元）")
        return
    if mode == "glasser":
        bal_note = "余额未查"
        try:
            req = urllib.request.Request("https://api.glasser.ai/v1/balance",
                                         headers={"Authorization": f"Bearer {auth}", "User-Agent": "money-keywords-dfs/1.2"})
            with open_url(req, 15) as r:
                b = json.load(r)
            bal_note = f"账户信息：{json.dumps(b, ensure_ascii=False)}"
        except urllib.error.HTTPError as e:
            bal_note = f"密钥校验返回 HTTP {e.code}"
        except Exception as e:
            bal_note = f"余额查询异常：{e}"
        print(f"STATUS: glasser（已检测到 GLASSER_API_KEY；{bal_note}；当前目录累计已花 {total_cost():.4f} 美元）")
        return
    gcli = shutil.which("glasser")
    if gcli:
        print(f"STATUS: glasser_cli（未检测到 .env 凭证，但本机已安装 glasser CLI：{gcli}；可直接通过 glasser CLI 调用 DataForSEO，或在 .env 补填 GLASSER_API_KEY，或走免费路线）")
        return
    print("STATUS: none（未检测到 DATAFORSEO 或 GLASSER 凭证；请按 SKILL.md 询问用户选 Glasser、DataForSEO 或免费路线）")


# ---------- 相关查询 ----------
def cmd_related(args):
    allow_over = flag(args, "--allow-over-3")
    days = int(flag(args, "--days", "7"))
    geo = flag(args, "--geo", "us")
    kind = flag(args, "--type", "web")
    reject_unknown_flags(args)
    roots = [a.strip() for a in args if a.strip()]
    if not roots:
        sys.exit("没有给词根")
    check_budget(Decimal("0.011") * len(roots), allow_over)
    tr = "past_7_days" if days <= 7 else "past_30_days"
    loc_full, geo_key = resolve_geo(geo)
    loc = {"location_code": loc_full["location_code"]} if "location_code" in loc_full else {}

    def one(root):
        d = post("/v3/keywords_data/google_trends/explore/live",
                 [{"keywords": [root], "type": kind, "time_range": tr, "item_types": ["google_trends_queries_list"], **loc}],
                 f"相关查询 {root} {days}d {geo} {kind}")
        if d is None:
            return root, None, None
        top, rising = [], []
        for r in results(d):
            for it in r.get("items") or []:
                if it.get("type") == "google_trends_queries_list" and isinstance(it.get("data"), dict):
                    top = [(x.get("query"), x.get("value")) for x in (it["data"].get("top") or [])]
                    rising = [(x.get("query"), x.get("value")) for x in (it["data"].get("rising") or [])]
        return root, rising, top

    names = {"web": "网页搜索", "images": "图片搜索", "youtube": "YouTube 搜索"}
    print(f"# 谷歌趋势相关查询 - {names[kind]} - 过去 {days} 天 - {'美国' if geo == 'us' else '全球'} - {datetime.date.today()} 查")
    for root, rising, top in together(one, roots):
        print(f"\n## {root}")
        if rising is None:
            print("没查成")
            continue

        def show(v):
            return "Breakout" if isinstance(v, (int, float)) and v >= 5000 else f"+{v}%"

        print(f"上升栏 {len(rising)} 条：" + ("；".join(f"{q}（{show(v)}）" for q, v in rising) or "空"))
        print("热门栏前 10：" + ("；".join(f"{q}（{v}）" for q, v in top[:10]) or "空"))
    print("\n# 上升栏的数是涨幅；Breakout 是刚冒出来、涨了几十倍以上的。上升栏不到 5 条的，换 --days 30 再看")


# ---------- 每月的量 ----------
def cmd_volume(args):
    allow_over = flag(args, "--allow-over-3")
    no_retry = flag(args, "--no-retry")
    geo = flag(args, "--geo", DEFAULT_GEO)
    loc, geo_key = resolve_geo(geo)
    if not loc:
        loc, geo_key = US, "US"
    kws = words(args)[:1000]
    if not kws:
        sys.exit("没有给词")

    # 第二十五轮实测发现：把大词参照物（personality test / gpts 等）和小词混在一批里查，会导致小词首轮全空、多花一次 0.09 美元重查费。自动拆开。
    big_kws = [k for k in kws if k in BIG_REFERENCE_WORDS]
    norm_kws = [k for k in kws if k not in BIG_REFERENCE_WORDS]
    batches_est = (1 if norm_kws else 0) + (1 if big_kws and norm_kws else (1 if big_kws else 0))
    est_cost = Decimal("0.09") * max(1, batches_est)
    if norm_kws and not no_retry:
        print("# 提示：若部分词首次返回空值，脚本会自动复查一次空词（可能多花 0.09 美元；加 --no-retry 可关闭）", file=sys.stderr)
    check_budget(est_cost, allow_over)

    t = datetime.date.today()
    y, m = t.year - 1, t.month - 1
    if m == 0:
        y, m = y - 1, 12

    def fetch(batch, note):
        d = post("/v3/keywords_data/google_ads/search_volume/live",
                 [{**loc, "keywords": batch, "date_from": f"{y}-{m:02d}-01"}], f"{note} [{geo_key}]")
        out = {}
        for it in results(d):
            ser = sorted((x["year"], x["month"], x.get("search_volume") or 0) for x in (it.get("monthly_searches") or []) if x.get("year"))
            out[(it.get("keyword") or "").lower()] = (it.get("search_volume"), it.get("cpc"), ser)
        return d, out

    got, second = {}, set()
    last_d = None
    if norm_kws:
        d, g1 = fetch(norm_kws, f"每月的量 {len(norm_kws)} 个候选词")
        last_d = d
        got.update(g1)
        empty = [k for k in norm_kws if not got.get(k) or got[k][0] is None]
        if d is not None and empty and len(empty) < len(norm_kws) and not no_retry:
            if allow_over or (total_cost() + Decimal("0.09") <= BUDGET_LIMIT):
                d2, g2 = fetch(empty, f"每月的量 空着回来的 {len(empty)} 个词再查一次")
                for k in empty:
                    if g2.get(k) and g2[k][0] is not None:
                        got[k] = g2[k]
                        second.add(k)
    if big_kws:
        if norm_kws:
            print(f"# 已自动将大词参照物 {big_kws} 与候选小词拆开查询，避免小词被挤压返回空值", file=sys.stderr)
        db, gb = fetch(big_kws, f"每月的量 参照大词 {len(big_kws)} 个")
        last_d = last_d or db
        got.update(gb)

    print("词\t12个月平均\t出价\t最近6个月（年-月:量）\t标记")
    same = {}
    for k in kws:
        v = got.get(k)
        if last_d is None:
            print(f"{k}\t没查成\t\t\t")
            continue
        if not v or v[0] is None:
            print(f"{k}\t没收录\t\t\t")
            continue
        ser = v[2][-6:]
        tags = []
        if len(ser) >= 3:
            last, p1, p2 = ser[-1][2], ser[-2][2], ser[-3][2]
            if last >= 200 and p1 <= last * 0.05 and p2 <= last * 0.05:
                tags.append("最近一个月才有量")
            elif last >= 200 and p2 <= last * 0.05:
                tags.append("近两个月才有量")
        if k in second:
            tags.append("第二次才查到")
        print(f"{k}\t{v[0]}\t{v[1] if v[1] is not None else ''}\t" + " ".join(f"{a}-{b:02d}:{c}" for a, b, c in ser) + "\t" + "，".join(tags))
        if v[0]:
            same.setdefault(tuple(v[2]), []).append(k)
    groups = [g for g in same.values() if len(g) > 1]
    if groups:
        print("\n# 下面每一组里的词，数一模一样，是工具已经并成了一组，量只算一次：")
        for g in groups:
            print("#   " + "；".join(g))
    if second:
        print(f"\n# 有 {len(second)} 个词第一次空着回来、单独再查才有数：同一批里相近的说法会互相挡掉。再查一次以后还是「没收录」的，才当它没收录")
    print("\n# 谷歌广告口径，数据会晚一两个月；有逐月搜索量时判新旧先听逐月的量，最近几周走势看浏览器趋势页")


# ---------- 点击流校正后的量、难度 ----------
def cmd_overview(args):
    allow_over = flag(args, "--allow-over-3")
    geo = flag(args, "--geo", DEFAULT_GEO)
    loc, geo_key = resolve_geo(geo)
    if not loc:
        loc, geo_key = US, "US"
    kws = words(args)[:700]
    if not kws:
        sys.exit("没有给词")
    check_budget(Decimal("0.04"), allow_over)
    d = post("/v3/dataforseo_labs/google/keyword_overview/live",
             [{**loc, "keywords": kws, "include_serp_info": False, "include_clickstream_data": True}], f"点击流和难度 {len(kws)} 个词 [{geo_key}]")
    got = {}
    for r in results(d):
        for it in r.get("items") or []:
            ki = it.get("keyword_info") or {}
            got[(it.get("keyword") or "").lower()] = (
                ki.get("search_volume"),
                (it.get("keyword_info_normalized_with_clickstream") or {}).get("search_volume"),
                (it.get("keyword_properties") or {}).get("keyword_difficulty"), ki.get("cpc"))

    def s(x):
        return "没收录" if x is None else str(x)

    print("词\t月搜索量（广告口径，12个月平均）\t点击流校正后的量\t难度\t出价")
    for k in kws:
        v = got.get(k)
        print(f"{k}\t" + ("没查成\t\t\t" if d is None else "没收录\t\t\t" if not v else "\t".join(s(x) for x in v)))
    print("\n# 都是估算。老词用点击流校正后的量；新词这里常常没收录，用 volume 里最近一个完整月的量")


# ---------- 比热度 ----------
def graph(d, kws):
    series = {}
    for r in results(d):
        for it in r.get("items") or []:
            if it.get("type") == "google_trends_graph":
                names = it.get("keywords") or kws
                for i, k in enumerate(names):
                    series[k] = [(p.get("date_from"), (p.get("values") or [None] * len(names))[i]) for p in (it.get("data") or [])]
    return series


def cmd_compare(args):
    allow_over = flag(args, "--allow-over-3")
    small = flag(args, "--small")
    reject_unknown_flags(args)
    kws = [a.strip() for a in args if a.strip()][:4]
    if not kws:
        sys.exit("没有给词")
    check_budget(Decimal("0.011"), allow_over)
    ruler, ruler_sv = RULERS[small]
    d = post("/v3/keywords_data/google_trends/explore/live",
             [{"keywords": kws + [ruler], "type": "web", "time_range": "past_30_days", "location_code": 2840}], f"比热度 {kws}")
    s = graph(d, kws + [ruler])

    def avg(xs):
        xs = [x for x in xs if x is not None]
        return sum(xs) / len(xs) if xs else 0

    ra = avg([v for _, v in s.get(ruler, [])])
    print(f"# 尺子 {ruler}：过去 30 天平均 {ra:.1f}，按字面校准基数每月约 {ruler_sv} 次折算档位。美国")
    low = d is not None and 0 < ra < 10
    if low:
        big = max(kws, key=lambda k: avg([v for _, v in s.get(k, [])]))
        print(f"!! 尺子的平均读数只有 {ra:.1f}，不到 10：这一组里有量大的词把尺子压低了，折出来的数会差出很多倍，这一组不估量。"
              f"读数最高的是 {big}：把它拿出去单独比，剩下的重比一次")
    for k in kws:
        pts = [v or 0 for _, v in s.get(k, [])]
        if d is None or not pts:
            print(f"{k}\t没查成")
            continue
        nonzero = sum(1 for v in pts if v > 0)
        a30, a7 = avg(pts), avg(pts[-7:])
        if nonzero == 0:
            print(f"{k}\t趋势里看不出：读数全是 0，量太小显示不出来。" + ("" if small else "换 --small 再比一次"))
        elif nonzero <= 2:
            print(f"{k}\t趋势里读数太稀：30 天里只有 {nonzero} 天有读数，折算出来的数不能用，以 volume 的量为准")
        else:
            trend = "在涨" if a7 > a30 * 1.2 else ("在落" if a7 < a30 * 0.8 else "持平")
            if low:
                print(f"{k}\t过去 30 天平均 {a30:.1f}\t最近 7 天平均 {a7:.1f}\t不估量：尺子读数太低\t{trend}")
                continue
            est = round(ruler_sv * a30 / ra) if ra else "算不出"
            print(f"{k}\t过去 30 天平均 {a30:.1f}\t最近 7 天平均 {a7:.1f}\t粗估每月约 {est}\t{trend}")
    print("\n# 粗估只定档位（<100 / 100–999 / 1000–9999 / 1万+）。趋势是宽匹配：短词读数包含了带它的长词")


# ---------- 曲线 ----------
def cmd_curve(args):
    allow_over = flag(args, "--allow-over-3")
    five = flag(args, "--5y")
    reject_unknown_flags(args)
    kws = [a.strip() for a in args if a.strip()]
    if not kws:
        sys.exit("没有给词")
    check_budget(Decimal("0.011") * len(kws), allow_over)
    rng = "past_5_years" if five else "past_12_months"

    def one(k):
        d = post("/v3/keywords_data/google_trends/explore/live",
                 [{"keywords": [k], "type": "web", "time_range": rng, "location_code": 2840}], f"曲线 {k}")
        return k, d, graph(d, [k]).get(k, [])

    print(f"# 谷歌趋势曲线 - {'过去 5 年' if five else '过去 12 个月'} - 美国")
    for k, d, raw in together(one, kws):
        print(f"\n## {k}")
        pts = [(a, v or 0) for a, v in raw]
        if d is None:
            print("没查成")
            continue
        if not pts or max(v for _, v in pts) == 0:
            print("趋势里看不出：读数全是 0，量太小显示不出来")
            continue
        first = next(a for a, v in pts if v > 0)
        peak = max(pts, key=lambda x: x[1])
        recent, before = [v for _, v in pts[-9:]], [v for _, v in pts[:-9]]
        ra = sum(recent) / len(recent)
        ba = sum(before) / len(before) if before else 0
        zeros = sum(1 for v in before if v == 0)
        print(f"第一次有读数：{first}。最高的一期：{peak[0]}。最近 9 期平均 {ra:.1f}；再往前 {len(before)} 期平均 {ba:.1f}，其中读数是 0 的 {zeros} 期")
        if sum(1 for _, v in pts if v > 0) <= len(pts) // 3:
            print("读数很稀，有 0 有几十的那种：量小的词常这样，不拿它判新旧，以 volume 里每月的量为准")
        print("每期读数，从早到晚：" + " ".join(str(v) for _, v in pts))
    print("\n# 读数是这个词自己和自己比，最高那一期是 100；不同的词之间不能拿这个数比大小")


def main():
    args = sys.argv[1:]
    cmds = {"related": cmd_related, "volume": cmd_volume, "overview": cmd_overview, "compare": cmd_compare, "curve": cmd_curve}
    if not args or args[0] in ("-h", "--help"):
        sys.exit(__doc__.strip())
    if args[0] == "status":
        cmd_status()
        return
    if args[0] == "cost":
        print(f"当前目录累计花了 {total_cost():.4f} 美元，明细与合计见 {COST_FILE}")
        return
    if args[0] not in cmds:
        sys.exit("不认识的用法：" + args[0] + "\n" + __doc__.strip())
    cmds[args[0]](args[1:])
    footer()


if __name__ == "__main__":
    main()
