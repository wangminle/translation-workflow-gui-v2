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
await page.keyboard.type(' Save-order probe.');
const rows = await page.$$('.block-row');
await rows[0].click();
await new Promise((r) => setTimeout(r, 2200));
const conflict = await page.evaluate(() => Boolean(document.querySelector('.modal-panel')));
const truth = await page.$eval('.truthbar', (el) => el.textContent);
console.log('switch calls', JSON.stringify(calls));
console.log('conflict', conflict);
console.log('truth', truth);

calls.length = 0;
await page.goto(base + '?block=P0001', { waitUntil: 'networkidle2', timeout: 60000 });
await page.waitForSelector('.cm-editor', { timeout: 30000 });
await page.click('.cm-content');
await page.keyboard.down('Meta'); await page.keyboard.press('ArrowDown'); await page.keyboard.up('Meta');
await page.keyboard.type(' Confirm-order probe.');
await page.evaluate(() => {
  const btn = [...document.querySelectorAll('button')].find((b) => b.textContent.includes('确认本段'));
  if (btn) btn.click();
});
await new Promise((r) => setTimeout(r, 2200));
const result = await page.evaluate(async (u) => {
  const resp = await fetch(u);
  return resp.json();
}, '/api/v1/workspaces/' + wid + '/units/' + encodeURIComponent(unit) + '/workspace');
const block = result.blocks.find((b) => b.id === 'P0001');
console.log('confirm calls', JSON.stringify(calls));
console.log('confirmed', block.confirmed, block.state, block.stale_reasons);
await browser.close();
