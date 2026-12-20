// Дополнительная локальная проверка. Требуются Playwright и Chromium.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {createInterface} = require('node:readline');
const {chromium} = require('playwright');

async function rehearse(browser, width) {
  const child = spawn('.venv/bin/python', ['-B', '-m', 'tests.mvp'],
                      {stdio: ['pipe', 'pipe', 'inherit']});
  const lines = createInterface({input: child.stdout})[Symbol.asyncIterator]();
  async function read(marker) {
    for (;;) {
      const line = await lines.next();
      if (line.done) throw Error('Прерван запуск демонстрации');
      if (line.value.includes(marker)) return line.value;
    }
  }
  const context = await browser.newContext({
    locale: 'ru-RU', viewport: {width, height: 812}, javaScriptEnabled: width !== 320,
  });
  context.setDefaultTimeout(6000);
  let page = await context.newPage();
  const press = label => page.getByText(label, {exact: true}).first().click();
  const text = () => page.locator('main').innerText();
  const enter = async link => {
    await link.focus();
    await page.keyboard.press('Enter');
  };
  const shot = async step => {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), step);
    await page.screenshot({fullPage: true, path: 'private/mvp-' + width + '-' + step + '.png'});
  };

  try {
    const [url, login, password] = (await read('http://')).split(' ');
    const base = new URL(url).origin;
    const dates = (await read('Открытие')).match(/\d{4}-\d\d-\d\d/g);
    await read('q —');
    const start = Date.now();
    await page.goto(url);
    await page.fill('#id_username', login);
    await page.fill('#id_password', password);
    await press('Войти');
    await page.waitForURL('**/savings/');
    await shot('01');
    for (const kind of ['fixed', 'daily']) {
      const fixed = kind === 'fixed';
      await press(fixed ? 'Добавить вклад или счёт' : 'Добавить ещё одно сбережение');
      await page.selectOption('#id_kind', kind);
      await page.fill('#id_amount', '100 000,00');
      await page.fill('#id_rate', fixed ? '16' : '11');
      await page.fill('#id_opened', dates[0]);
      if (fixed) {
        await press('Сверить условия');
        await page.waitForSelector('.errorlist');
        assert.equal(await page.evaluate(() => document.activeElement.id), 'id_maturity');
        assert.equal(await page.inputValue('#id_opened'), dates[0]);
        await page.fill('#id_maturity', dates[2]);
        await page.fill('#id_early', '0');
      } else if (width === 320) {
        assert.match(await text(), /только для вклада/i);
      }
      await shot(kind);
      await enter(page.getByText('Сверить условия'));
      await page.waitForSelector('button[value=save]');
      if (fixed) {
        await shot('review');
        await press('Исправить');
        assert.equal(await page.inputValue('#id_early'), '0');
        await press('Сверить условия');
      }
      await press('Сохранить в кабинете');
      await page.waitForURL('**/profile/');
      assert(!await page.isChecked('#id_monitor') && !await page.isChecked('#id_reminders'));
    }
    await page.fill('#id_target', dates[2]);
    await page.fill('#id_threshold_rub', '1600');
    await page.check('#id_monitor');
    await page.check('#id_reminders');
    await shot('settings');
    await press('Сохранить настройки');
    await press('Проверки и события');
    await page.waitForURL('**/inbox/');
    assert.match(await text(), /Ещё не проверяли/);
    child.stdin.write('1\n');
    assert.match(await read('Событий владельца:'), /: 0$/);
    await page.reload();
    assert.match(await text(), /ниже порога/);
    await shot('quiet');
    await page.close();
    assert.equal(context.pages().length, 0);

    child.stdin.write('2\n');
    assert.match(await read('создано:'), /: 3$/);
    assert.match(await read('создано:'), /: 0$/);
    assert.match(await read('Событий владельца:'), /: 3$/);
    page = await context.newPage();
    await page.goto(base + '/inbox/');
    await shot('feed');
    const events = await page.locator('article').evaluateAll(els => els.map(el => el.id));
    assert.equal(events.length, 3);
    let dailyUrl;
    for (const id of events) {
      const article = page.locator('#' + id);
      const daily = (await article.innerText()).includes('Накопительный');
      await enter(article.locator('a').first());
      await page.waitForURL('**/card/');
      await shot(daily ? 'D05' : 'A05');
      await enter(page.getByText('Посмотреть расчёт'));
      await page.waitForURL('**/result/');
      if (daily) dailyUrl = page.url();
      assert.match(await text(), daily ? /\+1.726,03/ : /−3.452,05/);
      await shot(daily ? 'D06' : 'A06');
      await page.evaluate(() => document.documentElement.style.fontSize = '200%');
      await shot('zoom');
      await enter(page.getByText('К уведомлению'));
      await page.waitForURL('**#' + id);
      assert.equal(await page.evaluate(() => document.activeElement.id), id);
      assert(await page.locator('#' + id).evaluate(el => {
        const rect = el.getBoundingClientRect();
        return rect.top < innerHeight && rect.bottom > 0;
      }));
    }
    await enter(page.locator('article button').first());
    await page.waitForURL('**/#' + events[0]);
    await page.reload();
    assert.match(await page.locator('nav').innerText(), /Уведомления \(2\)/);
    await page.locator('.skip').focus();
    assert(await page.locator('.skip').evaluate(el => el.getBoundingClientRect().top >= 0));
    await page.keyboard.press('Enter');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'content');

    child.stdin.write('3\n');
    assert.match(await read('Событий владельца:'), /: 3$/);
    await page.goto(base + '/inbox/');
    assert.match(await text(), /Проверено частично/);
    await shot('partial');
    await page.goto(dailyUrl);
    assert.match(await text(), /проверка не завершена/);
    assert.equal(await page.locator('.figure').count(), 0);
    child.stdin.write('1\n');
    assert.match(await read('Событий владельца:'), /: 3$/);
    await page.reload();
    assert.match(await text(), /1.726,03/);
    await press('Выйти');
    await page.waitForURL('**/login/');
    console.log('PASS', width, Date.now() - start, 'ms · 0 → 3 → 0 ·', events.join(','));
  } finally {
    await context.close();
    if (child.exitCode === null) {
      child.stdin.write('q\n');
      await once(child, 'exit');
    }
    assert.equal(child.exitCode, 0);
  }
}

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH});
  try {
    for (const width of [375, 1040, 320]) await rehearse(browser, width);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
