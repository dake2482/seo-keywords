// 在已经打开的谷歌趋势对比页里运行：读页面上已经显示出来的逐期读数。不另发请求，不花钱。
// 用在没有付费工具、要比热度或者看曲线的时候。
//
// 用法（用浏览器工具的「运行页面脚本」）：
//   1. 浏览器打开对比页。一次最多 5 个词，用英文逗号隔开，最后一个放尺子词。hl 写成用户浏览器界面的语言，中文写 zh-CN：
//      https://trends.google.com/trends/explore?q=词1,词2,image%20splitter&geo=US&date=today%201-m&hl=zh-CN
//      看 12 个月的曲线把 date 换成 today%2012-m，看 5 年换成 today%205-y。
//   2. 等图出来，运行这一整段，再运行 trendsTable()。
//      有的浏览器工具每次运行互不相通，上一次定义的函数下一次找不到：这一段最后已经把它挂到 window 上，下一次照样能调。
//      结果比工具一次带得回的字数多（约 1000 字）时，它也存在 window.__trendsTableText 里，用 .slice(0, 900) 这样一段一段取。
//
// 输出每行：词 | 多少期 | 平均 | 最近 7 期平均 | 有读数的期数 | 逐期读数
// 后面一行是页面自己算的各词平均值，和上面的平均对得上才用。
// 以「!!」开头的行是提醒，要读。
//
// 两件事要知道：
//   - 只读页面上显示的。不要用脚本去调趋势页自己的数据接口：实测那样取回来的上升栏，和页面上看到的不是同一份。
//   - 读的是图下面那张给读屏软件用的数据表。谷歌趋势的页面在改版，读不到时会说明，那就照着图看。
function trendsTable() {
  const clean = (s) => String(s).replace(/[‎‏‪-‮]/g, '').trim();
  const kws = (new URL(location.href).searchParams.get('q') || '').split(',').map((s) => s.trim()).filter(Boolean);
  const tables = [...document.querySelectorAll('table')].map((t) => ({
    head: [...t.querySelectorAll('thead th')].map((x) => clean(x.textContent)),
    rows: [...t.querySelectorAll('tbody tr')].map((tr) => [...tr.querySelectorAll('td')].map((td) => clean(td.textContent))),
  }));
  const series = tables.find((t) => t.head[0] === 'x' && t.rows.length > 5);
  if (!kws.length || !series) {
    return '!! 页面上没读到逐期读数的表：图还没出来、被限了，或者页面改版了。等几秒再运行一次；还不行就照着图看';
  }
  // 「<1」是有人搜、但小到不足 1，记 0.5
  const num = (s) => (/</.test(s) ? 0.5 : Number(String(s).replace(/[^\d.]/g, '')) || 0);
  const avg = (a) => (a.length ? a.reduce((s, x) => s + x, 0) / a.length : 0);
  const n = series.rows.length;
  const cols = kws.map((k, i) => series.rows.map((r) => num(r[i + 1] === undefined ? '' : r[i + 1])));
  const lines = ['# 谷歌趋势页面上的读数｜' + n + ' 期，' + series.rows[0][0] + ' 到 ' + series.rows[n - 1][0] + '｜' + new Date().toISOString().slice(0, 10) + ' 读'];
  if (series.head.length - 1 !== kws.length) {
    lines.push('!! 网址里是 ' + kws.length + ' 个词，表里是 ' + (series.head.length - 1) + ' 列，对不上。重新打开页面再读');
  }
  kws.forEach((k, i) => {
    const v = cols[i];
    lines.push([k, n + ' 期', '平均 ' + avg(v).toFixed(1), '最近 7 期平均 ' + avg(v.slice(-7)).toFixed(1), '有读数的 ' + v.filter((x) => x > 0).length + ' 期', v.join(' ')].join(' | '));
  });
  const shown = tables.find((t) => t.rows.length === 1 && t.rows[0].length === kws.length + 1 && t.head[0] !== 'x');
  if (shown) lines.push('# 页面自己算的平均值：' + kws.map((k, i) => k + ' ' + shown.rows[0][i + 1]).join('，'));
  // 整组前面一段全是 0：量小的词，早些天的读数常常显示不出来
  let lead = 0;
  while (lead < n && cols.every((v) => v[lead] === 0)) lead += 1;
  if (lead >= 5 && lead < n) {
    lines.push('!! 前 ' + lead + ' 期所有词的读数都是 0，后面才有数。多半是量小、早些天显示不出来，不是这些词刚冒出来。新旧照 12 个月的曲线判');
  }
  if (kws.length > 1) {
    const ruler = avg(cols[kws.length - 1]);
    if (ruler > 0 && ruler < 10) {
      lines.push('!! 最后一个词（尺子）的平均读数只有 ' + ruler.toFixed(1) + '，不到 10：这一组里有量大的词把它压低了，折出来的量会差出很多倍，这一组不估量。把读数最高的词拿出去单独比');
    }
  }
  const out = lines.join('\n');
  window.__trendsTableText = out;
  return out;
}
// 挂到 window 上：有的浏览器工具每次运行互不相通，下一次照样能调
window.trendsTable = trendsTable;
