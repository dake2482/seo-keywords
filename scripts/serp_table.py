#!/usr/bin/env python3
"""SERP 独立域名提取、站龄拼表与 SERP URL 重合度聚类（读取 config/rules.json 单源配置）。不联网，不花钱。

用法：
  python3 scripts/serp_table.py domains serp_raw.txt
  python3 scripts/serp_table.py table serp_raw.txt dates.txt [--today 2026-11-27]
  python3 scripts/serp_table.py cluster serp_raw.txt
"""
import datetime
import json
import os
import re
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(SKILL_DIR, "config", "rules.json"), encoding="utf-8") as _f:
    RULES = json.load(_f)

BIG = set(RULES["big_domains"])
FREE_HOSTS = tuple(RULES["free_hosts"])
TWO_LEVEL = set(RULES["two_level_tlds"])
STOP = set(RULES["stop_words"])
SAME = [set(g) for g in RULES["synonym_groups"]]
CLUSTER_CFG = RULES["clustering"]


def reg_domain(host):
    host = host.lower().strip()
    if host.startswith("www."):
        host = host[4:]
    for f in FREE_HOSTS:
        if host.endswith("." + f):
            return host, "free"
    parts = host.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_LEVEL:
        return ".".join(parts[-3:]), ""
    return ".".join(parts[-2:]), ""


def norm(tok):
    tok = tok.lower().replace(".", "")
    for group in SAME:
        if tok in group or (tok.endswith("s") and tok[:-1] in group):
            return sorted(group)[0]
    if len(tok) > 3 and tok.endswith("s"):
        tok = tok[:-1]
    return tok


def tokens(text):
    return [norm(t) for t in re.split(r"[^A-Za-z0-9.]+", text) if t.strip(".")]


def real_words(query):
    return [t for t in tokens(query) if t not in STOP]


def has_all(query, domain, path, title):
    want = real_words(query)
    if not want:
        return False
    have = set(tokens(title) + tokens(path))
    blob = (domain + path).lower()
    for w in want:
        if w in have:
            continue
        if len(w) >= 4 and w in blob:
            continue
        return False
    return True


def read_serp(path):
    words, cur = [], None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("## "):
                cur = (line[3:].strip(), [])
                for i, w in enumerate(words):
                    if w[0] == cur[0]:
                        words[i] = cur
                        break
                else:
                    words.append(cur)
                continue
            if cur is None or not line.strip() or line.startswith("#") or line.startswith("!!"):
                continue
            p = [x.strip() for x in line.split("|")]
            if len(p) < 4 or not p[0].isdigit():
                continue
            if len(p) == 4:
                rank, host, pth, title = p[0], p[1], p[2], p[3]
            else:
                rank, host, pth, title = p[0], p[2], p[3], " | ".join(p[4:])
            cur[1].append((int(rank), host, pth, title))
    return words


def read_dates(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) >= 2 and p[0].strip():
                out[p[0].strip().lower()] = p[1].strip()
    return out


def months_ago(today, n):
    y, m = today.year, today.month - n
    while m <= 0:
        y, m = y - 1, m + 12
    return datetime.date(y, m, min(today.day, 28))


def band(date_text, today):
    if not re.match(r"\d{4}-\d{2}-\d{2}$", date_text or ""):
        return ("没查到" if date_text else "还没查"), False, False
    d = datetime.date.fromisoformat(date_text)
    if d >= months_ago(today, 2):
        return "很新", True, True
    if d >= months_ago(today, 12):
        return "新站", True, False
    return "一年以上", False, False


def norm_url_key(host, pth):
    h = host.lower().strip()
    if h.startswith("www."):
        h = h[4:]
    p = (pth or "/").strip().rstrip("/") or "/"
    return f"{h}{p.lower()}"


def cmd_cluster(words):
    top_n = CLUSTER_CFG["top_n"]
    merge_th = CLUSTER_CFG["merge_overlap_threshold"]
    split_th = CLUSTER_CFG["split_overlap_threshold"]

    url_sets = {}
    for q, rows in words:
        s = {norm_url_key(host, pth) for rank, host, pth, _ in rows if rank <= top_n}
        url_sets[q] = s

    kws = [q for q, _ in words]
    parent = {k: k for k in kws}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pairs = []
    for i in range(len(kws)):
        for j in range(i + 1, len(kws)):
            a, b = kws[i], kws[j]
            sa, sb = url_sets[a], url_sets[b]
            denom = min(len(sa), len(sb))
            ov = (len(sa & sb) / denom) if denom else 0.0
            if ov >= split_th:
                pairs.append((ov, a, b, len(sa & sb), denom))
            if ov >= merge_th:
                union(a, b)

    groups = {}
    for k in kws:
        groups.setdefault(find(k), []).append(k)

    print(f"# SERP URL 重合度聚类（前 {top_n} 自然结果；≥{int(merge_th*100)}% 合并同页，{int(split_th*100)}%–{int(merge_th*100)-1}% 人工判读）\n")
    print("| 聚类组 | 关键词成员 | 建页建议 |")
    print("|---|---|---|")
    for idx, members in enumerate(groups.values(), start=1):
        advice = "合并为同一页面（主词+副词/H2，防蚕食）" if len(members) > 1 else "独立建页"
        print(f"| C{idx} | {', '.join(members)} | {advice} |")

    if pairs:
        print("\n## 重合词对明细\n")
        print("| 词 A | 词 B | 重合 URL 数 | 重合率 | 判定 |")
        print("|---|---|---|---|---|")
        for ov, a, b, hit, denom in sorted(pairs, reverse=True):
            tag = "合并同页" if ov >= merge_th else "部分重合（需看主意图）"
            print(f"| {a} | {b} | {hit}/{denom} | {ov*100:.0f}% | {tag} |")


