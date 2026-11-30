import puppeteer from 'puppeteer-core';
const url = 'http://127.0.0.1:8787/w/97bd3261cf33225eefa1/%E5%8D%B7%E4%B8%89/%E5%86%85%E5%BF%83%E6%B7%B1%E5%A4%84';
const browser = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: 'new', args: ['--no-sandbox'], defaultViewport: { width: 1440, height: 900 } });
const page = await browser.newPage();
const started = Date.now();
await page.goto(url, { waitUntil: 'networkidle2', timeout: 60000 });
await page.waitForSelector('.block-row', { timeout: 30000 });
const firstPaintMs = Date.now() - started;
const rows = await page.$$('.block-row');
await rows[1].click();
await new Promise((r) => setTimeout(r, 600));
await page.click('.cm-content');
await page.keyboard.down('Meta'); await page.keyboard.press('ArrowDown'); await page.keyboard.up('Meta');
const text = ' The quick brown fox jumps over the lazy dog and keeps running.'.repeat(9);
await page.keyboard.type(text);
await new Promise((r) => setTimeout(r, 2600));
const perf = await page.evaluate(() => {
  const values = (window.__editorPerf || []).slice(-500);
  const sorted = [...values].sort((a, b) => a - b);
  return {
    count: values.length,
    avg: values.reduce((a, b) => a + b, 0) / Math.max(1, values.length),
    p95: sorted[Math.floor(sorted.length * 0.95)] || 0,
    max: sorted[sorted.length - 1] || 0,
  };
});
const area = await page.evaluate(() => {
  const rect = document.querySelector('.workspace-main').getBoundingClientRect();
  return { ratio: (rect.width * rect.height) / (window.innerWidth * window.innerHeight), width: rect.width, height: rect.height };
});
await page.click('.topbar');
await page.keyboard.press('f');
await new Promise((r) => setTimeout(r, 500));
const focused = await page.evaluate(() => {
  const rect = document.querySelector('.workspace-main').getBoundingClientRect();
  return { ratio: (rect.width * rect.height) / (window.innerWidth * window.innerHeight), width: rect.width };
});
console.log(JSON.stringify({ firstPaintMs, perf, area, focused }, null, 2));
await browser.close();
