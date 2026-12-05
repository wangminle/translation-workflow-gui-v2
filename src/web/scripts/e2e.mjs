/**
 * 统一端到端回归的浏览器侧（WBS 5.4）。由 scripts/e2e_regression.py 拉起一次性实例后运行，
 * 收编此前的三个探针：smoke-ui、verify-save-order、verify-unit-switch，
 * 并补上 Word 往返、人工标记、发布门禁、审计面板。每个场景都是断言，失败即非零退出。
 *
 * 环境变量由 e2e_regression.py 注入：WB_URL / WB_WID / WB_UNIT / WB_UNIT2_NAME /
 * WB_X / WB_Y / WB_W / WB_Z / WB_C / WB_O / WB_S / WB_DOCX / WB_Y_MERGED / WB_C_MERGED / WB_RESULT /
 * WB_SHOTS / WB_HEADED / WB_GATE。其中 WB_S 专供右侧英文栏的步骤切换场景。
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
  // 呈现模式是持久化的：上一个场景停在「审阅修订」时，重新打开的页面是只读的、没有编辑器，先切回无审阅。
  await page.waitForSelector('[data-testid="step-bar"]', { timeout: 30000 });
  if (await page.$eval('[data-testid="step-bar"]', (el) => el.dataset.mode) !== 'clean') {
    await page.click('[data-testid="step-mode-clean"]');
  }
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

    // ================= 右侧英文栏：Step 1～4 与审阅成品 =================
    const barState = () => page.evaluate(() => {
      const bar = document.querySelector('[data-testid="step-bar"]');
      return {
        step: bar?.dataset.step ?? '', mode: bar?.dataset.mode ?? '',
        hint: document.querySelector('[data-testid="step-hint"]')?.textContent ?? '',
      };
    });
    const waitBar = (step, mode) => page.waitForFunction((want) => {
      const bar = document.querySelector('[data-testid="step-bar"]');
      return bar && bar.dataset.step === want.step && bar.dataset.mode === want.mode;
    }, { timeout: 15000 }, { step, mode });
    const clickTab = async (key) => {
      await page.click(`[data-testid="step-tab-${key}"]`);
      await waitBar(key, (await barState()).mode);
    };
    const noPopover = () => page.waitForFunction(() => !document.querySelector('[data-testid="step-popover"]'), { timeout: 5000 });
    const closeDrawer = async () => {
      if (await page.$('.drawer-panel')) {
        await page.keyboard.press('Escape');
        await page.waitForFunction(() => !document.querySelector('.drawer-panel'), { timeout: 5000 });
      }
    };
    /** 等到页面不再提示未同步修改（自动保存最迟在停止输入 800ms 后发出）。 */
    const settleDraft = async () => {
      await sleep(300);
      await page.waitForFunction(() => !/有未同步修改|保存中/.test(document.body.textContent), { timeout: 20000 });
    };
    const STEP_KEYS = ['step1', 'step2', 'step3', 'step4'];
    let available = [];
    let markedStep = '';

    await step('步骤控制条：标签可用性与后端一致，Step 1～4 一律只读', async () => {
      await openUnit(E.WB_S);
      await closeDrawer();
      const workspace = await api(unitApi + '/workspace');
      available = workspace.available_steps || [];
      const tabs = await page.$$eval('[data-testid^="step-tab-"]', (els) => Object.fromEntries(
        els.map((el) => [el.dataset.step, { disabled: el.disabled, selected: el.getAttribute('aria-selected') }])));
      for (const key of [...STEP_KEYS, 'final']) {
        const want = key !== 'final' && !available.includes(key);
        assert(tabs[key] && tabs[key].disabled === want,
          `标签 ${key} 的可用性与后端不一致：disabled=${tabs[key] && tabs[key].disabled}，available=${JSON.stringify(available)}`);
      }
      assert(tabs.final.selected === 'true', '默认选中的应是审阅成品');
      // 对齐确认版原型：1440px 下五个标签与模式开关同一行，提示条在下一行；「审阅成品」带绿色底。
      const layout = await page.evaluate(() => {
        const centre = (selector) => {
          const rect = document.querySelector(selector).getBoundingClientRect();
          return (rect.top + rect.bottom) / 2;
        };
        const finalTab = document.querySelector('[data-testid="step-tab-final"]');
        return {
          sameRow: Math.abs(centre('.step-tabs') - centre('.step-segment')) < 2,
          hintBelow: centre('.step-hint') > centre('.step-tabs'),
          tinted: getComputedStyle(finalTab).backgroundColor !== 'rgba(0, 0, 0, 0)' && finalTab.getAttribute('aria-selected') === 'true',
          label: document.querySelector('[data-testid="step-tab-step3"]').textContent,
        };
      });
      assert(layout.sameRow && layout.hintBelow, `控制条布局与原型不符：${JSON.stringify(layout)}`);
      assert(layout.tinted, `「审阅成品」标签应有绿色底：${JSON.stringify(layout)}`);
      assert(layout.label === 'Step 3', `标签应只写序号，实为「${layout.label}」`);
      const start = await barState();
      assert(start.step === 'final' && start.mode === 'clean', `默认应为审阅成品 + 无审阅，实为 ${start.step}/${start.mode}`);
      assert(start.hint.includes('审阅成品（可编辑草稿）'), '提示条未说明当前为可编辑草稿：' + start.hint);
      const visited = [];
      for (const key of STEP_KEYS) {
        if (!available.includes(key)) continue;
        await clickTab(key);
        assert(!(await page.$('.cm-editor')), `${key} 下不应有编辑器`);
        assert(!(await page.$('.en-col [contenteditable="true"]')), `${key} 下正文不可写`);
        const seen = await barState();
        assert(seen.hint.startsWith('当前视图：Step'), `${key} 的提示条不符：${seen.hint}`);
        visited.push(key);
      }
      // 旧的 Step 3 / Step 4 孤立按钮已经收口，不再出现在工具栏里。
      assert(!(await page.evaluate(() => [...document.querySelectorAll('.workspace-main > div:first-child button')]
        .some((b) => /^(审前 Step3|当前有效稿)$/.test(b.textContent.trim())))), '工具栏不应再有旧的 Step 3 / Step 4 按钮');
      await clickTab('final');
      await page.waitForSelector('.cm-editor', { timeout: 15000 });
      return `后端可用步骤 ${available.join(',') || '无'}；${visited.length} 档逐一点击均为只读`;
    });

    await step('无审阅：只以下划线标注改动，悬停微亮不弹窗，双击弹差异浮层、Esc 关闭', async () => {
      let found = null;
      for (const key of ['step4', 'step3', 'step2']) {
        if (!available.includes(key)) continue;
        await clickTab(key);
        const counts = await page.evaluate(() => ({
          marks: document.querySelectorAll('.step-mark').length,
          anchors: document.querySelectorAll('.step-anchor').length,
          del: document.querySelectorAll('.step-del').length,
          ins: document.querySelectorAll('.step-ins').length,
        }));
        assert(counts.del === 0 && counts.ins === 0, `${key} 的无审阅模式出现了删除线或新文块`);
        if (counts.marks || counts.anchors) { found = { key, ...counts }; break; }
      }
      assert(found, 'Step 2～4 都没有任何改动标记，无法验证浮层');
      markedStep = found.key;
      const target = await page.$('.step-mark, .step-anchor');
      await target.hover();
      await sleep(450);
      assert(!(await page.$('[data-testid="step-popover"]')), '悬停不应弹出浮层');
      const hover = await target.evaluate((el) => getComputedStyle(el).backgroundColor);
      assert(hover !== 'rgba(0, 0, 0, 0)', '悬停应有微亮底色');
      await target.click({ count: 2 });
      await page.waitForSelector('[data-testid="step-popover"]', { timeout: 10000 });
      await sleep(300);                       // 等淡入动画走完再截图
      // 双击选中的片段带选中底色（取皮肤里的 --selection-bg）。
      const selected = await target.evaluate((el) => {
        const probe = document.createElement('span');
        probe.style.background = 'var(--selection-bg)';
        document.body.appendChild(probe);
        const want = getComputedStyle(probe).backgroundColor;
        probe.remove();
        return { picked: el.dataset.selected, bg: getComputedStyle(el).backgroundColor, want };
      });
      assert(selected.picked === 'true' && selected.bg === selected.want,
        `双击的片段应有选中底色：${JSON.stringify(selected)}`);
      assert(selected.bg !== 'rgba(0, 0, 0, 0)', `双击的片段选中底色是透明的：${JSON.stringify(selected)}`);
      // DOMRect 的属性在原型上，跨进程序列化会丢：先摊平成普通对象。
      const pop = await page.$eval('[data-testid="step-popover"]', (el) => {
        const rect = el.getBoundingClientRect();
        return { text: el.textContent, rect: { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom } };
      });
      assert(/U\d+-P\d+/.test(pop.text), '浮层头部应带块 ID：' + pop.text.slice(0, 80));
      const view = page.viewport();
      assert(pop.rect.left >= 0 && pop.rect.top >= 0 && pop.rect.right <= view.width + 0.5 && pop.rect.bottom <= view.height + 0.5,
        `浮层超出视口：left=${pop.rect.left} top=${pop.rect.top} right=${pop.rect.right} bottom=${pop.rect.bottom}`);
      await shot(`step-popover-${found.key}.png`);
      await page.keyboard.press('Escape');
      await noPopover();
      // 浮层底部入口「切换到审阅修订」：切过去以后这一段整段落在视口里，摘要卡展开。
      await target.click({ count: 2 });
      await page.waitForSelector('[data-testid="step-popover-review"]', { timeout: 10000 });
      const blockId = await target.evaluate((el) => el.closest('[data-block-id]').dataset.blockId);
      await page.click('[data-testid="step-popover-review"]');
      await waitBar(found.key, 'review');
      await sleep(400);                       // 等行高重测与定位滚动落定
      const located = await page.evaluate((id) => {
        const stage = document.querySelector('.scroll-area').getBoundingClientRect();
        const row = document.querySelector('[data-block-id="' + id + '"]').getBoundingClientRect();
        return {
          top: Math.round(row.top - stage.top), bottom: Math.round(row.bottom - stage.top), viewport: Math.round(stage.height),
          card: document.querySelector('[data-block-id="' + id + '"] [data-testid="step-card"]')?.dataset.open ?? '',
          popover: !!document.querySelector('[data-testid="step-popover"]'), editor: !!document.querySelector('.cm-editor'),
        };
      }, blockId);
      assert(located.top >= 0 && located.bottom <= located.viewport + 1, `定位后该段没有整段落在视口内：${JSON.stringify(located)}`);
      assert(located.card === 'true', `定位后该段的摘要卡应展开：${JSON.stringify(located)}`);
      assert(!located.popover && !located.editor, `切到审阅修订后浮层应关闭、正文只读：${JSON.stringify(located)}`);
      await shot(`step-locate-${found.key}.png`);
      await page.click('[data-testid="step-mode-clean"]');
      await waitBar(found.key, 'clean');
      return `${found.key}：${found.marks} 处下划线、${found.anchors} 个删除锚点；悬停底色 ${hover}；选中底色 ${selected.bg}；`
        + `定位 ${blockId}：行 ${located.top}–${located.bottom}px / 视口 ${located.viewport}px，摘要卡已展开`;
    });

    await step('审阅修订：行内删除线并排、摘要卡可折叠、一键回到无审阅编辑', async () => {
      await page.click('[data-testid="step-mode-review"]');
      await waitBar(markedStep, 'review');
      assert(!(await page.$('.cm-editor')), '审阅修订下不应有编辑器');
      const counts = await page.evaluate(() => ({
        del: document.querySelectorAll('.step-del').length,
        ins: document.querySelectorAll('.step-ins').length,
        cards: document.querySelectorAll('[data-testid="step-card"]').length,
      }));
      assert(counts.cards > 0, '审阅修订下每段都应有摘要卡');
      const hint = (await barState()).hint;
      assert(hint.startsWith('修订比对：'), '提示条不符：' + hint);
      await shot(`step-review-${markedStep}.png`);
      // 激活段的摘要卡默认展开，其余段折叠成一行。
      const states = await page.$$eval('[data-testid="step-card"]', (els) => els.map((el) => el.dataset.open));
      assert(states.filter((open) => open === 'true').length === 1, `应只有激活段的摘要卡展开：${states.join(',')}`);
      const collapsed = await page.$('[data-testid="step-card"][data-open="false"] .step-card-head');
      if (collapsed) {
        await collapsed.click();
        await page.waitForFunction(() => document.querySelectorAll('[data-testid="step-card"][data-open="true"]').length === 2, { timeout: 5000 });
      }
      await clickTab('final');
      assert(!(await page.$('.cm-editor')), '审阅修订下的审阅成品同样不可写');
      await page.waitForSelector('[data-testid="step-card-clean"]', { timeout: 10000 });
      await page.click('[data-testid="step-card-clean"]');
      await waitBar('final', 'clean');
      await page.waitForSelector('.cm-editor', { timeout: 15000 });
      return `删除块 ${counts.del} / 新增块 ${counts.ins}；摘要卡 ${counts.cards} 张`;
    });

    await step('快捷键：Alt+1～5 切步骤、Alt+V 切呈现（编辑器内同样可用），组字期间不触发', async () => {
      await openUnit(E.WB_S);
      await closeDrawer();
      const history = STEP_KEYS.filter((key) => available.includes(key));
      assert(history.length >= 1, '没有可用的历史步骤');
      const digitOf = (key) => 'Digit' + (STEP_KEYS.indexOf(key) + 1);
      const press = async (code) => {
        await page.keyboard.down('Alt'); await page.keyboard.press(code); await page.keyboard.up('Alt');
      };
      await press(digitOf(history[history.length - 1]));
      await waitBar(history[history.length - 1], 'clean');
      assert(!(await page.$('.cm-editor')), '快捷键切到历史步骤后不应有编辑器');
      await press('KeyV');
      await waitBar(history[history.length - 1], 'review');
      await press('Digit5');
      await waitBar('final', 'review');
      await press('KeyV');
      await waitBar('final', 'clean');
      await page.waitForSelector('.cm-editor', { timeout: 15000 });
      // 编辑器里输入后直接按 Alt+V：先落盘再切到审阅修订。
      const saved = savedDraft();
      await typeAtEnd(' E2E shortcut.');
      await press('KeyV');
      await saved;
      await waitBar('final', 'review');
      assert((await draftOf(E.WB_S)).text.endsWith(' E2E shortcut.'), 'Alt+V 切换前草稿未保存');
      await press('KeyV');
      await waitBar('final', 'clean');
      await page.waitForSelector('.cm-editor', { timeout: 15000 });
      // 用 CDP 启动真实组字：组字期间 Alt+数字必须被忽略。
      const cdp = await page.createCDPSession();
      try {
        await page.click('.cm-content');
        await cdp.send('Input.imeSetComposition', { text: 'nihao', selectionStart: 5, selectionEnd: 5 });
        await sleep(80);
        await press(digitOf(history[0]));
        await sleep(250);
        const seen = await barState();
        assert(seen.step === 'final' && seen.mode === 'clean', `组字期间不应切换：实为 ${seen.step}/${seen.mode}`);
        await cdp.send('Input.insertText', { text: 'nihao' });
      } finally {
        await cdp.detach().catch(() => undefined);
      }
      // 组字提交的文本要等它自动落盘：带着未同步修改导航会被页面的离页保护拦住。
      await settleDraft();
      return `${history.length} 档历史步骤；组字期间 Alt+${STEP_KEYS.indexOf(history[0]) + 1} 未触发`;
    });

    await step('打字后立刻切到历史步骤：先落盘再切换，切回后改稿完整', async () => {
      await openUnit(E.WB_S);
      await closeDrawer();
      const target = available.includes('step3') ? 'step3' : STEP_KEYS.filter((key) => available.includes(key)).pop();
      assert(target, '没有可用的历史步骤');
      const saved = savedDraft();
      await typeAtEnd(' E2E step-switch.');
      await page.click(`[data-testid="step-tab-${target}"]`);
      await saved;
      await waitBar(target, 'clean');
      assert(!(await page.$('.cm-editor')), '历史步骤下不应有编辑器');
      assert(!(await page.$('.modal-panel')), '落盘成功不应弹冲突框');
      const draft = await draftOf(E.WB_S);
      assert(draft && draft.text.endsWith(' E2E step-switch.'), '切步骤前草稿未保存');
      await clickTab('final');
      await page.waitForSelector('.cm-editor', { timeout: 15000 });
      const text = await page.$eval('.cm-content', (el) => el.textContent);
      assert(text.endsWith(' E2E step-switch.'), '切回审阅成品后改稿丢失：' + text.slice(-40));
    });

    await step('切到审阅修订时落盘被拒（409）：停在编辑态、弹冲突框、一字不丢', async () => {
      await openUnit(E.WB_S);
      await closeDrawer();
      const current = await draftOf(E.WB_S);
      const block = (await api(unitApi + '/workspace')).blocks.find((b) => b.id === E.WB_S);
      // 另一个客户端以同一基线先存一版：网页这边仍握着旧基线，下一次保存必然 409。
      const external = await page.evaluate(async ({ url, body }) => {
        const resp = await fetch(url, {
          method: 'PUT', headers: { 'X-Actor': 'e2e-runner', 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        });
        return resp.status;
      }, {
        url: E.WB_URL + '/api/v1' + unitApi + '/drafts/' + encodeURIComponent(E.WB_S),
        body: {
          text: (current ? current.text : block.en) + ' E2E other tab.', base_rev: current ? current.rev : 0,
          base_output_version: block.output_version, client_draft_id: 'e2e-other-tab-' + Date.now(),
        },
      });
      assert(external === 200, '外部改稿没有写入：HTTP ' + external);
      const refused = page.waitForResponse((resp) => resp.url().includes('/drafts/') &&
        resp.request().method() === 'PUT' && resp.status() === 409, { timeout: 20000 });
      await typeAtEnd(' E2E keep-me.');
      await page.click('[data-testid="step-mode-review"]');
      await refused;
      await page.waitForSelector('.modal-panel', { timeout: 10000 });
      const stayed = await page.evaluate(() => {
        const bar = document.querySelector('[data-testid="step-bar"]');
        return {
          step: bar.dataset.step, mode: bar.dataset.mode, editor: Boolean(document.querySelector('.cm-editor')),
          text: document.querySelector('.cm-content')?.textContent ?? '',
        };
      });
      assert(stayed.step === 'final' && stayed.mode === 'clean' && stayed.editor,
        `落盘被拒后应停在审阅成品的编辑态，实为 ${stayed.step}/${stayed.mode} editor=${stayed.editor}`);
      assert(stayed.text.endsWith(' E2E keep-me.'), '落盘被拒后编辑器里的改稿不能丢：' + stayed.text.slice(-40));
      await shot('step-switch-conflict.png');
      // 按原有流程处置冲突（保留我的草稿并重绑基线）之后，再切就畅通了。
      const resolved = page.waitForResponse((resp) => resp.url().includes('/resolve') && resp.status() === 200, { timeout: 20000 });
      await page.evaluate(() => [...document.querySelectorAll('.modal-panel button')]
        .find((b) => b.textContent.includes('保留我的草稿并重绑基线')).click());
      await resolved;
      await page.waitForFunction(() => !document.querySelector('.modal-panel'), { timeout: 15000 });
      const draft = await draftOf(E.WB_S);
      assert(draft && draft.text.endsWith(' E2E keep-me.'), '冲突处置后草稿不符');
      await page.click('[data-testid="step-mode-review"]');
      await waitBar('final', 'review');
      assert(!(await page.$('.cm-editor')), '落盘成功后应切到审阅修订');
      await page.click('[data-testid="step-mode-clean"]');
      await waitBar('final', 'clean');
    });

    await step('1000 块长章：切换步骤 / 模式不卡顿，滚动锚点不跳', async () => {
      const workspace = await api(unitApi + '/workspace');
      const seed = workspace.blocks.filter((b) => b.kind === 'body' && b.en.length > 80);
      assert(seed.length >= 1, '没有可用作种子的正文块');
      const snap = (step, en) => ({ step, en, available: true, source: 'jsonl', output_version: 'v1', model: 'e2e', ts: '', notes: [], issues: [], related: [] });
      // 用一章的正文克隆出 1000 块，四步各不相同；只替换 workspace 这一个响应，其余接口照常。
      const stress = {
        ...workspace,
        available_steps: STEP_KEYS,
        blocks: Array.from({ length: 1000 }, (_, i) => {
          const base = seed[i % seed.length];
          const t1 = base.en;
          const t2 = t1 + ` Second draft adds a clause about detail ${i}.`;
          const t3 = t2.replace('adds a clause', 'adds a short clause');
          const t4 = t3 + ' Final polish.';
          return {
            ...base, id: 'U99-P' + String(i + 1).padStart(4, '0'), seq: i + 1, en: t4, en_step3: t3,
            en_spans: [], groups: [], opinions: [], confirmed: false, parked: false, has_draft: false, draft_rev: 0,
            state: 'generated', stale_reasons: [], fingerprint: 'fp-' + i,
            steps: { step1: snap('step1', t1), step2: snap('step2', t2), step3: snap('step3', t3), step4: snap('step4', t4) },
          };
        }),
        stats: { ...workspace.stats, total: 1000, bodies: 1000, next_block_id: 'U99-P0001' },
      };
      await page.setRequestInterception(true);
      const onRequest = (request) => {
        if (request.method() === 'GET' && request.url().includes('/workspace?')) {
          request.respond({ status: 200, contentType: 'application/json', body: JSON.stringify(stress) });
        } else request.continue();
      };
      page.on('request', onRequest);
      try {
        await page.goto(unitUrl + '?block=U99-P0500', { waitUntil: 'networkidle2', timeout: 60000 });
        await page.waitForSelector('.cm-editor', { timeout: 30000 });
        const rows = await page.$$eval('[data-block-id]', (els) => els.length);
        assert(rows >= 4 && rows < 80, `虚拟列表应只渲染视口附近的行，实为 ${rows} 行`);
        // 切换延迟：从点击到控制条与正文一起提交完成为止（同一轮提交），再记到下一帧绘出为止。
        const latency = (selector, step, mode) => page.evaluate(({ selector, step, mode }) => new Promise((resolve, reject) => {
          const bar = document.querySelector('[data-testid="step-bar"]');
          const start = performance.now();
          const timer = setTimeout(() => reject(new Error(`切换超时：${step}/${mode}`)), 8000);
          const observer = new MutationObserver(() => {
            if (bar.dataset.step !== step || bar.dataset.mode !== mode) return;
            observer.disconnect();
            const dom = performance.now() - start;
            requestAnimationFrame(() => requestAnimationFrame(() => {
              clearTimeout(timer);
              resolve({ dom: Math.round(dom), frame: Math.round(performance.now() - start) });
            }));
          });
          observer.observe(bar, { attributes: true, attributeFilter: ['data-step', 'data-mode'] });
          document.querySelector(selector).click();
        }), { selector, step, mode });
        const times = {
          toStep3: await latency('[data-testid="step-tab-step3"]', 'step3', 'clean'),
          toReview: await latency('[data-testid="step-mode-review"]', 'step3', 'review'),
          toFinal: await latency('[data-testid="step-tab-final"]', 'final', 'review'),
          toClean: await latency('[data-testid="step-mode-clean"]', 'final', 'clean'),
        };
        for (const [name, value] of Object.entries(times)) {
          assert(value.dom < 50, `${name} 切换提交耗时 ${value.dom}ms，超过 50ms`);
        }
        // 滚动锚点：切换前后，贴着视口上沿的那一块位置不动。
        const settle = () => page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() =>
          requestAnimationFrame(() => setTimeout(resolve, 350)))));
        const anchorOf = () => page.evaluate(() => {
          const stage = document.querySelector('.scroll-area');
          const top = stage.getBoundingClientRect().top;
          for (const row of stage.querySelectorAll('[data-block-id]')) {
            const rect = row.getBoundingClientRect();
            if (rect.bottom > top + 2) return { id: row.dataset.blockId, offset: Math.round((rect.top - top) * 10) / 10 };
          }
          return null;
        });
        await page.evaluate(() => { document.querySelector('.scroll-area').scrollTop += 640; });
        await settle();
        const before = await anchorOf();
        assert(before, '找不到贴着视口上沿的块');
        await page.click('[data-testid="step-mode-review"]');
        await waitBar('final', 'review');
        await settle();
        const after = await anchorOf();
        assert(after && after.id === before.id && Math.abs(after.offset - before.offset) <= 3,
          `切换呈现模式后视口跳动：${JSON.stringify(before)} → ${JSON.stringify(after)}`);
        await page.click('[data-testid="step-tab-step3"]');
        await waitBar('step3', 'review');
        await settle();
        const later = await anchorOf();
        assert(later && later.id === before.id && Math.abs(later.offset - before.offset) <= 3,
          `切换步骤后视口跳动：${JSON.stringify(before)} → ${JSON.stringify(later)}`);
        assert(pageErrors.length === 0, '页面脚本报错：' + pageErrors[0]);
        return Object.entries(times).map(([name, value]) => `${name} ${value.dom}ms（至下一帧 ${value.frame}ms）`).join(' / ')
          + `；锚点 ${before.id} 偏移 ${before.offset}→${after.offset}→${later.offset}px`;
      } finally {
        page.off('request', onRequest);
        await page.setRequestInterception(false).catch(() => undefined);
      }
    });

    await step('双皮肤 × 双语：Step 视图 / 审阅修订 / 差异浮层截图', async () => {
      await openUnit(E.WB_S);
      await closeDrawer();
      const shots = [];
      for (const theme of ['light', 'night']) {
        for (const lang of ['zh', 'en']) {
          const now = await page.evaluate(() => ({
            theme: document.documentElement.getAttribute('data-theme'), lang: document.documentElement.lang,
          }));
          if (now.theme !== theme) {
            await page.click('[data-testid="theme-toggle"]');
            await page.waitForFunction((want) => document.documentElement.getAttribute('data-theme') === want, { timeout: 5000 }, theme);
          }
          await page.click(`[data-testid="lang-${lang}"]`);
          await sleep(200);
          await clickTab(markedStep || 'step4');
          await sleep(300);
          await shot(`step-${theme}-${lang}-clean.png`);
          await page.click('[data-testid="step-mode-review"]');
          await waitBar(markedStep || 'step4', 'review');
          await sleep(300);
          await shot(`step-${theme}-${lang}-review.png`);
          await page.click('[data-testid="step-mode-clean"]');
          await waitBar(markedStep || 'step4', 'clean');
          const mark = await page.$('.step-mark, .step-anchor');
          if (mark) {
            await mark.click({ count: 2 });
            await page.waitForSelector('[data-testid="step-popover"]', { timeout: 8000 });
            await sleep(250);
            await shot(`step-${theme}-${lang}-popover.png`);
            await page.keyboard.press('Escape');
            await noPopover();
          }
          const seen = await page.evaluate(() => ({
            theme: document.documentElement.getAttribute('data-theme'), lang: document.documentElement.lang,
            clean: getComputedStyle(document.querySelector('.step-mark, .step-anchor')).textDecorationStyle,
          }));
          assert(seen.theme === theme && seen.lang === (lang === 'zh' ? 'zh-CN' : 'en'), `皮肤 / 语言未生效：${JSON.stringify(seen)}`);
          shots.push(`${theme}-${lang}`);
        }
      }
      // 窄屏（1000px，高于 980px 断点）：控制条换行堆叠，不出横向滚动条，浮层仍不超出视口。
      await page.setViewport({ width: 1000, height: 800 });
      await sleep(400);
      const narrow = await page.evaluate(() => {
        const rect = (selector) => {
          const el = document.querySelector(selector);
          if (!el) return null;
          const box = el.getBoundingClientRect();
          return { left: Math.round(box.left), right: Math.round(box.right), width: Math.round(box.width) };
        };
        return {
          overflow: document.documentElement.scrollWidth - window.innerWidth,
          bar: rect('[data-testid="step-bar"]'), main: rect('.workspace-main'),
          editor: !!document.querySelector('.cm-editor'),
        };
      });
      assert(narrow.main && narrow.main.width > 400, `窄屏下工作区主区宽度异常：${JSON.stringify(narrow.main)}`);
      assert(narrow.bar && narrow.bar.width > 200 && narrow.bar.right <= 1000, `窄屏下控制条宽度异常：${JSON.stringify(narrow.bar)}`);
      assert(narrow.overflow <= 0, `窄屏（英文）出现横向溢出 ${narrow.overflow}px`);
      await page.click('[data-testid="lang-zh"]');
      await sleep(300);
      const narrowZh = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert(narrowZh <= 0, `窄屏（中文）出现横向溢出 ${narrowZh}px`);
      // 两种语言下五个标签都要完整可见：默认选中的「审阅成品」排在最后，不能被挤出标签条。
      const finalTab = async () => page.evaluate(() => {
        const strip = document.querySelector('.step-tabs');
        const tab = document.querySelector('[data-testid="step-tab-final"]').getBoundingClientRect();
        return { tabRight: Math.round(tab.right), stripRight: Math.round(strip.getBoundingClientRect().right),
          scrolled: strip.scrollWidth > strip.clientWidth + 1 };
      });
      const tabsZh = await finalTab();
      assert(!tabsZh.scrolled && tabsZh.tabRight <= tabsZh.stripRight + 1, `窄屏（中文）「审阅成品」标签被挤出可视范围：${JSON.stringify(tabsZh)}`);
      await page.click('[data-testid="lang-en"]');
      await sleep(300);
      const tabsEn = await finalTab();
      assert(!tabsEn.scrolled && tabsEn.tabRight <= tabsEn.stripRight + 1, `窄屏（英文）「Final」标签被挤出可视范围：${JSON.stringify(tabsEn)}`);
      const narrowMark = await page.$('.step-mark, .step-anchor');
      let narrowPopover = '';
      if (narrowMark) {
        await narrowMark.click({ count: 2 });
        await page.waitForSelector('[data-testid="step-popover"]', { timeout: 8000 });
        await sleep(300);
        const box = await page.$eval('[data-testid="step-popover"]', (el) => {
          const rect = el.getBoundingClientRect();
          return { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom };
        });
        assert(box.left >= 0 && box.top >= 0 && box.right <= 1000.5 && box.bottom <= 800.5,
          `窄屏下浮层超出视口：${JSON.stringify(box)}`);
        await shot('step-narrow-1000-popover.png');
        narrowPopover = `浮层 ${Math.round(box.left)}–${Math.round(box.right)}px`;
        await page.keyboard.press('Escape');
        await noPopover();
      }
      // 980px 及以下：侧栏隐藏，工作区改为单列，主区与控制条占满宽度，不出横向滚动条。
      await page.setViewport({ width: 980, height: 800 });
      await sleep(400);
      const atBreakpoint = await page.evaluate(() => ({
        main: Math.round(document.querySelector('.workspace-main')?.getBoundingClientRect().width ?? 0),
        bar: Math.round(document.querySelector('[data-testid="step-bar"]')?.getBoundingClientRect().width ?? 0),
        sidebar: getComputedStyle(document.querySelector('.sidebar') ?? document.body).display,
        overflow: document.documentElement.scrollWidth - window.innerWidth,
        cols: getComputedStyle(document.querySelector('.block-row:not([data-confirmed="true"])') ?? document.body).gridTemplateColumns.split(" ").length,
      }));
      assert(atBreakpoint.main >= 900 && atBreakpoint.bar >= 900, `980px 下工作区主区塌陷：${JSON.stringify(atBreakpoint)}`);
      assert(atBreakpoint.sidebar === 'none' && atBreakpoint.overflow <= 0, `980px 下布局异常：${JSON.stringify(atBreakpoint)}`);
      await shot('step-narrow-980.png');
      await page.setViewport({ width: 1440, height: 900 });
      await sleep(300);
      // 还原给后面的场景：浅色、中文、审阅成品 + 无审阅。
      await page.click('[data-testid="theme-toggle"]');
      await page.click('[data-testid="lang-zh"]');
      await clickTab('final');
      await sleep(200);
      const restored = await page.evaluate(() => ({
        theme: document.documentElement.getAttribute('data-theme'), lang: document.documentElement.lang,
      }));
      assert(restored.theme === 'light' && restored.lang === 'zh-CN', `未还原皮肤 / 语言：${JSON.stringify(restored)}`);
      return shots.join(' ') + `；窄屏 1000px 横向溢出：中文 ${narrowZh}px / 英文 ${narrow.overflow}px、控制条 ${narrow.bar.width}px、中英文五档标签均完整可见、${narrowPopover || '无浮层'}`
        + `；980px 单列：主区 ${atBreakpoint.main}px / 控制条 ${atBreakpoint.bar}px，横向溢出 ${atBreakpoint.overflow}px`;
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
