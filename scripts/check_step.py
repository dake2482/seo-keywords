#!/usr/bin/env python3
"""核对过程文件 Schema、计算一致性与硬门禁，生成可排序筛选 HTML 全表与上线追踪表。只用 Python 标准库。

用法：
  python3 scripts/check_step.py status <运行目录>
  python3 scripts/check_step.py gate5 <运行目录> [--free]
  python3 scripts/check_step.py gate9 <运行目录> [--free]
  python3 scripts/check_step.py html <运行目录>
  python3 scripts/check_step.py init-tracking <运行目录>
"""
import html
import json
import os
import re
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES_PATH = os.path.join(SKILL_DIR, "config", "rules.json")

with open(RULES_PATH, encoding="utf-8") as _f:
    RULES = json.load(_f)

SCHEMAS = RULES["schemas"]
GATES = RULES["gates"]
VALID_TIERS = set(RULES["valid_tiers"])

STEPS = [
    ("01-词根.tsv", "第 1 步：词根表"),
    ("02-候选词.tsv", "第 2 步：多路候选词池"),
    ("03-初筛.tsv", "第 3 步：初筛与并组"),
    ("04-查量与新旧.tsv", "第 4 步：查量、CPC 与新旧判断"),
    ("05-前20与站龄.tsv", "第 5 步：真实前 20、意图、站龄与聚类"),
    ("06-对标站与收费.tsv", "第 6 步：对标站收费与外链信号"),
    ("07-打分与挑刺.tsv", "第 7–8 步：五项打分、挑刺与月收粗算"),
    ("08-候选词全表.html", "第 8 步：可排序筛选全量候选词网页表"),
    ("09-报告.md", "第 10 步：最终找词报告"),
    ("10-立项追踪.tsv", "第 10 步：第 2/4/8/12 周上线追踪表"),
]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def read_tsv(path):
    """返回 (headers, rows, notes)。跳过空行；# 开头记入 notes。"""
    notes, data_lines = [], []
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            if not line.strip():
                continue
            if line.lstrip().startswith("#"):
                notes.append(line.lstrip("#").strip())
                continue
            data_lines.append(line.split("\t"))
    if not data_lines:
        return [], [], notes
    return [c.strip() for c in data_lines[0]], data_lines[1:], notes


def count_unique_first_col(rows):
    seen = set()
    for r in rows:
        if r and r[0].strip():
            seen.add(r[0].strip().lower())
    return len(seen)


def has_reason_note(notes):
    return any(("原因" in n or "方向量小" in n or "现成的词" in n or "不足" in n) for n in notes)


def check_schema(fname, headers, errs):
    expected = SCHEMAS.get(fname)
    if not expected:
        return
    if headers != expected:
        errs.append(f"{fname} 表头不匹配。\n      期望: {' | '.join(expected)}\n      实际: {' | '.join(headers)}")


def expected_initial_tier(flow, comp, pay, diff, build, total, current_tier):
    """按 SKILL.md 硬规则校验初评档位（允许 快到期 人工判定）。"""
    if current_tier == "先放下（快到期）":
        return "先放下（快到期）"
    if flow > 0 and comp > 0 and total >= 5 and build == 0:
        return "用户现在做不了"
    if comp == 2 and flow >= 1 and pay >= 1 and build >= 1 and total >= 7:
        return "值得做一步小验证"
    if total >= 5 and build >= 1:
        return "可以备选"
    return "先放下"


def cmd_status(run_dir):
    if not os.path.isdir(run_dir):
        print(f"运行目录还不存在：{run_dir}\n下一步：创建该目录，从第 1 步开始生成 01-词根.tsv")
        return 0
    print(f"# 运行目录状态：{os.path.abspath(run_dir)}")
    next_step = None
    for fname, label in STEPS:
        p = os.path.join(run_dir, fname)
        if not os.path.exists(p):
            print(f"  [未完] {fname:22s} — {label}")
            if next_step is None:
                next_step = (fname, label)
            continue
        if fname.endswith(".tsv"):
            _, rows, notes = read_tsv(p)
            print(f"  [已存] {fname:22s} — {len(rows):3d} 行数据" + (f"（备注：{notes[0][:40]}）" if notes else ""))
        else:
            sz = os.path.getsize(p)
            print(f"  [已存] {fname:22s} — {sz} 字节")
    if next_step:
        print(f"\n-> 当前应继续执行：{next_step[1]}（生成 {next_step[0]}）")
    else:
        print("\n-> 全部 01–10 产物均已生成。")
    return 0


