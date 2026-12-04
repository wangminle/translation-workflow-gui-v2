/**
 * 统一端到端回归的浏览器侧（WBS 5.4）。由 scripts/e2e_regression.py 拉起一次性实例后运行，
 * 收编此前的三个探针：smoke-ui、verify-save-order、verify-unit-switch，
 * 并补上 Word 往返、人工标记、发布门禁、审计面板。每个场景都是断言，失败即非零退出。
 *
 * 环境变量由 e2e_regression.py 注入：WB_URL / WB_WID / WB_UNIT / WB_UNIT2_NAME /
 * WB_X / WB_Y / WB_W / WB_Z / WB_C / WB_O / WB_DOCX / WB_Y_MERGED / WB_C_MERGED / WB_RESULT /
 * WB_SHOTS / WB_HEADED / WB_GATE。
 */
import fs from 'node:fs';
import path from 'node:path';
import puppeteer from 'puppeteer-core';

const E = process.env;
const CHROME = E.WB_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const encodeUnit = (unit) => unit.split('/').map(encodeURIComponent).join('/');
const unitApi = '/workspaces/' + E.WB_WID + '/units/' + encodeUnit(E.WB_UNIT);
const unitUrl = E.WB_URL + '/w/' + E.WB_WID + '/' + encodeUnit(E.WB_UNIT);

const steps = [];
const pageErrors = [];
let page;

const api = (p) => page.evaluate(async (url) => {
  const resp = await fetch(url, { headers: { 'X-Actor': 'e2e-runner' } });
  return resp.json();
}, E.WB_URL + '/api/v1' + p);
const drafts = () => api(unitApi + '/drafts');
const draftOf = async (blockId) => (await drafts()).find((d) => d.block_id === blockId);

