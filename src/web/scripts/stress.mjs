/**
 * 1,000 块长章压测的浏览器侧（WBS 5.4）。由 scripts/stress_long_chapter.py 拉起一次性实例后运行，
 * 量：首屏可编辑耗时（冷 / 缓存）、切段延迟、滚动帧率与滚动位移、JS 堆与 DOM 节点曲线。
 *
 * 环境变量：WB_URL / WB_WID / WB_UNIT / WB_BLOCKS / WB_RESULT / WB_HEADED
 */
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const E = process.env;
const CHROME = E.WB_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const encodeUnit = (unit) => unit.split('/').map(encodeURIComponent).join('/');
const unitUrl = E.WB_URL + '/w/' + E.WB_WID + '/' + encodeUnit(E.WB_UNIT);
const unitApi = '/api/v1/workspaces/' + E.WB_WID + '/units/' + encodeUnit(E.WB_UNIT);
const blocks = Number(E.WB_BLOCKS || 1000);
const p95 = (values) => [...values].sort((a, b) => a - b)[Math.max(0, Math.ceil(values.length * 0.95) - 1)];

const browser = await puppeteer.launch({
  executablePath: CHROME, headless: E.WB_HEADED === '1' ? false : 'new',
  args: ['--no-sandbox', '--js-flags=--expose-gc', '--enable-precise-memory-info'],
  defaultViewport: { width: 1440, height: 900 },
});
const page = await browser.newPage();
const pageErrors = [];
page.on('pageerror', (error) => pageErrors.push(error.message));

async function measure() {
  await page.evaluate(() => window.gc());
  const metrics = await page.metrics();
  return {
    heapMb: metrics.JSHeapUsedSize / 1048576, nodes: metrics.Nodes,
    listeners: metrics.JSEventListeners, domRows: await page.$$eval('.block-row', (els) => els.length),
  };
}

