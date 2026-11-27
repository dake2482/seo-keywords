# seo-keywords

面向英文（默认美国，支持 `US/UK/AU/CA/DE/JP` 多地区参数化）独立工具站、轻 SaaS、已有站扩内页及小游戏的机会词挖掘与立项验证 Agent Skill。

## 核心特性

- **十步结构化落盘 + 真门禁**：独立运行目录依次产出 `01`–`10` 固定 Schema 文件，`check_step.py` 强校验表头、日期、五项分范围并自动重算总分与分档，禁止跳步与空表豁免。
- **反幻觉真实数据底线**：谷歌前 20 排名仅认日常已登录 Chrome 浏览器（`google_top20.js` 带请求计数与首屏广告/轮播/PAA 摘要），严禁二手接口冒充，人机验证交由人工完成；支持 `$3.00` 付费熔断与 **0 押注明确劝退**。
- **三维竞争与 SERP 聚类**：结合搜索意图分类、首屏挤压度、Wayback 老域名与伪新站双层排雷，以及基于前 10 URL 重合度的自动聚类（`serp_table.py cluster`）防止关键词蚕食。
- **商业估算与复盘闭环**：10 分制打分搭配保守月收天花板粗算，输出 Mini Topic Cluster 最小主题集群方案，并生成 `10-立项追踪.tsv` 用于第 2/4/8/12 周 GSC 与收入复盘。
- **单源真相与本地缓存**：`config/rules.json` 统一管理表头、地区映射、同义词族、大站表与阈值；`whois_date.py` / `domain_check.py` 内置 14 天本地缓存。

## 目录结构

```text
.
├── SKILL.md                        # 主入口（触发条件、十步总览、打分与底线）
├── config/rules.json               # 单源配置文件
├── references/
│   ├── 01-schemas.md               # 01–10 产物 Schema 与门禁契约
│   ├── 02-discovery.md             # 词根产出、新词规律与多路发现
│   ├── 03-volume-and-freshness.md  # 查量通道、多地区参数、判新旧与极新词保护
│   ├── 04-serp-and-clustering.md   # 真实前 20、意图、首屏挤压度、排雷与聚类
│   └── 05-scoring-and-betting.md   # 打分、挑刺、月收粗算、Mini Topic Cluster 与追踪
└── scripts/
    ├── check_step.py               # status / gate5 / gate9 / html / init-tracking
    ├── dfs.py                      # DataForSEO / Glasser API + CLI 探测 + --geo 参数
    ├── serp_table.py               # domains / table / cluster
    ├── google_top20.js             # 真实前 20 抓取 + SERP 结构摘要 + 计数预警
    ├── whois_date.py               # 站龄查询（14 天本地缓存）
    ├── domain_check.py             # 候选域名五项检查
    ├── selftest.py                 # 离线一键自检
    └── ...                         # suggest / steam / appstore / playstore / trends 辅助脚本
```

## 快速安装与自检

将本仓库克隆或软链到工作区的 `.agents/skills/seo-keywords`（或全局 `~/.gemini/config/skills/seo-keywords`）：

```bash
python3 scripts/selftest.py
python3 scripts/dfs.py status
```

全部 Python 脚本仅依赖标准库，无需额外安装第三方依赖。
