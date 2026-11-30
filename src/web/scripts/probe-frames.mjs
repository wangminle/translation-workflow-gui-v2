import puppeteer from 'puppeteer-core';
const url = 'http://127.0.0.1:8787/w/97bd3261cf33225eefa1/%E5%8D%B7%E4%B8%89/%E5%86%85%E5%BF%83%E6%B7%B1%E5%A4%84';
const browser = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: 'new', args: ['--no-sandbox'], defaultViewport: { width: 1440, height: 900 } });
const page = await browser.newPage();
await page.goto(url, { waitUntil: 'networkidle2' });
await page.waitForSelector('.block-row');
const rows = await page.$$('.block-row');
await rows[1].click();
await new Promise((r) => setTimeout(r, 600));
await page.evaluate(() => {
  window.__frames = [];
  let last = performance.now();
  const tick = (t) => {
    window.__frames.push(t - last); last = t;
    if (window.__frames.length < 2000) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
});
await page.click('.cm-content');
await page.keyboard.down('Meta'); await page.keyboard.press('ArrowDown'); await page.keyboard.up('Meta');
await page.keyboard.type(' Frame probe sentence with ordinary words and punctuation.'.repeat(10));
await new Promise((r) => setTimeout(r, 3000));
const stats = await page.evaluate(() => {
  const frames = (window.__frames || []).filter((x) => x > 0);
  const sorted = [...frames].sort((a, b) => a - b);
  return {
    frames: frames.length,
    avg: frames.reduce((a, b) => a + b, 0) / Math.max(1, frames.length),
    p95: sorted[Math.floor(sorted.length * 0.95)] || 0,
    max: sorted[sorted.length - 1] || 0,
    over16: frames.filter((x) => x > 16.7).length,
    over33: frames.filter((x) => x > 33.4).length,
    editorMax: (window.__editorPerf || []).reduce((a, b) => Math.max(a, b), 0),
  };
});
console.log(JSON.stringify(stats));
await browser.close();