const result = { blocks, pageErrors, screens: [], switchMs: [], passes: [], scroll: {} };
try {
  // ---- 首屏：冷（实例刚启动，装配缓存空）与缓存二次打开 ----
  for (const label of ['cold', 'cached']) {
    const started = Date.now();
    if (label === 'cold') await page.goto(unitUrl, { waitUntil: 'domcontentloaded', timeout: 120000 });
    else await page.reload({ waitUntil: 'domcontentloaded', timeout: 120000 });
    await page.waitForSelector('.cm-editor', { timeout: 120000 });
    const ms = Date.now() - started;
    const nav = await page.evaluate(() => {
      const entry = performance.getEntriesByType('navigation')[0];
      const api = performance.getEntriesByType('resource')
        .filter((r) => r.name.includes('/workspace')).map((r) => Math.round(r.duration));
      return { domContentLoaded: Math.round(entry.domContentLoadedEventEnd), workspaceApiMs: api };
    });
    result.screens.push({ label, ms, ...nav });
    console.log(`  首屏 ${label}：${ms} ms（DOMContentLoaded ${nav.domContentLoaded} ms，/workspace ${nav.workspaceApiMs} ms）`);
  }
  result.firstScreenMs = result.screens[0].ms;
  result.cachedScreenMs = result.screens[1].ms;
  result.domRows = await page.$$eval('.block-row', (els) => els.length);
  console.log(`  虚拟列表：DOM 里 ${result.domRows} 行 / 共 ${blocks + 1} 块`);

  // ---- 接口缓存二次打开耗时（浏览器内计时） ----
  result.workspaceCachedMs = await page.evaluate(async (url) => {
    const started = performance.now();
    const resp = await fetch(url, { headers: { 'X-Actor': 'stress' } });
    await resp.json();
    return Math.round(performance.now() - started);
  }, E.WB_URL + unitApi + '/workspace');

  // ---- 切段延迟：点下一行 → 该行编辑器出现 ----
  for (let i = 0; i < 30; i += 1) {
    const ms = await page.evaluate(() => new Promise((resolve) => {
      const rows = [...document.querySelectorAll('.block-row')].filter((r) => r.getAttribute('data-active') !== 'true');
      const target = rows[Math.min(1, rows.length - 1)];
      const started = performance.now();
      target.click();
      const tick = () => {
        if (target.getAttribute('data-active') === 'true' && target.querySelector('.cm-editor')) {
          resolve(performance.now() - started);
        } else requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    }));
    result.switchMs.push(Math.round(ms * 10) / 10);
  }
  // 前 5 次含首次挂载编辑器的开销，单独看；之后取 P50 / P95。
  const warmed = result.switchMs.slice(5);
  result.switchMsP50 = Math.round([...warmed].sort((a, b) => a - b)[Math.floor(warmed.length / 2)] * 10) / 10;
  result.switchMsP95 = Math.round(p95(warmed) * 10) / 10;
  console.log(`  切段：P50 ${result.switchMsP50} ms，P95 ${result.switchMsP95} ms（30 次）`);

  // ---- 滚动：三轮「到底再回顶」，每轮量帧间隔、长任务、滚动位移回跳，以及堆 / 节点 ----
  const scrollPass = () => page.evaluate(async (durationMs) => {
    const area = document.querySelector('.scroll-area');
    const intervals = []; const tops = []; let longTasks = 0;
    const observer = new PerformanceObserver((list) => { longTasks += list.getEntries().length; });
    try { observer.observe({ entryTypes: ['longtask'] }); } catch { /* 不支持则忽略 */ }
    const max = () => area.scrollHeight - area.clientHeight;
    const run = (from, to) => new Promise((resolve) => {
      const startTime = performance.now(); let last = startTime;
      const step = (now) => {
        const progress = Math.min(1, (now - startTime) / (durationMs / 2));
        area.scrollTop = from + (to - from) * progress;
        tops.push(area.scrollTop); intervals.push(now - last); last = now;
        if (progress < 1) requestAnimationFrame(step); else resolve();
      };
      requestAnimationFrame(step);
    });
    await run(0, max());
    const down = tops.length;
    await run(max(), 0);
    observer.disconnect();
    let backwardJumps = 0;
    for (let i = 1; i < down; i += 1) if (tops[i] < tops[i - 1] - 2) backwardJumps += 1;
    for (let i = down + 1; i < tops.length; i += 1) if (tops[i] > tops[i - 1] + 2) backwardJumps += 1;
    return { intervals, longTasks, backwardJumps };
  }, 8000);
  result.passes.push({ label: '加载后', ...(await measure()) });
  for (const label of ['第 1 轮', '第 2 轮', '第 3 轮']) {
    const stats = await scrollPass();
    const sorted = [...stats.intervals].sort((a, b) => a - b);
    const slow = stats.intervals.filter((v) => v > 50).length;
    const snapshot = await measure();
    result.passes.push({ label, ...snapshot, frames: stats.intervals.length, slowFrames: slow,
      slowFrameRatio: slow / stats.intervals.length, longTasks: stats.longTasks,
      backwardJumps: stats.backwardJumps,
      fps: Math.round(1000 / (stats.intervals.reduce((a, b) => a + b, 0) / stats.intervals.length)),
      p99FrameMs: Math.round(sorted[Math.floor(sorted.length * 0.99)] * 10) / 10 });
    const p = result.passes[result.passes.length - 1];
    console.log(`  滚动 ${label}：${p.fps} fps，>50ms 帧 ${slow}/${p.frames}，P99 ${p.p99FrameMs} ms，`
      + `长任务 ${p.longTasks}，回跳 ${p.backwardJumps}，堆 ${p.heapMb.toFixed(1)} MB，节点 ${p.nodes}`);
  }
  const first = result.passes[1]; const last = result.passes[result.passes.length - 1];
  result.heapGrowthMb = Math.round((last.heapMb - first.heapMb) * 10) / 10;
  result.nodeGrowth = last.nodes - first.nodes;
  result.backwardJumps = result.passes.slice(1).reduce((sum, p) => sum + p.backwardJumps, 0);
  result.slowFrameRatio = Math.max(...result.passes.slice(1).map((p) => p.slowFrameRatio));
  console.log(`  三轮滚动后：堆增长 ${result.heapGrowthMb} MB，节点增长 ${result.nodeGrowth}，累计回跳 ${result.backwardJumps}`);

  // ---- 章末打字：从敲键到编辑器里出现文本 ----
  const lastId = 'U01-P' + String(blocks + 1).padStart(4, '0');
  await page.goto(unitUrl + '?block=' + encodeURIComponent(lastId), { waitUntil: 'domcontentloaded', timeout: 120000 });
  const tailEditor = `#block-${lastId}[data-active="true"] .cm-content`;
  await page.waitForSelector(tailEditor, { timeout: 10000 });
  await page.click(tailEditor);
  await page.keyboard.down('Meta'); await page.keyboard.press('ArrowDown'); await page.keyboard.up('Meta');
  const typingStarted = Date.now();
  await page.keyboard.type(' stress tail.');
  result.typingMs = Date.now() - typingStarted;
  result.tailTextOk = await page.$eval(tailEditor, (editor) => editor.textContent.endsWith('stress tail.'));
  if (!result.tailTextOk) throw new Error(`Typing did not reach the end of ${lastId}`);
  console.log(`  章末打字 13 字符：${result.typingMs} ms，文本落位 ${result.tailTextOk}`);
  result.pageErrors = pageErrors;
} finally {
  fs.writeFileSync(E.WB_RESULT, JSON.stringify(result, null, 2));
  await browser.close();
}
if (pageErrors.length) {
  console.error('页面脚本报错：', pageErrors);
  process.exit(1);
}
