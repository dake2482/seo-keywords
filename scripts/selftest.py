#!/usr/bin/env python3
"""seo-keywords 技能自检脚本：语法检查、单源配置校验、文档断链检测、门禁与聚类端到端单测。不联网、不花钱。"""
import json
import os
import py_compile
import re
import subprocess
import sys
import tempfile

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(SKILL_DIR, "scripts")
REFS_DIR = os.path.join(SKILL_DIR, "references")
RULES_PATH = os.path.join(SKILL_DIR, "config", "rules.json")


def check_rules():
    with open(RULES_PATH, encoding="utf-8") as f:
        rules = json.load(f)
    for k in ("geos", "gates", "clustering", "schemas", "valid_tiers", "big_domains", "synonym_groups"):
        assert k in rules, f"rules.json 缺少键: {k}"
    assert "US" in rules["geos"] and "UK" in rules["geos"], "geos 缺少 US/UK"
    print("[OK] config/rules.json 结构校验通过")
    return rules


def check_py_compile():
    cnt = 0
    for name in sorted(os.listdir(SCRIPTS_DIR)):
        if name.endswith(".py"):
            py_compile.compile(os.path.join(SCRIPTS_DIR, name), doraise=True)
            cnt += 1
    print(f"[OK] {cnt} 个 Python 脚本语法编译通过")


def check_markdown_links():
    md_files = [os.path.join(SKILL_DIR, "SKILL.md")] + [
        os.path.join(REFS_DIR, f) for f in sorted(os.listdir(REFS_DIR)) if f.endswith(".md")
    ]
    link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    broken = []
    for path in md_files:
        text = open(path, encoding="utf-8").read()
        for target in link_re.findall(text):
            if target.startswith(("http://", "https://", "#")):
                continue
            clean = target.split("#")[0]
            resolved = os.path.normpath(os.path.join(os.path.dirname(path), clean))
            if not os.path.exists(resolved):
                broken.append(f"{os.path.relpath(path, SKILL_DIR)} -> {target}")
    assert not broken, f"发现文档断链: {broken}"
    print(f"[OK] {len(md_files)} 份 Markdown 文档内部链接检查通过（0 断链）")


def run_py(script, args):
    return subprocess.run(
        [sys.executable, os.path.join(SCRIPTS_DIR, script)] + args,
        capture_output=True, text=True, check=False,
    )