def cmd_gate5(run_dir, is_free):
    errs = []
    min_roots = GATES["min_roots_free"] if is_free else GATES["min_roots_paid"]
    for fname, label in STEPS[:4]:
        p = os.path.join(run_dir, fname)
        if not os.path.exists(p):
            errs.append(f"缺少 {fname}（{label}）")
            continue
        headers, rows, notes = read_tsv(p)
        check_schema(fname, headers, errs)
        if not rows:
            errs.append(f"{fname} 为空表（禁止用 # 原因 豁免空表）")
            continue
        if fname == "01-词根.tsv":
            n_roots = count_unique_first_col(rows)
            if n_roots < min_roots and not has_reason_note(notes):
                errs.append(f"01-词根.tsv 只有 {n_roots} 个独立词根，低于下限 {min_roots}（如为现成词或极窄细分请在首行加 `# 原因：...`）")
        elif fname == "02-候选词.tsv" and len(headers) >= 4:
            for idx, r in enumerate(rows, start=2):
                dt = r[3].strip() if len(r) > 3 else ""
                if not DATE_RE.match(dt):
                    errs.append(f"02-候选词.tsv 第 {idx} 行发现日期 `{dt}` 不是 YYYY-MM-DD 格式")
                    break
        elif fname == "03-初筛.tsv" and len(headers) >= 3:
            for idx, r in enumerate(rows, start=2):
                st = r[2].strip() if len(r) > 2 else ""
                if st not in ("保留", "划掉"):
                    errs.append(f"03-初筛.tsv 第 {idx} 行状态 `{st}` 非法，仅允许 `保留` 或 `划掉`")
                    break
    if errs:
        print("!! GATE5 未通过，禁止进入第 5 步：", file=sys.stderr)
        for e in errs:
            print("  - " + e, file=sys.stderr)
        return 1
    print("GATE5_OK：01–04 Schema 与前置证据核对通过，可以开始第 5 步。")
    return 0


def cmd_gate9(run_dir, is_free):
    rc = cmd_gate5(run_dir, is_free)
    if rc != 0:
        return rc
    errs = []
    min_serp = GATES["min_serp_free"] if is_free else GATES["min_serp_paid"]
    for fname, label in STEPS[4:7]:
        p = os.path.join(run_dir, fname)
        if not os.path.exists(p):
            errs.append(f"缺少 {fname}（{label}）")
            continue
        headers, rows, notes = read_tsv(p)
        check_schema(fname, headers, errs)
        if not rows:
            errs.append(f"{fname} 为空表（禁止用 # 原因 豁免空表）")
            continue
        if fname == "05-前20与站龄.tsv":
            n_kw = count_unique_first_col(rows)
            if n_kw < min_serp and not has_reason_note(notes):
                errs.append(f"05-前20与站龄.tsv 仅核对 {n_kw} 个词，低于下限 {min_serp}（如方向量小请在首行加 `# 原因：...`）")
        elif fname == "07-打分与挑刺.tsv" and headers == SCHEMAS[fname]:
            for idx, r in enumerate(rows, start=2):
                if len(r) < len(headers):
                    errs.append(f"07-打分与挑刺.tsv 第 {idx} 行列数不足（{len(r)} < {len(headers)}）")
                    continue
                kw = r[0].strip()
                try:
                    scores = [int(r[i].strip()) for i in range(5, 10)]
                    tot = int(r[10].strip())
                except ValueError:
                    errs.append(f"07-打分与挑刺.tsv 第 {idx} 行（{kw}）五项分或总分不是整数")
                    continue
                if any(s not in (0, 1, 2) for s in scores):
                    errs.append(f"07-打分与挑刺.tsv 第 {idx} 行（{kw}）存在非法单项分 {scores}，仅允许 0/1/2")
                    continue
                if sum(scores) != tot:
                    errs.append(f"07-打分与挑刺.tsv 第 {idx} 行（{kw}）总分不一致：五项之和={sum(scores)}，表中总分={tot}")
                    continue
                init_tier = r[11].strip()
                final_tier = r[13].strip()
                if init_tier not in VALID_TIERS:
                    errs.append(f"07-打分与挑刺.tsv 第 {idx} 行（{kw}）初评档位 `{init_tier}` 不在合法集合内")
                else:
                    exp = expected_initial_tier(*scores, tot, init_tier)
                    # 允许因为“新站专门页>=5 且差别==0”把 值得做 降为 可以备选
                    if init_tier != exp and not (exp == "值得做一步小验证" and scores[3] == 0 and init_tier == "可以备选"):
                        errs.append(f"07-打分与挑刺.tsv 第 {idx} 行（{kw}）初评档位 `{init_tier}` 与规则不符，应为 `{exp}`")
                if final_tier not in VALID_TIERS:
                    errs.append(f"07-打分与挑刺.tsv 第 {idx} 行（{kw}）最终档位 `{final_tier}` 不在合法集合内")
    if errs:
        print("!! GATE9 未通过，禁止写押注或最终报告：", file=sys.stderr)
        for e in errs:
            print("  - " + e, file=sys.stderr)
        return 1
    print("GATE9_OK：01–07 全部 Schema、分数与分档核对通过，可以输出押注与最终报告。")
    return 0


