import puppeteer from 'puppeteer-core';
const url = 'http://127.0.0.1:8787/w/97bd3261cf33225eefa1/%E5%8D%B7%E4%B8%89/%E5%86%85%E5%BF%83%E6%B7%B1%E5%A4%84';
const browser = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: 'new', args: ['--no-sandbox'], defaultViewport: { width: 1440, height: 900 } });
const page = await browser.newPage();
await page.goto(url, { waitUntil: 'networkidle2' });
await page.waitForSelector('.block-row');
await page.keyboard.press('f');
await new Promise((r) => setTimeout(r, 1200));
const info = await page.evaluate(() => {
  const shell = document.querySelector('.workspace-shell');
  const main = document.querySelector('.workspace-main');
  const shellStyle = shell ? getComputedStyle(shell) : null;
  const mainRect = main ? main.getBoundingClientRect() : null;
  return {
    focus: shell?.getAttribute('data-focus'),
    columns: shellStyle?.gridTemplateColumns,
    shellWidth: shell?.getBoundingClientRect().width,
    mainWidth: mainRect?.width,
    bodyWidth: document.body.getBoundingClientRect().width,
    ratio: mainRect ? (mainRect.width * mainRect.height) / (window.innerWidth * window.innerHeight) : null,
  };
});
console.log(JSON.stringify(info));
await page.screenshot({ path: '/tmp/focus.png' });
await browser.close();