def check_cluster_and_gates(rules):
    schemas = rules["schemas"]
    with tempfile.TemporaryDirectory(prefix="seo_kw_test_") as td:
        # 1. 测试 serp_table.py cluster
        serp_raw = os.path.join(td, "serp_raw.txt")
        with open(serp_raw, "w", encoding="utf-8") as f:
            f.write(
                "## invoice maker\n"
                "1 | p1 | a.com | /invoice | Invoice Maker\n"
                "2 | p1 | b.com | /free | Free Invoice\n"
                "3 | p1 | c.com | / | Tool C\n"
                "4 | p1 | d.com | / | Tool D\n"
                "5 | p1 | e.com | / | Tool E\n"
                "## invoice generator\n"
                "1 | p1 | a.com | /invoice | Invoice Maker\n"
                "2 | p1 | b.com | /free | Free Invoice\n"
                "3 | p1 | c.com | / | Tool C\n"
                "4 | p1 | f.com | / | Tool F\n"
                "5 | p1 | g.com | / | Tool G\n"
                "## snow day calculator\n"
                "1 | p1 | snow.com | / | Snow Day\n"
                "2 | p1 | weather.com | /snow | Weather\n"
            )
        r = run_py("serp_table.py", ["cluster", serp_raw])
        assert r.returncode == 0 and "invoice maker, invoice generator" in r.stdout and "C2" in r.stdout, f"聚类失败: {r.stdout} {r.stderr}"
        print("[OK] serp_table.py cluster 重合度聚类测试通过")

        # 2. 构造完整合法 01-07 测试 gate5 / gate9 / html / init-tracking
        def write_tsv(name, rows, note=None):
            with open(os.path.join(td, name), "w", encoding="utf-8") as f:
                if note:
                    f.write(note + "\n")
                f.write("\t".join(schemas[name]) + "\n")
                for row in rows:
                    f.write("\t".join(row) + "\n")

        write_tsv("01-词根.tsv", [
            [f"root {i}", "独立卖家", "算尺寸", "US/en", "测试"] for i in range(1, 6)
        ])
        write_tsv("02-候选词.tsv", [
            ["invoice maker", "root 1", "谷歌趋势上升", "2026-11-27", "上升+200%"]
        ])
        write_tsv("03-初筛.tsv", [
            ["invoice maker", "invoice maker", "保留", "US", "无", "明确工具需求"]
        ])
        write_tsv("04-查量与新旧.tsv", [
            ["invoice maker", "invoice generator", "2400", "2.50", "Glasser", "老词", "持平", "是"],
            ["other tool", "", "300", "0.80", "Glasser", "新词", "上升", "否"],
        ])
        r5 = run_py("check_step.py", ["gate5", td, "--free"])
        assert r5.returncode == 0 and "GATE5_OK" in r5.stdout, f"gate5 失败: {r5.stdout} {r5.stderr}"

        write_tsv("05-前20与站龄.tsv", [
            [f"kw {i}", "Tool", "低：无广告", "2", "1", "0", "已排雷", f"C{i}"] for i in range(1, 6)
        ])
        write_tsv("06-对标站与收费.tsv", [
            ["a.com", "2026-06-01", "新站", "kw 1", "首页免费工具", "本事收费", "$9/月", "自然外链"]
        ])
        write_tsv("07-打分与挑刺.tsv", [
            ["kw 1", "测试词1", "老词", "2400", "2.50", "2", "2", "2", "1", "1", "8", "值得做一步小验证", "无明显硬伤", "值得做一步小验证", "约$150-$400/月"]
        ])
        r9 = run_py("check_step.py", ["gate9", td, "--free"])
        assert r9.returncode == 0 and "GATE9_OK" in r9.stdout, f"gate9 失败: {r9.stdout} {r9.stderr}"

        # 3. 反向测试：篡改总分必须被 gate9 拦截
        write_tsv("07-打分与挑刺.tsv", [
            ["kw 1", "测试词1", "老词", "2400", "2.50", "2", "2", "2", "1", "1", "9", "值得做一步小验证", "无", "值得做一步小验证", "约$150/月"]
        ])
        r9_bad = run_py("check_step.py", ["gate9", td, "--free"])
        assert r9_bad.returncode != 0 and "总分不一致" in r9_bad.stderr, f"门禁未拦截错误总分: {r9_bad.stderr}"

        # 恢复合法 07 测试 html 与 init-tracking
        write_tsv("07-打分与挑刺.tsv", [
            ["kw 1", "测试词1", "老词", "2400", "2.50", "2", "2", "2", "1", "1", "8", "值得做一步小验证", "无明显硬伤", "值得做一步小验证", "约$150-$400/月"]
        ])
        rh = run_py("check_step.py", ["html", td])
        assert rh.returncode == 0 and os.path.exists(os.path.join(td, "08-候选词全表.html")), f"html 失败: {rh.stderr}"
        rt = run_py("check_step.py", ["init-tracking", td])
        assert rt.returncode == 0 and os.path.exists(os.path.join(td, "10-立项追踪.tsv")), f"init-tracking 失败: {rt.stderr}"
        print("[OK] check_step.py gate5 / gate9(正向+反向拦截) / html / init-tracking 全部通过")


def check_dfs_status():
    r = run_py("dfs.py", ["status"])
    assert r.returncode == 0 and "STATUS:" in r.stdout, f"dfs.py status 失败: {r.stdout} {r.stderr}"
    print("[OK] dfs.py status 运行通过 ->", r.stdout.strip())


def main():
    rules = check_rules()
    check_py_compile()
    check_markdown_links()
    check_cluster_and_gates(rules)
    check_dfs_status()
    print("\nALL SELFTESTS PASSED.")


if __name__ == "__main__":
    main()