def build_html_rows(run_dir):
    p07 = os.path.join(run_dir, "07-打分与挑刺.tsv")
    p04 = os.path.join(run_dir, "04-查量与新旧.tsv")
    p05 = os.path.join(run_dir, "05-前20与站龄.tsv")
    h07, r07, _ = read_tsv(p07) if os.path.exists(p07) else ([], [], [])
    h04, r04, _ = read_tsv(p04) if os.path.exists(p04) else ([], [], [])
    h05, r05, _ = read_tsv(p05) if os.path.exists(p05) else ([], [], [])

    serp_map = {}
    if h05 and r05:
        for r in r05:
            if r and r[0].strip():
                serp_map[r[0].strip().lower()] = {h05[i]: (r[i] if i < len(r) else "") for i in range(len(h05))}

    if h07 and r07:
        extra_cols = ["搜索意图", "首屏挤压度", "SERP聚类组"]
        headers = list(h07) + [c for c in extra_cols if c not in h07]
        rows = []
        scored_kws = set()
        for r in r07:
            base = list(r) + [""] * max(0, len(h07) - len(r))
            kw = base[0].strip().lower()
            scored_kws.add(kw)
            s = serp_map.get(kw, {})
            for c in extra_cols:
                if c not in h07:
                    base.append(s.get(c, ""))
            rows.append(base)
        if h04 and r04:
            idx4 = {name: i for i, name in enumerate(h04)}
            for r in r04:
                if not r or not r[0].strip():
                    continue
                kw = r[0].strip()
                if kw.lower() in scored_kws:
                    continue
                new_row = [""] * len(headers)
                new_row[0] = kw
                for col_i, col_name in enumerate(headers):
                    if col_name in idx4 and idx4[col_name] < len(r):
                        new_row[col_i] = r[idx4[col_name]]
                    elif col_name == "类别" and "新旧分类" in idx4 and idx4["新旧分类"] < len(r):
                        new_row[col_i] = r[idx4["新旧分类"]]
                    elif col_name == "最终档位":
                        new_row[col_i] = "仅查量（未进前20细评）"
                rows.append(new_row)
                scored_kws.add(kw.lower())
        return headers, rows
    if h04 and r04:
        return h04, [list(r) + [""] * max(0, len(h04) - len(r)) for r in r04]
    sys.exit("生成网页表失败：找不到 07-打分与挑刺.tsv 或 04-查量与新旧.tsv")


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SEO Keywords 候选词全表 — __TITLE__</title>
<style>
  :root { --bg:#f8fafc; --card:#ffffff; --line:#e2e8f0; --text:#0f172a; --muted:#64748b; --acc:#2563eb; }
  * { box-sizing:border-box; }
  body { margin:0; padding:20px 24px; font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); }
  h1 { margin:0 0 6px; font-size:20px; }
  .sub { color:var(--muted); margin-bottom:14px; font-size:13px; }
  .bar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:14px; background:var(--card); padding:10px 12px; border:1px solid var(--line); border-radius:8px; }
  .bar input { flex:1; min-width:220px; padding:6px 10px; border:1px solid #cbd5e1; border-radius:6px; font-size:13px; }
  .pill { padding:5px 10px; border:1px solid #cbd5e1; border-radius:999px; background:#fff; cursor:pointer; font-size:12px; color:#334155; }
  .pill.active { background:var(--acc); color:#fff; border-color:var(--acc); }
  .count { margin-left:auto; font-size:12px; color:var(--muted); }
  .wrap { overflow-x:auto; background:var(--card); border:1px solid var(--line); border-radius:8px; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { padding:8px 10px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }
  th { position:sticky; top:0; background:#f1f5f9; cursor:pointer; user-select:none; white-space:nowrap; font-weight:600; }
  th:hover { background:#e2e8f0; }
  tr:hover td { background:#f8fafc; }
  .tag-good { color:#15803d; font-weight:600; }
  .tag-mid { color:#b45309; font-weight:600; }
  .tag-warn { color:#b91c1c; font-weight:600; }
</style>
</head>
<body>
<h1>SEO Keywords 候选词全表（__TITLE__）</h1>
<div class="sub">点击任意表头可升降序排列；支持按英文词、聚类组、搜索意图、档位实时筛选。月搜索量为估算值，出价与月收单位为美元。</div>
<div class="bar">
  <input id="q" type="search" placeholder="输入关键词、意图(Tool/Commercial)、聚类组(C1)、档位等筛选…">
  <button class="pill active" data-f="">全部</button>
  <button class="pill" data-f="值得做">值得做</button>
  <button class="pill" data-f="可以备选">可以备选</button>
  <button class="pill" data-f="极新">极新待验</button>
  <button class="pill" data-f="新词">新词</button>
  <button class="pill" data-f="Tool">Tool意图</button>
  <span class="count" id="cnt"></span>
</div>
<div class="wrap">
  <table id="tbl">
    <thead><tr id="thead"></tr></thead>
    <tbody id="tbody"></tbody>
  </table>
</div>
<script>
const HEADERS = __HEADERS_JSON__;
const ROWS = __ROWS_JSON__;
let sortCol = -1, sortAsc = false, quickFilter = "";

function numVal(s) {
  if (s === null || s === undefined) return -Infinity;
  const str = String(s).replace(/,/g, "").trim();
  if (!str || str.includes("未知") || str.includes("没查") || str.includes("没收录")) return -Infinity;
  const mRange = str.match(/(\\d+(?:\\.\\d+)?)\\s*(?:到|-|–|~)\\s*(\\d+(?:\\.\\d+)?)/);
  if (mRange) return (parseFloat(mRange[1]) + parseFloat(mRange[2])) / 2;
  const m = str.match(/-?\\d+(?:\\.\\d+)?/);
  return m ? parseFloat(m[0]) : -Infinity;
}

function render() {
  const kw = document.getElementById("q").value.trim().toLowerCase();
  let list = ROWS.filter(r => {
    const joined = r.join(" ").toLowerCase();
    if (kw && !joined.includes(kw)) return false;
    if (quickFilter && !joined.includes(quickFilter.toLowerCase())) return false;
    return true;
  });
  if (sortCol >= 0) {
    const numericHits = list.filter(r => numVal(r[sortCol]) !== -Infinity).length;
    const useNum = numericHits >= Math.max(1, list.length * 0.4);
    list.sort((a, b) => {
      if (useNum) {
        const na = numVal(a[sortCol]), nb = numVal(b[sortCol]);
        if (na !== nb) return sortAsc ? (na - nb) : (nb - na);
      }
      const sa = String(a[sortCol] || ""), sb = String(b[sortCol] || "");
      return sortAsc ? sa.localeCompare(sb) : sb.localeCompare(sa);
    });
  }
  const thead = document.getElementById("thead");
  thead.innerHTML = "";
  HEADERS.forEach((h, i) => {
    const th = document.createElement("th");
    const arrow = sortCol === i ? (sortAsc ? " ▲" : " ▼") : "";
    th.textContent = h + arrow;
    th.onclick = () => {
      if (sortCol === i) sortAsc = !sortAsc;
      else { sortCol = i; sortAsc = false; }
      render();
    };
    thead.appendChild(th);
  });
  const tbody = document.getElementById("tbody");
  tbody.innerHTML = "";
  list.forEach(r => {
    const tr = document.createElement("tr");
    r.forEach(cell => {
      const td = document.createElement("td");
      const txt = String(cell || "");
      td.textContent = txt;
      if (txt.includes("值得做")) td.className = "tag-good";
      else if (txt.includes("可以备选") || txt.includes("极新")) td.className = "tag-mid";
      else if (txt.includes("合规风险") || txt.includes("扎堆") || txt.includes("伪新站")) td.className = "tag-warn";
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  document.getElementById("cnt").textContent = `显示 ${list.length} / 共 ${ROWS.length} 个候选词`;
}

document.getElementById("q").addEventListener("input", render);
document.querySelectorAll(".pill").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".pill").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    quickFilter = btn.getAttribute("data-f") || "";
    render();
  });
});
render();
</script>
</body>
</html>
"""


def cmd_html(run_dir):
    headers, rows = build_html_rows(run_dir)
    title = html.escape(os.path.basename(os.path.abspath(run_dir)))
    out_html = (HTML_TEMPLATE
                .replace("__TITLE__", title)
                .replace("__HEADERS_JSON__", json.dumps(headers, ensure_ascii=False))
                .replace("__ROWS_JSON__", json.dumps(rows, ensure_ascii=False)))
    out_path = os.path.join(run_dir, "08-候选词全表.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(out_html)
    print(f"已生成可排序候选词全表：{out_path}（共 {len(rows)} 行）")
    return 0


def cmd_init_tracking(run_dir):
    p07 = os.path.join(run_dir, "07-打分与挑刺.tsv")
    p05 = os.path.join(run_dir, "05-前20与站龄.tsv")
    if not os.path.exists(p07):
        sys.exit("缺少 07-打分与挑刺.tsv，无法生成 10-立项追踪.tsv")
    h07, r07, _ = read_tsv(p07)
    h05, r05, _ = read_tsv(p05) if os.path.exists(p05) else ([], [], [])
    cluster_of = {}
    cluster_members = {}
    if h05 and r05 and "SERP聚类组" in h05:
        ci = h05.index("SERP聚类组")
        for r in r05:
            if r and r[0].strip():
                kw = r[0].strip()
                cg = r[ci].strip() if ci < len(r) else ""
                if cg:
                    cluster_of[kw.lower()] = cg
                    cluster_members.setdefault(cg, []).append(kw)

    out_headers = SCHEMAS["10-立项追踪.tsv"]
    out_rows = []
    for r in r07:
        if len(r) < 15:
            continue
        kw, final_tier, rev = r[0].strip(), r[13].strip(), r[14].strip()
        if final_tier not in ("值得做一步小验证", "可以备选"):
            continue
        cg = cluster_of.get(kw.lower(), "")
        siblings = [m for m in cluster_members.get(cg, []) if m.lower() != kw.lower()]
        out_rows.append([
            f"待定({cg or '单站'})", kw, ", ".join(siblings) or "无",
            final_tier, rev, "待填", "待填", "待填", "待填", "待填", "待复盘"
        ])
    out_path = os.path.join(run_dir, "10-立项追踪.tsv")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("# 上线后按第 2/4/8/12 周回填 GSC 与收入数据，用于校准选词打分模型\n")
        f.write("\t".join(out_headers) + "\n")
        for row in out_rows:
            f.write("\t".join(row) + "\n")
    print(f"已生成立项追踪表：{out_path}（预填 {len(out_rows)} 个候选项目）")
    return 0


def main():
    args = sys.argv[1:]
    if len(args) < 2 or args[0] in ("-h", "--help"):
        sys.exit(__doc__.strip())
    cmd = args[0]
    is_free = "--free" in args
    rest = [a for a in args[1:] if a != "--free"]
    run_dir = rest[0]
    if cmd == "status":
        sys.exit(cmd_status(run_dir))
    if cmd == "gate5":
        sys.exit(cmd_gate5(run_dir, is_free))
    if cmd == "gate9":
        sys.exit(cmd_gate9(run_dir, is_free))
    if cmd == "html":
        sys.exit(cmd_html(run_dir))
    if cmd == "init-tracking":
        sys.exit(cmd_init_tracking(run_dir))
    sys.exit("不认识的子命令：" + cmd + "\n" + __doc__.strip())


if __name__ == "__main__":
    main()
