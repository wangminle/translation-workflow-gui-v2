import puppeteer from 'puppeteer-core';
const url = 'http://127.0.0.1:8787/w/97bd3261cf33225eefa1/%E5%8D%B7%E4%B8%89/%E5%86%85%E5%BF%83%E6%B7%B1%E5%A4%84';
const browser = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: 'new', args: ['--no-sandbox'], defaultViewport: { width: 1440, height: 900 } });
const page = await browser.newPage();
page.on('pageerror', (e) => console.log('PAGEERROR', e.message));
await page.goto(url, { waitUntil: 'networkidle2', timeout: 60000 });
await page.waitForSelector('.block-row', { timeout: 30000 });
const rows = await page.$$('.block-row');
await rows[1].click();
await new Promise((r) => setTimeout(r, 900));
await page.click('.cm-content');
await page.keyboard.down('Meta'); await page.keyboard.press('ArrowDown'); await page.keyboard.up('Meta');
await page.keyboard.type(' (UI check)');
await new Promise((r) => setTimeout(r, 2600));
const truth = await page.$eval('.truthbar', (el) => el.textContent);
console.log('truth', truth);
const draftTail = await page.evaluate(async (u) => {
  const resp = await fetch(u);
  const data = await resp.json();
  return data.map((d) => [d.block_id, d.rev, d.text.slice(-30)]);
}, '/api/v1/workspaces/97bd3261cf33225eefa1/units/' + encodeURIComponent('卷三/内心深处') + '/drafts');
console.log('drafts', JSON.stringify(draftTail));
await page.click('.topbar');
await page.keyboard.press('x');
await new Promise((r) => setTimeout(r, 1200));
console.log('drawer', Boolean(await page.$('.drawer-panel')));
await page.screenshot({ path: '/tmp/workspace-drawer.png' });
// reject first opinion with reason
const clicked = await page.evaluate(() => {
  const btns = [...document.querySelectorAll('.drawer-panel button')];
  const btn = btns.find((b) => b.textContent.trim() === '不同意');
  if (!btn) return false;
  btn.click();
  return true;
});
console.log('clicked reject', clicked);
await new Promise((r) => setTimeout(r, 500));
const area = await page.$('.drawer-panel textarea');
if (area) { await area.click(); await page.keyboard.type('UI 测试：保留原译'); }
const confirmed = await page.evaluate(() => {
  const btns = [...document.querySelectorAll('.drawer-panel button')];
  const btn = btns.find((b) => b.textContent.trim() === '不同意' && b.closest('.mt-2'));
  if (!btn) return false;
  btn.click();
  return true;
});
console.log('submitted reject', confirmed);
await new Promise((r) => setTimeout(r, 1500));
await page.screenshot({ path: '/tmp/workspace-decision.png' });
await browser.close();
