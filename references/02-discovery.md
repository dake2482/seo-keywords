# 第 1–2 步细则：词根产出、新词规律与多路发现

配合 `SKILL.md` 第 1、2 步使用。目标不是凑词数，而是把**真实用户在搜的具体办事词、刚冒头的新玩法词与前排新站正在接的词**捞全。

## 一、按输入类型定词根（第 1 步）

| 输入类型 | 词根怎么出 | 必守规则 |
|---|---|---|
| **新模型 / 新产品 / 新硬件** | 名字全称、去版本号简称、公司+代号 + 后缀（`api / free / pricing / limit / quota / vs / alternative / prompt / calculator`）；同月竞品名也放 2–3 个 | 先搜一次名字排重名；AI 模型量多在名字与对比词，**新硬件相反**（`名字 + wallpaper / case / size` 量很大） |
| **一类工具 / 领域** | 拆具体动作与叫法（`generator / maker / calculator / converter / checker / resizer / template`）+ 限定（`no sign up / for <人群> / <格式>`）+ 头部产品 `alternative / vs` | `generator/maker/converter` 不单独当词根；领域跨 ≥3 行业时先选 1 个具体行业做深，其余写入下轮方向 |
| **一群人（职业/场景）** | 列这群人反复要办的 8–10 件具体事（算、换算、生成、核对、排版、导出），每事 2–3 种英文地道叫法 | 叫法从谷歌下拉、Reddit/X 帖子照抄，不自己中译英造词 |
| **一个对标新站 URL** | 读首页标题、导航栏、`/sitemap.xml` 与模板页，提炼它正在做的主词和场景词，再补竞品 `vs / alternative` | 适合顺藤摸瓜找“已被验证能排上去的词型” |
| **用户没给方向** | 先问一次；仍无方向则从 Product Hunt、Show HN、Hugging Face、Replicate/fal、Steam 新品榜、X 近 7 天高赞发布帖挑 5–8 个近 1 月新名字起跑 | 只收作者以外有人跟、有人问、有人做衍生工具的名字 |

## 二、第 2 步四路发现与必调脚本

1. **谷歌趋势 + 下拉联想（主路）**：
   - 用日常已登录 Chrome 打开 `https://trends.google.com/trends/explore?q=词根&geo=US&date=now%207-d&hl=zh-CN`（按目标地区切换 `geo=`；页面语言 `hl=` 与浏览器一致防自动翻译；不足 5 条改 `today%201-m`），运行 `scripts/trends_related.js` 读上升栏与热门栏前 10。
   - 新模型、新游戏、新硬件、刚发现的新玩法词必跑 `python3 scripts/suggest.py --az "词"`。
2. **大词前置扫前排新站导航与 Sitemap（防趋势上升栏空跑）**：
   - 输入已有大词（如 `ai video generator`、`invoice maker`）时，先看一次第一页，挑 2–3 个前排独立工具站或一年内新站，读顶部导航、「Templates / Effects / Tools」列表或 `/sitemap.xml`，把它们刚加的具体场景词抄进 `02-候选词.tsv` 并跑 `suggest.py`。
3. **社媒与垂直平台热度**：
   - **AI/新模型**：在 X 或 Reddit 搜近 7–30 天带 `prompt / generator / workflow / template / made with` 的高互动帖，提炼**模型之上的场景词**（模型名本身常被官网和大媒体占死，但衍生场景词能做独立产品）。
   - **游戏方向**：先跑 `python3 scripts/steam_check.py game "游戏名"` 或 `steam_check.py new --limit 25` 看实时在线人数、24h 峰值、评测数与词尾规律，再看 `itch.io/games/newest/platform-web`、`newgrounds.com/games/browse`。游戏词第 3 步不按“找品牌官网”划掉；周边词套 `wiki / build / tier list / calculator / seed / map / mod`。
   - **应用类方向**：跑 `python3 scripts/appstore_new.py "词"` 看近 2 月新上架应用数与应用名里正在抢的词。
4. **从真人抱怨里找（用户点名或第 7 步找差别时用）**：
   - 只认两类原帖：① **带条件求替代品**（具体产品名 + 换掉原因如涨价/停服/改坏 + 硬条件如不要订阅/离线/免登录）；② **平台里卡住的一步**（Shopify/Etsy/Notion/YouTube/Kindle 等平台的导出、批量改、去重、搬家、定时同步）。
   - 严禁只看搜索摘要猜正文，必须读到原帖全文；Reddit 打不开时改用 `appstore_reviews.py`、Shopify 评价页、Hacker News Algolia API、Discourse 论坛（`/search.json`）或请用户贴原帖。
   - 抱怨帖里直接提出来的词往往月搜不足 100，若量不够则保留**该人群/平台限定**向上扩 2–3 个词根（如保住 `etsy mockup`，不泛化到光秃秃的 `mockup generator`）。

## 三、新词窗口与常见规律（用于初筛与预期管理）

- **新模型窗口极短**：主词发布当月峰值常在 5 天内跌至 2 成，后缀词一年后衰减更猛。**临时抢注同名域名很难排上去，且有商标投诉风险；早有一个综合工具站、新东西一出加内页才稳。**
- **比追单个名字更稳的 4 类常青词型**：额度限制问句（`weekly limit / quota`）、订阅对比（`pro vs max / worth it`）、单型号价格计算器（`api price calculator`）、未发布型号提前占位（`release date`）。
- **社媒热 ≠ 有人搜**：高赞讨论帖不一定有办事搜索需求，必须经下拉/趋势/查量二次核验。
