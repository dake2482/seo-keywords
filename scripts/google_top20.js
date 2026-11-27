// 在已登录谷歌的 google.com/search 页面运行：抓取前 20 自然结果、记录首屏 SERP 挤压信号并计数预警。
//
// 用法：
//   1. 运行整段脚本（挂到 window.googleTop20）。
//   2. await googleTop20('snow day calculator', 1, { gl: 'us', hl: 'en' })   // 只取第一页
//      await googleTop20('snow day calculator', 2, { gl: 'us', hl: 'en' })   // 补取第二页
//   3. 返回过长时分段读取：window.__googleTop20['词'].lines.slice(0, 8).join('\n')
async function googleTop20(query, pages, opts) {
  const gl = (opts && opts.gl) || 'us';
  const hl = (opts && opts.hl) || 'en';
  const isSearchHost = (h) => /^(www\.)?google\.[a-z]{2,3}(\.[a-z]{2})?$/.test(h);
  const shownUrl = (a) => {
    let box = a;
    let cite = null;
    for (let i = 0; i < 3 && box && !cite; i++) { cite = box.querySelector('cite'); box = box.parentElement; }
    if (!cite) return null;
    const parts = cite.textContent.replace(/\s+/g, ' ').trim().split(/\s*›\s*/);
    const host = parts[0].replace(/^https?:\/\//, '').replace(/\/.*$/, '').toLowerCase();
    if (!/^[a-z0-9.-]+\.[a-z]{2,}$/.test(host) || isSearchHost(host)) return null;
    return { host, path: '/' + parts.slice(1).join('/').replace(/\|/g, ' ') };
  };

  window.__googleTop20Count = window.__googleTop20Count || 0;
  const store = (window.__googleTop20 = window.__googleTop20 || {});
  let st = store[query];
  let todo;
  if (pages === 2 && st && st.done.includes('p1') && !st.done.includes('p2')) {
    todo = [['p2', 10]];
  } else {
    st = store[query] = { lines: ['## ' + query], seen: new Set(), rank: 0, done: [] };
    if (!/^(www\.)?google\.com$/.test(location.hostname)) {
      st.lines.push('!! 当前域名为 ' + location.hostname + '，非 google.com，结果和 AI 摘要可能与目标地区存在差异');
    }
    todo = pages === 1 ? [['p1', 0]] : [['p1', 0], ['p2', 10]];
  }

  for (const [page, start] of todo) {
    window.__googleTop20Count += 1;
    if (window.__googleTop20Count >= 30) {
      st.lines.push('!! 本轮谷歌请求已达 ' + window.__googleTop20Count + ' 次（≥30 上限），极易触发 429/验证码，请停止继续抓取');
    } else if (window.__googleTop20Count >= 22) {
      st.lines.push('!! 预警：本轮已发 ' + window.__googleTop20Count + ' 次谷歌请求（上限 30 次），请为滚雪球预留额度');
    }

    const url = '/search?q=' + encodeURIComponent(query).replace(/%20/g, '+') + '&gl=' + encodeURIComponent(gl) + '&hl=' + encodeURIComponent(hl) + (start ? '&start=' + start : '');
    const res = await fetch(url, { credentials: 'include' });
    if (res.url.includes('/sorry') || res.status !== 200) {
      st.lines.push('!! ' + page + ' 没取到：状态 ' + res.status + (res.url.includes('/sorry') ? '，出现人机验证（请用户手动点过）' : ''));
      break;
    }
    const html = await res.text();
    const doc = new DOMParser().parseFromString(html, 'text/html');

    if (page === 'p1') {
      const topAds = doc.querySelectorAll('#tads [data-text-ad], #tads .uEierd').length;
      const carousels = doc.querySelectorAll('g-scrolling-carousel').length;
      const hasPaa = doc.querySelectorAll('[data-initq], .related-question-pair').length > 0;
      st.lines.push(`# SERP结构摘要(p1, gl=${gl}, hl=${hl}): 顶部广告≈${topAds}, 横向轮播=${carousels}, 大家还问=${hasPaa ? '有' : '无'}（AI摘要须打开页面等4-5秒肉眼核对）`);
    }

    let got = 0, cited = 0, unread = 0;
    doc.querySelectorAll('#search a h3, #rso a h3, #botstuff a h3').forEach((h3) => {
      const a = h3.closest('a');
      if (!a) return;
      if (h3.closest('[data-initq], .related-question-pair, g-scrolling-carousel, [data-text-ad], #tads, #tadsb')) return;
      let u;
      try { u = new URL(a.getAttribute('href') || '', 'https://www.google.com'); } catch (e) { return; }
      let host, path, viaShown = false;
      if (isSearchHost(u.hostname)) {
        if (u.pathname === '/search') return;
        let real = null;
        if (u.pathname === '/url') {
          try { real = new URL(u.searchParams.get('q') || u.searchParams.get('url')); } catch (e) { real = null; }
        }
        if (real && !isSearchHost(real.hostname)) {
          host = real.hostname; path = real.pathname;
        } else {
          const s = shownUrl(a);
          if (!s) { unread += 1; return; }
          host = s.host; path = s.path; viaShown = true;
        }
      } else {
        host = u.hostname; path = u.pathname;
      }
      const key = host + path;
      if (st.seen.has(key)) return;
      st.seen.add(key);
      st.rank += 1; got += 1;
      if (viaShown) cited += 1;
      st.lines.push([st.rank, page, host.replace(/^www\./, ''), path, h3.textContent.trim().replace(/\s+/g, ' ')].join(' | '));
    });
    if (!got && unread) {
      st.lines.push('!! ' + page + ' 读到 ' + unread + ' 条但均被替换为密文跳转，请换用已登录谷歌的日常 Chrome');
    } else if (!got) {
      st.lines.push('!! ' + page + ' 未读到自然结果，网页长度 ' + html.length);
    } else if (unread) {
      st.lines.push('!! ' + page + ' 另有 ' + unread + ' 条无法识别网址');
    }
    if (cited) {
      st.lines.push('!! ' + page + ' 有 ' + cited + ' 条通过显示网址还原（路径可能不全），请首词核对');
    }
    st.done.push(page);
    await new Promise((r) => setTimeout(r, 2000 + Math.random() * 1500));
  }
  return st.lines.join('\n');
}
window.googleTop20 = googleTop20;
