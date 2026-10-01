/**
 * Real browser checks for the standalone prototype.
 * Opens local files directly; no server is needed:
 *   node docs/prototypes/browser-test.mjs
 * Override URL, PLAYWRIGHT_MODULE or TEST_ARTIFACTS if needed.
 */
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '/Users/zinklu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base = new URL(process.env.URL || process.env.BASE_URL || '.', import.meta.url);
const artifacts = process.env.TEST_ARTIFACTS || '/private/tmp/fireside-prototype-browser-tests';
const key = 'fireside-prototype-v1';
const filter = process.env.TEST_FILTER || '';
await mkdir(artifacts, { recursive: true });

const browser = await chromium.launch({ headless: true });
const results = [];
const a = (page, name) => page.locator(`[data-action="${name}"]`);
const modal = page => page.locator('#modal-root');
const currentWorld = data => data.worlds.find(w => w.id === data.worldId);
const currentBranch = data => { const world = currentWorld(data); return world.branches.find(b => b.id === world.branchId); };
const state = page => page.evaluate(storageKey => JSON.parse(localStorage.getItem(storageKey)), key);
async function goto(page, view = 'stage', concept = 'studio') {
  await page.goto(new URL(`app.html?concept=${concept}#${view}`, base).href);
  await page.locator('.shell').waitFor();
}
async function nav(page, view) {
  const button = page.locator(`[data-action="nav"][data-page="${view}"]`).first();
  await button.click();
}
async function submitModal(page) {
  const submit = modal(page).locator('[type="submit"], [data-action="submit-form"]').first();
  await submit.click();
  await page.waitForFunction(() => !document.querySelector('#modal-root form'));
}
async function fillModal(page, values) {
  for (const [name, value] of Object.entries(values)) {
    const control = modal(page).locator(`[name="${name}"]`);
    await control.waitFor();
    const tag = await control.evaluate(el => el.tagName);
    if (tag === 'SELECT') await control.selectOption(value);
    else await control.fill(value);
  }
}
async function downloadedJson(page) {
  const waiting = page.waitForEvent('download');
  await a(page, 'download').click();
  const download = await waiting;
  assert.equal(await download.failure(), null);
  if (await modal(page).locator('[data-action="close"]').count()) await modal(page).locator('[data-action="close"]').first().click();
  return JSON.parse(await readFile(await download.path(), 'utf8'));
}
async function finishPlay(page) {
  await a(page, 'finish-play').click();
  await modal(page).locator('[data-action="confirm-author"][data-finish="true"]').click();
}
async function chooseView(page, id) {
  await a(page, 'perspective').click();
  const choice = modal(page).locator(`[data-action="set-view"][data-id="${id}"], [data-action="choose-view"][data-id="${id}"], [data-action="view"][data-id="${id}"]`).first();
  await choice.click();
}
async function noOverflow(page, label) {
  const measure = await page.evaluate(() => ({ viewport: innerWidth, html: document.documentElement.scrollWidth, body: document.body.scrollWidth }));
  assert.ok(measure.html <= measure.viewport + 1 && measure.body <= measure.viewport + 1, `${label}: horizontal overflow ${JSON.stringify(measure)}`);
}
async function scenario(name, run, viewport = { width: 1440, height: 1000 }) {
  if (filter && !name.includes(filter)) return;
  const context = await browser.newContext({ viewport, acceptDownloads: true, reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on('pageerror', error => errors.push(`pageerror: ${error.message}`));
  page.on('console', message => { if (message.type() === 'error' && !message.location().url?.endsWith('/favicon.ico')) errors.push(`console: ${message.text()}`); });
  page.on('response', response => { if (response.status() >= 400 && new URL(response.url()).pathname.startsWith(base.pathname)) errors.push(`HTTP ${response.status()}: ${response.url()}`); });
  try {
    await goto(page);
    // Persist the initially seeded world through a real UI action.
    await a(page, 'cycle-theme').click();
    await run(page, context);
    assert.deepEqual(errors, [], 'No browser exceptions, resource failures, or console errors');
    results.push({ name, status: 'passed' });
    console.log(`PASS ${name}`);
  } catch (error) {
    const screenshot = path.join(artifacts, `${name.replace(/[^a-z0-9-]/gi, '-')}.png`);
    await page.screenshot({ path: screenshot, fullPage: true }).catch(() => {});
    results.push({ name, status: 'failed', error: error.stack || String(error), console: errors, screenshot });
    console.error(`FAIL ${name}\n${error.stack || error}\n${errors.join('\n')}`);
  } finally { await context.close(); }
}

try {
  await scenario('01-create-edit-world-character-and-facts', async page => {
    const original = currentWorld(await state(page));
    await nav(page, 'home');
    await a(page, 'new-world').first().click();
    await fillModal(page, { name: '火星九号', premise: '失去导航的飞船接近陌生星球。' });
    await modal(page).locator('[name="sampleCast"]').uncheck();
    await submitModal(page);
    let data = await state(page);
    assert.equal(data.worlds.length, 4);
    assert.equal(currentWorld(data).name, '火星九号');
    assert.deepEqual(data.worlds.find(w => w.id === original.id), original);
    await nav(page, 'world');
    await a(page, 'edit-world').click();
    await fillModal(page, { name: '火星九号 · 航行日志', premise: '船员们在氧气耗尽前寻找回家的航路。' });
    await submitModal(page);
    await page.locator('[role="tab"][data-action="world-tab"][data-tab="characters"]').click();
    await a(page, 'new-character').first().click();
    await fillModal(page, { name: '季夏', role: '舰长', motivation: '让全体船员平安返回。', secret: '她曾经到过这颗星球。' });
    await submitModal(page);
    data = await state(page);
    const character = currentWorld(data).characters[0];
    assert.equal(character.name, '季夏');
    await page.locator(`[data-action="character"][data-id="${character.id}"]`).first().click();
    await fillModal(page, { role: '远航舰长' });
    await submitModal(page);
    await page.locator('[role="tab"][data-action="world-tab"][data-tab="facts"]').click();
    await a(page, 'new-fact').first().click();
    await fillModal(page, { text: '船上只剩三日氧气。', scope: 'world', visibility: 'public' });
    await submitModal(page);
    await a(page, 'new-fact').first().click();
    await fillModal(page, { text: '休眠舱里有一位未登记的乘客。', scope: 'world', visibility: 'gm' });
    await submitModal(page);
    data = await state(page);
    assert.equal(currentWorld(data).facts.length, 3);
    assert.equal(currentWorld(data).characters[0].role, '远航舰长');
    await page.reload();
    assert.equal(currentWorld(await state(page)).name, '火星九号 · 航行日志');
    await nav(page, 'play');
    await a(page, 'begin-play').click();
    assert.ok((await page.locator('.vn-text').innerText()).includes('火星九号'));
    assert.ok((await state(page)).play.context.facts.some(f => f.text.includes('三日氧气')));
    assert.ok(!(await page.locator('#app').innerText()).includes('未登记的乘客'));
  });

  await scenario('02-module-download-import-play-save-restore-and-writeback', async page => {
    const original = currentWorld(await state(page));
    await nav(page, 'publish');
    const module = await downloadedJson(page);
    assert.equal(module.format, 'fireside-module');
    assert.ok(module.world.facts.every(f => f.scope === 'world'));
    assert.ok(!JSON.stringify(module).includes('"events"'));
    await a(page, 'import').first().click();
    await a(page, 'pick-module').click();
    await page.locator('#import-file').setInputFiles({ name: 'roundtrip.fireside.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(module)) });
    await page.waitForFunction(storageKey => JSON.parse(localStorage.getItem(storageKey)).worlds.length === 4 || document.querySelector('#modal-root [data-action="confirm-import"], #modal-root [data-action="import-confirm"]'), key);
    const importConfirm = modal(page).locator('[data-action="confirm-import"], [data-action="import-confirm"]').first();
    if (await importConfirm.count()) await importConfirm.click();
    await page.waitForFunction(storageKey => JSON.parse(localStorage.getItem(storageKey)).worlds.length === 4, key);
    let data = await state(page);
    const importedId = data.worldId;
    const initialCanon = currentWorld(data).canonId;
    assert.notEqual(importedId, original.id);
    assert.equal(currentBranch(data).acts.length, 0);
    assert.deepEqual(data.worlds.find(w => w.id === original.id), original);
    if (!await a(page, 'begin-play').count()) await nav(page, 'play');
    await a(page, 'begin-play').click();
    await page.locator('[data-action="play-choice"][data-id="observe"]').click();
    await a(page, 'save-game').click();
    await fillModal(page, { name: '分岔前的存档' });
    await submitModal(page);
    const saved = (await state(page)).saves[0];
    assert.equal(saved.play.step, 1);
    await page.locator('[data-action="play-choice"][data-id="share"]').click();
    await page.locator('[data-action="play-choice"][data-id="publish"]').click();
    data = await state(page);
    assert.equal(data.play.status, 'finished');
    assert.equal(currentWorld(data).branches.length, 1, 'Reaching an ending must not prematurely write a branch');
    await finishPlay(page);
    data = await state(page);
    assert.equal(currentWorld(data).branches.length, 2);
    assert.equal(currentWorld(data).canonId, initialCanon);
    const firstEnding = data.play.ending.title;
    await nav(page, 'play');
    await a(page, 'load-saves').click();
    await modal(page).locator(`[data-action="load-save"][data-id="${saved.id}"], [data-action="restore-save"][data-id="${saved.id}"]`).first().click();
    assert.equal((await state(page)).play.step, 1);
    await page.locator('[data-action="play-choice"][data-id="protect"]').click();
    await page.locator('[data-action="play-choice"][data-id="safekeep"]').click();
    assert.notEqual((await state(page)).play.ending.title, firstEnding);
    await finishPlay(page);
    data = await state(page);
    assert.equal(currentWorld(data).branches.length, 3);
    assert.deepEqual(data.worlds.find(w => w.id === original.id), original);
    await nav(page, 'publish');
    await page.locator('[data-action="publish-type"][data-type="script"]').click();
    await page.locator('[data-change="export-audience"]').selectOption('player');
    const playerTranscript = await downloadedJson(page);
    const transcript = JSON.stringify(playerTranscript.story.acts);
    assert.ok(original.characters.every(c => !c.motivation || !transcript.includes(c.motivation)), 'A personal goal never enters the public transcript');
  });

  await scenario('03-author-role-privacy-and-private-scene-boundaries', async page => {
    await page.locator('[data-action="select-act"][data-id="act-return"]').click();
    assert.ok((await page.locator('.manuscript').innerText()).includes('母亲交给我的钥匙'));
    await chooseView(page, 'shenyan');
    assert.ok(!(await page.locator('#app').innerText()).includes('母亲交给我的钥匙'));
    assert.ok((await page.locator('.perspective').innerText()).includes('沈砚'));
    await nav(page, 'world');
    await page.locator('[role="tab"][data-action="world-tab"][data-tab="facts"]').click();
    assert.ok(!(await page.locator('#app').innerText()).includes('失去自己的名字'));
    await page.locator('[role="tab"][data-action="world-tab"][data-tab="characters"]').click();
    await page.locator('[data-action="character"][data-id="linwu"]').first().click();
    assert.ok(!(await modal(page).innerText()).includes('母亲是上一个'));
    assert.equal(await modal(page).locator('[name="secret"]').count(), 0);
  });

  await scenario('04-theme-avatar-font-motion-and-refresh-persistence', async page => {
    await nav(page, 'settings');
    await page.locator('[data-action="set-theme"][data-theme="night"]').click();
    assert.equal(await page.locator('body').getAttribute('data-theme'), 'night');
    await page.locator('[data-action="font-size"][data-delta="1"]').click();
    await a(page, 'toggle-motion').click();
    await page.locator('[data-action="settings-tab"][data-tab="profile"]').click();
    await page.locator('[data-action="choose-avatar"][data-path="assets/linwu.svg"]').click();
    await page.locator('[data-form="profile"] [name="name"]').fill('炉边的记录者');
    await page.locator('[data-form="profile"] [data-action="submit-form"]').click();
    let data = await state(page);
    assert.equal(data.profile.name, '炉边的记录者');
    assert.equal(data.profile.avatar, 'assets/linwu.svg');
    assert.equal(data.preferences.theme, 'night');
    assert.equal(data.preferences.motion, false);
    const pixel = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg==', 'base64');
    await page.locator('[data-action="upload-avatar"][data-target="profile"]').click();
    await page.locator('#avatar-file').setInputFiles({ name: 'avatar.png', mimeType: 'image/png', buffer: pixel });
    await page.waitForFunction(storageKey => JSON.parse(localStorage.getItem(storageKey)).profile.avatar.startsWith('data:image/'), key);
    await page.reload();
    data = await state(page);
    assert.equal(data.profile.name, '炉边的记录者');
    assert.ok(data.profile.avatar.startsWith('data:image/'));
    assert.equal(await page.locator('body').getAttribute('data-theme'), 'night');
    assert.ok((await page.locator('body').getAttribute('class')).includes('reduce-motion'));
  });

  await scenario('05-script-export-follows-selected-line-and-player-export-filters-secrets', async page => {
    const data = await state(page), world = currentWorld(data);
    const main = world.branches[0], alternative = world.branches[1];
    await nav(page, 'branches');
    await page.locator(`[data-action="choose-branch"][data-id="${alternative.id}"]`).first().click();
    await nav(page, 'publish');
    await page.locator('[data-action="publish-type"][data-type="script"]').click();
    const secondScript = await downloadedJson(page);
    assert.equal(secondScript.story.name, alternative.name);
    assert.equal(secondScript.story.acts.at(-1).title, '钟楼下的约定');
    await nav(page, 'branches');
    await page.locator(`[data-action="choose-branch"][data-id="${main.id}"]`).first().click();
    await nav(page, 'publish');
    await page.locator('[data-action="publish-type"][data-type="script"]').click();
    const firstScript = await downloadedJson(page);
    assert.equal(firstScript.story.name, main.name);
    assert.notEqual(firstScript.story.acts.at(-1).title, secondScript.story.acts.at(-1).title);
    await page.locator('[data-change="export-audience"]').selectOption('player');
    const playerScript = await downloadedJson(page);
    assert.ok(playerScript.world.facts.every(f => f.visibility === 'public'));
    assert.ok(playerScript.story.acts.flatMap(a => a.events).every(e => e.visibility === 'public'));
    assert.ok(playerScript.world.characters.every(c => !c.secret && !c.motivation));
    const secret = world.facts.find(f => f.visibility === 'gm');
    await nav(page, 'world');
    await page.locator('[role="tab"][data-action="world-tab"][data-tab="facts"]').click();
    await page.locator(`[data-action="edit-fact"][data-id="${secret.id}"]`).click();
    await fillModal(page, { text: '钟楼已经修缮，旧铜钥匙仍可使用。', visibility: 'public' });
    await submitModal(page);
    await nav(page, 'publish');
    const revised = await downloadedJson(page);
    assert.ok(!JSON.stringify(revised).includes(secret.text), 'Old private wording must not escape through revisions on a newly public fact');
    assert.ok(revised.world.facts.every(f => !('revisions' in f)), 'Player exports use explicit safe fact fields');
  });

  await scenario('06-rehearsal-fork-and-per-line-drafts', async page => {
    const data = await state(page), world = currentWorld(data);
    const main = world.branches[0], alternative = world.branches[1];
    await page.locator('#direction').fill('让一位角色想要公开真相。');
    await a(page, 'run').click();
    await a(page, 'commit').waitFor();
    assert.ok(currentBranch(await state(page)).draft);
    await page.locator('[data-action="select-act"][data-id="act-return"]').click();
    assert.ok((await page.locator('.manuscript-header h2').innerText()).includes('雾里归人'));
    await nav(page, 'branches');
    await page.locator(`[data-action="choose-branch"][data-id="${alternative.id}"]`).first().click();
    assert.equal(currentBranch(await state(page)).draft, null);
    await page.locator('#direction').fill('让证据继续被保管。');
    await a(page, 'run').click();
    await a(page, 'commit').waitFor();
    await a(page, 'commit').click();
    assert.equal(currentBranch(await state(page)).acts.length, 3);
    await nav(page, 'branches');
    await page.locator(`[data-action="choose-branch"][data-id="${main.id}"]`).first().click();
    assert.ok(currentBranch(await state(page)).draft);
    await a(page, 'discard').click();
    const confirm = modal(page).locator('[data-action="confirm-discard"], [data-action="discard-confirm"]').first();
    if (await confirm.count()) await confirm.click();
    assert.equal(currentBranch(await state(page)).draft, null);
    await page.locator('[data-action="fork"][data-id="act-ferry"]').click();
    await fillModal(page, { name: '先问摆渡人' });
    await submitModal(page);
    assert.equal(currentBranch(await state(page)).name, '先问摆渡人');
    assert.equal(currentWorld(await state(page)).branches.length, 3);
  });

  await scenario('08-reloading-active-play-preserves-role-privacy', async page => {
    await nav(page, 'play');
    await a(page, 'begin-play').click();
    const characterId = (await state(page)).play.characterId;
    await page.reload();
    await page.locator('.shell').waitFor();
    assert.ok((await page.locator('.perspective').innerText()).includes('扮演中'), 'Refreshing an active play must keep the explicit role view');
    await nav(page, 'world');
    await page.locator('[role="tab"][data-action="world-tab"][data-tab="facts"]').click();
    assert.ok(!(await page.locator('#app').innerText()).includes('失去自己的名字'));
    assert.equal(await page.locator('[data-action="nav"][data-page="publish"]').count(), 0);
    assert.equal((await state(page)).play.characterId, characterId);
  });

  await scenario('09-switching-roles-hides-another-players-active-scene', async page => {
    const original = currentWorld(await state(page));
    await nav(page, 'play');
    await a(page, 'begin-play').click();
    await page.locator('[data-action="play-choice"][data-id="ask"]').click();
    assert.ok((await page.locator('.vn-private-note').innerText()).includes(original.characters[0].motivation));
    await chooseView(page, original.characters[1].id);
    assert.equal(await page.locator('.vn-private-note').count(), 0);
    assert.ok(!(await page.locator('#app').innerText()).includes(original.characters[0].motivation));
    assert.equal(await a(page, 'play-log').count(), 0, 'Other roles cannot open the active character transcript');
    await page.reload();
    await a(page, 'begin-play').waitFor();
    assert.ok((await a(page, 'begin-play').innerText()).includes(original.characters[1].name), 'The restored role is selected for entry after refresh');
    await a(page, 'begin-play').click();
    assert.equal((await state(page)).play.characterId, original.characters[1].id);
  });

  await scenario('10-editing-a-group-private-fact-preserves-membership', async page => {
    await nav(page, 'publish');
    const module = await downloadedJson(page);
    module.world.facts.push({ id: 'shared-secret', text: '只有守夜人与摆渡人知道的短句。', scope: 'world', visibility: [module.world.characters[1].id, module.world.characters[2].id] });
    await a(page, 'import').first().click();
    await a(page, 'pick-module').click();
    await page.locator('#import-file').setInputFiles({ name: 'group-private.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(module)) });
    await modal(page).locator('[data-action="confirm-import"]').click();
    let world = currentWorld(await state(page));
    const groupFact = world.facts.find(f => Array.isArray(f.visibility));
    await nav(page, 'world');
    await page.locator('[role="tab"][data-action="world-tab"][data-tab="facts"]').click();
    await page.locator(`[data-action="edit-fact"][data-id="${groupFact.id}"]`).click();
    assert.equal(await modal(page).locator('[name="visibility"]').inputValue(), 'existing-group');
    await fillModal(page, { text: '更新后的暗号，只给守夜人与摆渡人。' });
    await submitModal(page);
    world = currentWorld(await state(page));
    assert.deepEqual(world.facts.find(f => f.id === groupFact.id).visibility, groupFact.visibility);
    await chooseView(page, world.characters[0].id);
    assert.ok(!(await page.locator('#app').innerText()).includes('更新后的暗号'));
    await chooseView(page, world.characters[1].id);
    assert.ok((await page.locator('#app').innerText()).includes('更新后的暗号'));
  });

  await scenario('11-human-seat-speech-and-custom-play-action-are-recorded', async page => {
    await page.locator('#direction').fill('让角色在渡口核对证据。');
    await a(page, 'run').click();
    await a(page, 'commit').waitFor();
    await a(page, 'seats').first().click();
    await modal(page).locator('[data-action="take-seat"][data-id="shenyan"]').click();
    await page.locator('#human-line').fill('我先请摆渡人核对船票背面的日期。');
    await a(page, 'human-speak').click();
    const line = currentBranch(await state(page)).draft.events.at(-1);
    assert.equal(line.characterId, 'shenyan');
    assert.equal(line.visibility, 'public');
    assert.ok(line.text.includes('船票背面的日期'));
    await nav(page, 'play');
    await a(page, 'begin-play').click();
    await a(page, 'custom-action').click();
    await fillModal(page, { text: '我尝试从河岸另一侧观察钟楼。' });
    await submitModal(page);
    const play = (await state(page)).play;
    assert.equal(play.step, 1);
    assert.ok(play.history.some(e => e.text.includes('河岸另一侧')));
    assert.ok(play.history.some(e => e.text.includes('预写后续')));
  });

  for (const mobile of [false, true]) {
    await scenario(`07-${mobile ? 'mobile' : 'desktop'}-all-concepts-pages-no-overflow`, async page => {
      for (const concept of ['studio', 'atlas', 'theatre']) {
        for (const view of ['home', 'world', 'stage', 'branches', 'diagnostics', 'publish', 'play', 'settings']) {
          await goto(page, view, concept);
          await noOverflow(page, `${concept}/${view}`);
          if (view === 'play') {
            if (await a(page, 'begin-play').count()) await a(page, 'begin-play').click();
            await noOverflow(page, `${concept}/play/active`);
            await page.screenshot({ path: path.join(artifacts, `${concept}-${mobile ? 'mobile' : 'desktop'}-play.png`), fullPage: true });
            await a(page, 'return-author').click();
            await modal(page).locator('[data-action="confirm-author"]').click();
          }
        }
      }
      await page.goto(new URL('index.html', base).href);
      await noOverflow(page, 'concept-picker');
      assert.ok(await page.locator('a[href*="concept="]').count() >= 3);
      await page.goto(new URL('coverage.html', base).href);
      await noOverflow(page, 'coverage');
    }, mobile ? { width: 390, height: 844 } : { width: 1440, height: 1000 });
  }
} finally {
  await browser.close();
  await writeFile(path.join(artifacts, filter ? `results-${filter.replace(/[^a-z0-9-]/gi, '-')}.json` : 'results.json'), JSON.stringify({ base: base.href, results }, null, 2));
}
const failed = results.filter(r => r.status === 'failed');
console.log(`${results.length - failed.length}/${results.length} scenarios passed. Artifacts: ${artifacts}`);
if (failed.length) process.exitCode = 1;