def main():
    args = sys.argv[1:]
    today = datetime.date.today()
    if "--today" in args:
        i = args.index("--today")
        today = datetime.date.fromisoformat(args[i + 1])
        args = args[:i] + args[i + 2:]
    if len(args) < 2 or args[0] not in ("domains", "table", "cluster"):
        sys.exit(__doc__)
    words = read_serp(args[1])
    if not words:
        sys.exit("排名文件里没有读到「## 词」开头的段落")

    if args[0] == "domains":
        seen = []
        for _, rows in words:
            for _, host, _, _ in rows:
                dom, kind = reg_domain(host)
                if kind == "free" or dom in BIG or dom in seen:
                    continue
                seen.append(dom)
        print("\n".join(seen))
        return

    if args[0] == "cluster":
        cmd_cluster(words)
        return

    if len(args) < 3:
        sys.exit("table 要两个文件：serp_raw.txt dates.txt")
    dates = read_dates(args[2])
    y1, m2 = months_ago(today, 12), months_ago(today, 2)
    print(f"今天按 {today} 算。很新：{m2} 以后注册。新站：{y1} 到 {m2} 之间注册。\n")
    total, all_new, all_new10, all_fresh, unknown, unchecked, checked = 0, {}, set(), set(), set(), set(), set()
    for q, rows in words:
        total += len(rows)
        print(f"## {q}（共 {len(rows)} 条）\n")
        print("| 名次 | 域名 | 注册日期 | 哪一档 | 实词都在 | 标题 |")
        print("|---|---|---|---|---|---|")
        new_here, big10, hit = [], 0, 0
        for rank, host, pth, title in rows:
            dom, kind = reg_domain(host)
            if kind == "free":
                dt, bd, is_new, fresh = "", "免费子域名", False, False
            elif dom in BIG:
                dt, bd, is_new, fresh = "", "大站", False, False
                big10 += rank <= 10
            else:
                dt = dates.get(dom, "")
                bd, is_new, fresh = band(dt, today)
                if bd == "没查到":
                    unknown.add(dom)
                elif bd == "还没查":
                    unchecked.add(dom)
                else:
                    checked.add(dom)
            match = has_all(q, host, pth, title)
            hit += match
            if is_new:
                new_here.append((rank, dom, dt, fresh))
                all_new.setdefault(dom, dt)
                if rank <= 10:
                    all_new10.add(dom)
                if fresh:
                    all_fresh.add(dom)
            print(f"| {rank} | `{host}` | {dt or ''} | {bd} | {'是' if match else ''} | {title[:60].replace('|', '/')} |")
        doms = {}
        for rank, dom, dt, fresh in new_here:
            doms.setdefault(dom, [dt, fresh, []])[2].append(rank)
        parts = [f"`{d}` {v[0]}{'，很新' if v[1] else ''}，第 {'、'.join(str(r) for r in v[2])}" for d, v in doms.items()]
        print(f"\n小结：实词都在 {hit} 条（须打开分清工具页 vs 文章）。"
              f"新站 {len(doms)} 个" + ("：" + "；".join(parts) if parts else "") +
              f"，其中很新 {sum(1 for v in doms.values() if v[1])} 个、"
              f"前 10 有 {sum(1 for v in doms.values() if min(v[2]) <= 10)} 个。前 10 大站 {big10} 条。\n")
    print("## 总数\n")
    print(f"- {len(words)} 个词，共 {total} 条自然结果；查到注册日独立站 {len(checked)} 个，一年内新站 {len(all_new)} 个（前 10 有 {len(all_new10)} 个，很新 {len(all_fresh)} 个）。")
    if unknown:
        print(f"- 日期没查到 {len(unknown)} 个（不当新站）：" + "、".join(sorted(unknown)))
    if unchecked:
        print(f"- 还没查 {len(unchecked)} 个（独立站补查）：" + "、".join(sorted(unchecked)))


if __name__ == "__main__":
    main()
