import puppeteer from 'puppeteer-core';
const wid = process.env.WB_WID || '97bd3261cf33225eefa1';
const unit = process.env.WB_UNIT || '卷三/章扉页';
const base = 'http://127.0.0.1:8787/w/' + wid + '/' + encodeURIComponent(unit);
const browser = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: 'new', args: ['--no-sandbox'], defaultViewport: { width: 1440, height: 900 } });
const page = await browser.newPage();
const calls = [];
page.on('response', async (resp) => {
  const url = resp.url();
  if (url.includes('/drafts/') && ['PUT', 'POST'].includes(resp.request().method())) {
    calls.push({ method: resp.request().method(), url: url.split('/drafts/')[1], status: resp.status() });
  }
});
await page.goto(base + '?block=P0001', { waitUntil: 'networkidle2', timeout: 60000 });
await page.waitForSelector('.cm-editor', { timeout: 30000 });
await page.click('.cm-content');
await page.keyboard.down('Meta'); await page.keyboard.press('ArrowDown'); await page.keyboard.up('Meta');
await page.keyboard.type(' Unit-switch probe.');
await page.evaluate(() => {
  const btn = [...document.querySelectorAll('.sidebar button')].find((b) => b.textContent.includes('扩大自己的心'));
  if (btn) btn.click();
});
await new Promise((r) => setTimeout(r, 2500));
const url = page.url();
const drafts = await page.evaluate(async (u) => {
  const resp = await fetch(u);
  return resp.json();
}, '/api/v1/workspaces/' + wid + '/units/' + encodeURIComponent(unit) + '/drafts');
console.log('url changed', url.includes('%E6%89%A9%E5%A4%A7') || url.includes('扩大'));
console.log('switch calls', JSON.stringify(calls));
console.log('draft saved', drafts.map((d) => [d.block_id, d.text.endsWith('Unit-switch probe.')]));
await browser.close();