async function step(name, fn) {
  const started = Date.now();
  try {
    const detail = await fn();
    steps.push({ name, ok: true, ms: Date.now() - started, detail: detail ?? '' });
    console.log('  ✓', name, detail ? '— ' + detail : '');
  } catch (error) {
    const message = String((error && error.message) || error);
    steps.push({ name, ok: false, ms: Date.now() - started, error: message });
    console.log('  ✗', name, '—', message);
    throw error;
  }
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

async function openUnit(blockId, until = 'networkidle2') {
  await page.goto(unitUrl + (blockId ? '?block=' + encodeURIComponent(blockId) : ''),
    { waitUntil: until, timeout: 60000 });
  await page.waitForSelector('.cm-editor', { timeout: 30000 });
}

/** 在当前激活段的编辑器末尾打字，返回「等待草稿 PUT 成功」的 promise。 */
function typeAtEnd(text) {
  return (async () => {
    await page.click('.cm-content');
    await page.keyboard.down('Meta'); await page.keyboard.press('ArrowDown'); await page.keyboard.up('Meta');
    await page.keyboard.type(text);
  })();
}

const savedDraftOn = (target) => target.waitForResponse((resp) => resp.url().includes('/drafts/') &&
  resp.request().method() === 'PUT' && resp.status() === 200, { timeout: 20000 });
const savedDraft = () => savedDraftOn(page);

const cardCount = () => page.$$eval('[data-testid="exchange-proposal"]', (els) => els.length);

async function waitCards(n) {
  await page.waitForFunction((want) =>
    document.querySelectorAll('[data-testid="exchange-proposal"]').length === want, { timeout: 20000 }, n);
}

async function card(blockId) {
  const handle = await page.evaluateHandle((id) => [...document.querySelectorAll('[data-testid="exchange-proposal"]')]
    .find((el) => el.querySelector('[data-testid="exchange-proposal-block"]')?.textContent.trim() === id) || null, blockId);
  const element = handle.asElement();
  if (!element) throw new Error('找不到提案卡片 ' + blockId);
  return element;
}

async function clickIn(blockId, testId) {
  const target = await card(blockId);
  const button = await target.$(`[data-testid="${testId}"]`);
  if (!button) throw new Error(`卡片 ${blockId} 里没有 ${testId}`);
  await button.click();
}

async function main() {
  if (!E.WB_URL || !E.WB_WID || !E.WB_UNIT) throw new Error('缺少 WB_URL / WB_WID / WB_UNIT');
  const browser = await puppeteer.launch({
    executablePath: CHROME, headless: E.WB_HEADED === '1' ? false : 'new',
    args: ['--no-sandbox', '--lang=zh-CN'], defaultViewport: { width: 1440, height: 900 },
  });
  page = await browser.newPage();
  page.on('pageerror', (error) => pageErrors.push(error.message));
  const shot = (name) => page.screenshot({ path: path.join(E.WB_SHOTS, name) });

  try {
    await step('工作区加载', async () => {
      await openUnit();
      const rows = await page.$$eval('.block-row', (els) => els.length);
      assert(rows >= 4, `块行数不足：${rows}`);
      assert(pageErrors.length === 0, '页面脚本报错：' + pageErrors[0]);
      return `${rows} 块`;
    });

    await step('导出带修订位的校对 Word', async () => {
      await page.click('[data-testid="exchange-export-word"]');
      await page.waitForSelector('[data-testid="exchange-file"]', { timeout: 30000 });
      const href = await page.$eval('[data-testid="exchange-file"]', (el) => el.href);
      const base64 = await page.evaluate(async (url) => {
        const resp = await fetch(url, { headers: { 'X-Actor': 'e2e-runner' } });
        const buffer = await resp.arrayBuffer();
        let binary = '';
        const bytes = new Uint8Array(buffer);
        for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i]);
        return btoa(binary);
      }, href);
      fs.writeFileSync(path.join(E.WB_SHOTS, 'exported.docx'), Buffer.from(base64, 'base64'));
      return `${Math.round(base64.length * 0.75 / 1024)} KB`;
    });

    await step('导入前网页先改一段（制造冲突）', async () => {
      await openUnit(E.WB_Y);
      const saved = savedDraft();
      await typeAtEnd(' (web edit)');
      await saved;
      const draft = await draftOf(E.WB_Y);
      assert(draft && draft.text.endsWith(' (web edit)'), '网页草稿未保存');
    });

    await step('导入外部校对稿：改动只生成提案', async () => {
      const input = await page.$('[data-testid="exchange-word-file"]');
      await input.uploadFile(E.WB_DOCX);
      await waitCards(3);
      const conflict = await (await card(E.WB_Y)).evaluate((el) => ({
        badge: el.textContent.includes('网页已改'),
        disabled: el.querySelector('[data-testid="exchange-accept"]').disabled,
      }));
      assert(conflict.badge && conflict.disabled, '冲突提案应标「网页已改」且不能直接接受');
      const plain = await (await card(E.WB_X)).$eval('[data-testid="exchange-accept"]', (el) => el.disabled);
      assert(!plain, '无冲突提案应可直接接受');
      assert((await drafts()).every((d) => !d.text.includes(' E2E external ')), '导入不应直接写入任何外部改稿');
      await shot('exchange-import.png');
      return '3 条提案，导入后草稿未变';
    });

    await step('逐条采纳外部改稿（走草稿）', async () => {
      await clickIn(E.WB_X, 'exchange-accept');
      await waitCards(2);
      const draft = await draftOf(E.WB_X);
      assert(draft && draft.text.endsWith(` E2E external ${E.WB_X}.`) && draft.rev === 1,
        `采纳后草稿不符：${draft && draft.rev} ${draft && draft.text.slice(-30)}`);
      return `草稿第 ${draft.rev} 版`;
    });

    await step('冲突提案改后接受（人工合并文本）', async () => {
      await clickIn(E.WB_Y, 'exchange-edit');
      await page.waitForSelector('[data-testid="exchange-edit-text"]', { timeout: 10000 });
      const prefill = await page.$eval('[data-testid="exchange-edit-text"]', (el) => el.value);
      assert(prefill.endsWith(` E2E external ${E.WB_Y}.`), '改后接受的预填应为外部稿');
      await page.$eval('[data-testid="exchange-edit-text"]', (el, value) => {
        const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
        setter.call(el, value);
        el.dispatchEvent(new Event('input', { bubbles: true }));
      }, E.WB_Y_MERGED);
      await clickIn(E.WB_Y, 'exchange-apply');
      await waitCards(1);
      const draft = await draftOf(E.WB_Y);
      assert(draft && draft.text === E.WB_Y_MERGED && draft.rev >= 2, `合并后草稿不符：${draft && draft.rev}`);
      return `草稿第 ${draft.rev} 版`;
    });

    await step('驳回外部改稿不落草稿', async () => {
      await clickIn(E.WB_W, 'exchange-reject');
      await waitCards(0);
      await page.waitForFunction(() => document.body.textContent.includes('没有待处置的提案'), { timeout: 10000 });
      assert(!(await drafts()).some((d) => d.block_id === E.WB_W), '驳回后不应有草稿');
    });

    await step('打字后立刻切段：先存后切、不弹冲突', async () => {
      await openUnit(E.WB_Z);
      const saved = savedDraft();
      await typeAtEnd(' E2E save-order.');
      await saved;
      const rows = await page.$$('.block-row');
      await rows[0].click();
      await sleep(1500);
      assert(!(await page.$('.modal-panel')), '切段不应弹出冲突框');
      const draft = await draftOf(E.WB_Z);
      assert(draft && draft.text.endsWith(' E2E save-order.'), '切段前草稿未保存');
    });

    await step('长粘贴完整保存，光标停在粘贴尾部', async () => {
      await openUnit(E.WB_Z);
      const before = (await draftOf(E.WB_Z)).text;
      const pasted = ' ' + 'Long paste preserves every word in this passage. '.repeat(120) + 'End of paste.';
      await page.click('.cm-content');
      await page.keyboard.down('Meta'); await page.keyboard.press('ArrowDown'); await page.keyboard.up('Meta');
      const saved = savedDraft();
      await page.$eval('.cm-content', (el, text) => {
        const clipboardData = new DataTransfer();
        clipboardData.setData('text/plain', text);
        el.dispatchEvent(new ClipboardEvent('paste', { clipboardData, bubbles: true, cancelable: true }));
      }, pasted);
      await saved;
      assert((await draftOf(E.WB_Z)).text === before + pasted, '长粘贴后草稿有截断或错位');
      const withCaretProbe = savedDraft();
      await page.keyboard.type(' Cursor probe.');
      await withCaretProbe;
      assert((await draftOf(E.WB_Z)).text === before + pasted + ' Cursor probe.', '粘贴后光标没有停在尾部');
    });

    await step('打字后立刻切章：草稿先落库再离开', async () => {
      await openUnit(E.WB_Z);
      const saved = savedDraft();
      await typeAtEnd(' E2E unit-switch.');
      const switched = page.evaluate((name) => {
        const btn = [...document.querySelectorAll('.sidebar button')].find((b) => b.textContent.includes(name));
        if (!btn) return false;
        btn.click();
        return true;
      }, E.WB_UNIT2_NAME);
      assert(await switched, `侧栏找不到章「${E.WB_UNIT2_NAME}」`);
      await saved;
      await sleep(1200);
      const draft = await draftOf(E.WB_Z);
      assert(draft && draft.text.endsWith(' E2E unit-switch.'), '切章前草稿未保存');
      assert(!page.url().endsWith(encodeUnit(E.WB_UNIT)) && !page.url().includes('?' + 'block='),
        `切章后地址未变化：${page.url()}`);
    });

    await step('双标签页 409：后到者看到冲突框，手动合并后保存', async () => {
      const pageB = await browser.newPage();
      // 用请求拦截模拟「A 的保存请求在路上变慢」：A 先发 PUT，扣住不让它到服务端。
      await page.setRequestInterception(true);
      let held = null;
      const hold = (request) => {
        if (!held && request.url().includes('/drafts/') && request.method() === 'PUT') held = request;
        else request.continue();
      };
      page.on('request', hold);
      const heldOnce = new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('20s 内没有抓到 A 的保存请求')), 20000);
        const tick = setInterval(() => { if (held) { clearTimeout(timer); clearInterval(tick); resolve(); } }, 50);
      });
      try {
        await openUnit(E.WB_C);
        await pageB.goto(unitUrl + '?block=' + encodeURIComponent(E.WB_C),
          { waitUntil: 'networkidle2', timeout: 60000 });
        await pageB.waitForSelector('.cm-editor', { timeout: 30000 });
        await page.bringToFront();
        await typeAtEnd(' A second.');
        await heldOnce;
        // 标签页 B 以同一基线改稿并存成第 1 版；A 的请求随后才到服务端：必须 409，不能静默覆盖。
        await pageB.bringToFront();
        const savedB = savedDraftOn(pageB);
        await pageB.click('.cm-content');
        await pageB.keyboard.down('Meta'); await pageB.keyboard.press('ArrowDown'); await pageB.keyboard.up('Meta');
        await pageB.keyboard.type(' B first.');
        await savedB;
        await page.bringToFront();
        const refused = page.waitForResponse((resp) => resp.url().includes('/drafts/') &&
          resp.request().method() === 'PUT' && resp.status() === 409, { timeout: 20000 });
        held.continue();
        await refused;
        await page.waitForSelector('.modal-panel', { timeout: 10000 });
        const modalText = await page.$eval('.modal-panel', (el) => el.textContent);
        for (const label of ['保留磁盘版', '保留我的草稿并重绑基线', '手动合并并保存']) {
          assert(modalText.includes(label), `冲突框缺少处置项「${label}」`);
        }
        assert((await draftOf(E.WB_C)).text.endsWith(' B first.'), '后到者的保存不能覆盖先到者');
        await shot('conflict-modal.png');
        // 手动合并：两边的改动都保留。
        await page.$eval('.modal-panel textarea:not([readonly])', (el, value) => {
          const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
          setter.call(el, value);
          el.dispatchEvent(new Event('input', { bubbles: true }));
        }, E.WB_C_MERGED);
        const resolved = page.waitForResponse((resp) => resp.url().includes('/resolve') && resp.status() === 200,
          { timeout: 20000 });
        await page.evaluate(() => {
          [...document.querySelectorAll('.modal-panel button')]
            .find((b) => b.textContent.includes('手动合并并保存')).click();
        });
        await resolved;
        await sleep(800);
        assert(!(await page.$('.modal-panel')), '合并后冲突框应关闭');
        const draft = await draftOf(E.WB_C);
        assert(draft && draft.text === E.WB_C_MERGED && draft.rev >= 2, `合并后草稿不符：${draft && draft.rev}`);
        return `合并为第 ${draft.rev} 版`;
      } finally {
        page.off('request', hold);
        await page.setRequestInterception(false).catch(() => undefined);
        await pageB.close();
      }
    });

    await step('断网恢复：保存失败明示且不丢字，联网后补存', async () => {
      const failedPut = () => new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('断网后 20s 内没有发起保存请求')), 20000);
        const handler = (request) => {
          if (request.url().includes('/drafts/')) { clearTimeout(timer); page.off('requestfailed', handler); resolve(); }
        };
        page.on('requestfailed', handler);
      });
      await openUnit(E.WB_O);
      await page.setOfflineMode(true);
      const failed = failedPut();
      await typeAtEnd(' E2E offline.');
      await failed;
      await sleep(500);
      assert((await page.evaluate(() => document.body.textContent)).includes('保存失败'),
        '断网时必须明示「保存失败」，不能显示成已保存');
      await page.setOfflineMode(false);
      const saved = savedDraft();
      await page.click('.topbar');            // 失焦触发补存
      await saved;
      let draft = await draftOf(E.WB_O);
      assert(draft && draft.text.endsWith(' E2E offline.'), '联网后未补存');
      // 第二轮：断网打字后直接关掉标签页（崩溃 / 误关闭同理）→ 重新打开 → 浏览器缓存横幅 → 恢复草稿 → 落库。
      await page.setOfflineMode(true);
      const failedAgain = failedPut();
      await typeAtEnd(' unsynced.');
      await failedAgain;
      await sleep(500);
      await page.close();                 // 仍在断网状态：没有任何补存机会
      // 必须开在同一个浏览器上下文里，才能共享 IndexedDB 里缓存的未同步草稿。
      const reopened = await page.browserContext().newPage();
      await reopened.goto(unitUrl + '?block=' + encodeURIComponent(E.WB_O), { waitUntil: 'networkidle2', timeout: 60000 });
      page = reopened;
      page.on('pageerror', (error) => pageErrors.push(error.message));
      await page.waitForSelector('.cm-editor', { timeout: 30000 });
      await page.waitForFunction(() => document.body.textContent.includes('检测到浏览器缓存的未同步草稿'),
        { timeout: 15000 });
      const savedAgain = savedDraft();
      await page.evaluate(() => [...document.querySelectorAll('button')]
        .find((b) => b.textContent.trim() === '恢复草稿').click());
      await savedAgain;
      draft = await draftOf(E.WB_O);
      assert(draft && draft.text.endsWith(' E2E offline. unsynced.'), `恢复后草稿不符：${draft && draft.text.slice(-40)}`);
      return `恢复为第 ${draft.rev} 版`;
    });

    await step('人工标记后出现「补译」面板', async () => {
      await openUnit();
      const rows = await page.$$('.block-row');
      await rows[1].click();
      await sleep(500);
      const marked = page.evaluate(() => {
        const entry = document.querySelector('[data-testid="mark-entry"]');
        const btn = entry && [...entry.querySelectorAll('button')].find((b) => b.textContent.trim() === '漏译');
        if (!btn || btn.disabled) return false;
        btn.click();
        return true;
      });
      assert(await marked, '标记按钮不可用');
      await page.waitForSelector('.drawer-panel [data-testid="ai-panel"]', { timeout: 15000 });
      await shot('ai-panel.png');
    });

    if (E.WB_GATE === '1') {
      await step('发布门禁（真实流水线）', async () => {
        await page.goto(E.WB_URL + '/release/' + E.WB_WID, { waitUntil: 'networkidle2', timeout: 60000 });
        // 发布范围默认选中第一项后按钮才可用：等到按钮可用再点。
        await page.waitForFunction(() => [...document.querySelectorAll('button')]
          .some((b) => b.textContent.includes('运行门禁检查') && !b.disabled), { timeout: 30000 });
        const run = page.evaluate(() => {
          const btn = [...document.querySelectorAll('button')].find((b) => b.textContent.includes('运行门禁检查'));
          btn.click();
          return true;
        });
        assert(await run, '找不到「运行门禁检查」按钮');
        await page.waitForSelector('[data-gate-tool]', { timeout: 180000 });
        const summary = await page.$$eval('[data-gate-tool]', (els) => els.map((el) => el.getAttribute('data-gate-tool')));
        const text = await page.evaluate(() => document.body.textContent);
        const approve = await page.evaluate(() => {
          const btn = [...document.querySelectorAll('button')].find((b) => b.textContent.includes('批准签收'));
          return btn ? btn.disabled : null;
        });
        assert(summary.includes('release_gate') && summary.includes('approval'), `门禁分组不全：${summary}`);
        // 有 FAIL 时「批准签收」必须不可用；没有有效批准文件时「导出正式 Word」必须不可用。
        const failed = Number((text.match(/FAIL[^0-9]*(\d+)/) || [])[1] || 0);
        if (failed > 0) assert(approve === true, `门禁有 ${failed} 项 FAIL 时不应允许批准`);
        const exportWord = await page.evaluate(() => {
          const btn = [...document.querySelectorAll('button')].find((b) => b.textContent.includes('导出正式 Word'));
          return btn ? btn.disabled : null;
        });
        assert(exportWord === true, '没有批准文件时不应允许导出正式 Word');
        await shot('release-gate.png');
        return summary.join(', ');
      });
    }

    await step('审计面板与链完整性', async () => {
      await page.goto(E.WB_URL + '/audit', { waitUntil: 'networkidle2', timeout: 60000 });
      await page.waitForFunction(() => document.body.textContent.includes('审计链完整'), { timeout: 30000 });
      const text = await page.evaluate(() => document.body.textContent);
      assert(text.includes('word.decide'), '审计里应能看到 word.decide');
      await shot('audit.png');
      assert(pageErrors.length === 0, '页面脚本报错：' + pageErrors[0]);
    });

    await step('双皮肤与语言切换：编辑保焦、零额外保存请求、IME 离页恢复与持久化', async () => {
      await openUnit(E.WB_Z);
      // 上一步（人工标记）打开的抽屉会持久化在 workbench-ui，先按常规流程关闭遮罩再从顶栏换肤。
      if (await page.$('.drawer-panel')) {
        await page.keyboard.press('Escape');
        await page.waitForFunction(() => !document.querySelector('.drawer-panel'), { timeout: 5000 });
      }
      const initTheme = await page.evaluate(() => document.documentElement.getAttribute('data-theme'));
      assert(initTheme === 'light', `默认应为 light，实为 ${initTheme}`);

      // 编辑中指针点击换肤/语言：保焦、实例不重建、零额外保存写请求。
      // GET 轮询与顶栏开关无关，只观察草稿和阅读位置的 PUT/POST。
      await page.click('.cm-content');
      await page.keyboard.type('·已选语言保焦');
      const extraReqs = [];
      const onReq = (req) => {
        const path = new URL(req.url()).pathname;
        const isSave = ['PUT', 'POST'].includes(req.method())
          && path.includes('/api/v1/') && /\/(drafts|positions?)(\/|$)/.test(path);
        if (isSave) extraReqs.push(req.method() + ' ' + req.url());
      };
      await page.evaluate(() => { window.__e2eCm = document.querySelector('.cm-editor'); });

      // BUG-148 的精确复现：已有未落盘文本时点击当前已选语言，也不得 blur 或立即 PUT。
      page.on('request', onReq);
      try {
        await page.click('[data-testid="lang-zh"]');
        const afterSelected = await page.evaluate(() => ({
          selected: document.querySelector('[data-testid="lang-zh"]')?.getAttribute('aria-pressed'),
          sameCm: document.querySelector('.cm-editor') === window.__e2eCm,
          focused: Boolean(document.activeElement?.closest('.cm-editor')),
        }));
        assert(afterSelected.selected === 'true' && afterSelected.sameCm && afterSelected.focused,
          '点击已选语言导致编辑器失焦或重建');
        assert(extraReqs.length === 0, '点击已选语言触发了失焦保存：' + extraReqs.join(', '));
      } finally {
        page.off('request', onReq);
      }
      await savedDraft();

      page.on('request', onReq);
      try {
        await page.click('[data-testid="theme-toggle"]');
        await sleep(150);
        const afterToggle = await page.evaluate(() => ({
          theme: document.documentElement.getAttribute('data-theme'),
          stored: localStorage.getItem('workbench-theme'),
          sameCm: document.querySelector('.cm-editor') === window.__e2eCm,
          focused: Boolean(document.activeElement?.closest('.cm-editor')),
        }));
        assert(afterToggle.theme === 'night' && afterToggle.stored === 'night', '未切换并持久化夜读');
        assert(afterToggle.sameCm && afterToggle.focused, '编辑中换肤丢失焦点或重建编辑器');

        // 明确制造与控件无关的 Word/审核表 GET，验证它们不会进入保存请求断言。
        await Promise.all([
          api(unitApi + '/exchange/word/imports'),
          api(unitApi + '/exchange/sheet/imports'),
        ]);
        await page.click('[data-testid="lang-en"]');
        await sleep(100);
        const afterLanguage = await page.evaluate(() => ({
          selected: document.querySelector('[data-testid="lang-en"]')?.getAttribute('aria-pressed'),
          rootLang: document.documentElement.lang,
          sameCm: document.querySelector('.cm-editor') === window.__e2eCm,
          focused: Boolean(document.activeElement?.closest('.cm-editor')),
        }));
        assert(afterLanguage.selected === 'true' && afterLanguage.rootLang === 'en', '未切换到 English 或未同步 html lang');
        assert(afterLanguage.sameCm && afterLanguage.focused, '编辑中切换语言丢失焦点或重建编辑器');
        await page.click('[data-testid="lang-zh"]');
        assert((await page.evaluate(() => document.documentElement.lang)) === 'zh-CN', '恢复中文后 html lang 未同步');
        assert(extraReqs.length === 0, '换肤或语言切换触发了额外保存请求：' + extraReqs.join(', '));

        await page.setViewport({ width: 640, height: 900 });
        const narrow = await page.evaluate(() => ({
          compactVisible: getComputedStyle(document.querySelector('.engine-status-compact')).display !== 'none',
          statusText: document.querySelector('.engine-status-compact')?.textContent || '',
          themeInside: document.querySelector('[data-testid="theme-toggle"]').getBoundingClientRect().right <= innerWidth,
        }));
        await page.setViewport({ width: 1440, height: 900 });
        assert(narrow.compactVisible && narrow.statusText.length > 0, '640px 下引擎状态不可见');
        assert(narrow.themeInside, '640px 下换肤入口被挤出视口');
      } finally {
        page.off('request', onReq);
      }

      // 刷新后首屏保持夜读
      await page.reload({ waitUntil: 'networkidle2', timeout: 60000 });
      await page.waitForSelector('.cm-editor', { timeout: 30000 });
      assert((await page.evaluate(() => document.documentElement.getAttribute('data-theme'))) === 'night',
        '刷新后未保持夜读');

      // BUG-139：先经 SPA 导航建立前进历史（工作区 → 审计 → 后退回工作区），再以 CDP 启动真实组字并前进离开工作区
      await page.click('header nav a[href="/audit"]');
      await page.waitForFunction(() => location.pathname === '/audit', { timeout: 15000 });
      await page.goBack();
      await page.waitForSelector('.cm-editor', { timeout: 30000 });
      await page.click('.cm-content');
      const cdp = await page.createCDPSession();
      try {
        await cdp.send('Input.imeSetComposition', { text: 'nihao', selectionStart: 5, selectionEnd: 5 });
        await sleep(80);
        await page.goForward();
        await page.waitForFunction(() => location.pathname === '/audit', { timeout: 15000 });
        await page.click('[data-testid="theme-toggle"]');
        await sleep(100);
        const recovered = await page.evaluate(() => document.documentElement.getAttribute('data-theme'));
        assert(recovered === 'light', `组字中 SPA 前进离页后换肤失效，当前=${recovered}`);
      } finally {
        await cdp.detach().catch(() => undefined);
      }
      assert(pageErrors.length === 0, '页面脚本报错：' + pageErrors[0]);
      return 'light→night→English保焦→中文→reload→CDP组字前进离页恢复→light';
    });
  } finally {
    fs.writeFileSync(E.WB_RESULT, JSON.stringify({ steps, pageErrors }, null, 2));
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
