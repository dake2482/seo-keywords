// 在已经打开的谷歌趋势页面里运行：把「相关查询」这一块一页一页翻完，读出全部条目。不另发请求，不花钱。
// 用在没有付费工具、要看一个词根的上升栏的时候。页面上一次只显示 5 条，这段脚本替你点「下一页」。
//
// 用法（用浏览器工具的「运行页面脚本」）：
//   1. 浏览器打开这个词根的页面。hl 写成用户浏览器界面的语言，中文写 zh-CN：
//      https://trends.google.com/trends/explore?q=词根&geo=US&date=now%207-d&hl=zh-CN
//      过去 30 天把 date 换成 today%201-m。一次也可以放几个词根，用英文逗号隔开，最多 5 个。
//      页面的语言和浏览器一样，浏览器就不会去自动翻译，读到的词才是英文原文。
//   2. 等页面出来，运行这一整段，再运行 await trendsRelated()。
//      有的浏览器工具每次运行互不相通，上一次定义的函数下一次找不到：这一段最后已经把它挂到 window 上，下一次照样能调。
//      结果比工具一次带得回的字数多（约 1000 字）时，它也存在 window.__trendsRelatedText 里，
//      用 window.__trendsRelatedText.slice(0, 900)、.slice(900, 1800) 一段一段取，不用再翻一遍页。
//
// 输出：每个词根一段，以「## 词根」开头，写明读的是哪一栏；下面一行一条：查询词，括号里是页面上显示的涨幅或热度。
// 词根太小、页面上没有相关查询的，照样有一段，写「没有相关查询」。
// 页面默认显示的是上升栏。要读热门栏：在这一块右上角的下拉里切过去，再运行一次。
// 以「!!」开头的行是提醒，要读。
//
// 两件事要知道：
//   - 只读页面上已经加载好的，只是替人翻页。不要用脚本去调趋势页自己的数据接口：实测那样取回来的上升栏，和页面上看到的不是同一份。
//   - 靠的是现在这一版页面的结构。谷歌趋势的页面在改版，读不到时会说明，那就在页面上自己翻着看。
async function trendsRelated() {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const roots = (new URL(location.href).searchParams.get('q') || '').split(',').map((s) => s.trim()).filter(Boolean);
  const lines = [];
  // 页面写明自己不是中文、日文、韩文，正文里却有一大堆这些字：是浏览器把页面自动翻译了
  const lang = document.documentElement.lang || '';
  const cjk = (document.body.innerText.match(/[぀-ヿ㐀-鿿가-힯]/g) || []).length;
  if (!/^(zh|ja|ko)/i.test(lang) && cjk > 30) {
    lines.push('!! 这个页面被浏览器自动翻译了。下面的词里，普通的词会被翻掉、不是原文，这一次不能用。把网址里的 hl 换成浏览器界面的语言，重新打开再读');
  }
  // 页面上几块列表长得一样，靠每一条的链接分：相关查询的链接带着另一个查询词；
  // 相关主题的是 /m/、/g/ 开头的编号；按地区的那几块，链接里没有查询词；一条都没有的是空的。
  const kindOf = (w) => {
    if (!w.querySelector('.item')) return 'empty';
    const a = w.querySelector('.item a[href]');
    // 有条目、条目上没有链接的，是按地区排的那一块
    if (!a) return 'other';
    let q = '';
    try { q = new URL(a.getAttribute('href'), location.href).searchParams.get('q') || ''; } catch (e) { return 'other'; }
    if (!q) return 'other';
    return /^\/[mg]\//.test(q) ? 'topics' : 'queries';
  };
  // 每个词根在页面上有自己的一块相关查询。词根太小、没有相关查询的，那一块也在，只是空的。
  // 所以按块的位置对词根，空的块也占一个位置：中间有一个词根是空的，后面的才不会标错。
  const findSlots = () => {
    let s = [...document.querySelectorAll('widget[type="fe_related_queries"]')].filter((w) => ['queries', 'empty'].includes(kindOf(w)));
    // 只有一个词根的页面上，前面还有一块相关主题，它空着的时候也会被算进来：相关查询是最后那一块
    if (roots.length === 1 && s.length > 1) s = [s[s.length - 1]];
    return s;
  };
  let slots = findSlots();
  // 有空的块，可能只是还没加载出来：等一会儿再认一次
  if (slots.some((w) => kindOf(w) === 'empty')) { await sleep(2500); slots = findSlots(); }
  const byPlace = slots.length === roots.length && slots.some((w) => kindOf(w) === 'queries');
  if (!byPlace) {
    // 页面的结构对不上：退回去只认有条目的块，按先后对词根，中间有空的词根时会标错
    slots = [...document.querySelectorAll('widget')].filter((w) => kindOf(w) === 'queries');
  }
  if (!slots.length) {
    lines.push('!! 页面上没读到相关查询这一块：还没加载出来、这个词根太小没有相关查询、被限了，或者页面改版了。等几秒再运行一次；还不行就在页面上自己看');
    return lines.join('\n');
  }
  for (let b = 0; b < slots.length; b++) {
    const w = slots[b];
    const name = roots[b] || '第 ' + (b + 1) + ' 块';
    if (kindOf(w) === 'empty') {
      lines.push('## ' + name + '｜没有相关查询：页面上这个词根的这一块是空的，多半是词根太小');
      continue;
    }
    const sel = w.querySelector('md-select');
    const column = sel ? sel.innerText.trim().split('\n')[0].trim() : '';
    const prev = w.querySelector('button[aria-label="Previous"]');
    for (let k = 0; k < 8 && prev && !prev.disabled; k++) { prev.click(); await sleep(300); }
    const got = [];
    for (let page = 0; page < 8; page++) {
      w.querySelectorAll('.item').forEach((it) => {
        const p = it.innerText.split('\n').map((s) => s.trim()).filter(Boolean);
        if (p[1]) got.push(p[1] + '（' + (p[2] || '') + '）');
      });
      const next = w.querySelector('button[aria-label="Next"]');
      if (!next || next.disabled) break;
      next.click();
      await sleep(600);
    }
    lines.push('## ' + name + '｜这一栏：' + (column || '没读到是哪一栏') + '｜' + got.length + ' 条');
    got.forEach((g) => lines.push(g));
  }
  if (!byPlace && slots.length !== roots.length) {
    lines.push('!! 网址里是 ' + roots.length + ' 个词根，页面上读到 ' + slots.length + ' 块相关查询，对不上：页面的结构和脚本认的不一样，没法按位置对词根。上面的段标题可能对错了词根，在页面上核一下');
  }
  const out = lines.join('\n');
  window.__trendsRelatedText = out;
  return out;
}
// 有的浏览器工具每次运行互不相通，上一次定义的函数下一次就找不到了：挂到 window 上，下一次照样能调
window.trendsRelated = trendsRelated;
