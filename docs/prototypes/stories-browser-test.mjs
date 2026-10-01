/**
 * File-only, real-browser checks for the three Fireside story prototypes.
 * Run: node docs/prototypes/stories-browser-test.mjs
 * Optional: PLAYWRIGHT_MODULE, TEST_ARTIFACTS, TEST_FILTER.
 * No server is started; every scenario enters by clicking the local gallery.
 */
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '/Users/zinklu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const galleryURL = new URL('./index.html', import.meta.url).href;
const artifacts = process.env.TEST_ARTIFACTS || '/private/tmp/fireside-story-prototypes';
const storageKey = 'fireside-prototype-v1';
const filter = process.env.TEST_FILTER || '';
const desktop = { width: 1440, height: 1000 };
const mobile = { width: 390, height: 844 };
const stories = [
  { sample: 'wuxia', concept: 'studio', hash: 'stage', name: '雾川镇', title: '第七声钟响', scene: 'assets/mist-town.svg', avatars: ['shenyan', 'linwu', 'luli'], names: ['沈砚', '林雾', '陆离'] },
  { sample: 'campus', concept: 'atlas', hash: 'world', name: '青空坂', title: '放学后的第零秒', scene: 'assets/school-twilight.svg', avatars: ['ono-mio', 'asakura-haru', 'nanase-rin'], names: ['小野澪', '朝仓遥', '七濑凛'] },
  { sample: 'cyber', concept: 'theatre', hash: 'play', name: '新阿瓦隆', title: '霓虹断电之后', scene: 'assets/neon-city.svg', avatars: ['nova', 'ash', 'vera'], names: ['诺娃·里德', '艾许·沃克', '维拉·克罗斯'] },
];
assert.equal(new URL(galleryURL).protocol, 'file:');
await mkdir(artifacts, { recursive: true });
const browser = await chromium.launch({ headless: true });
const results = [];
const action = (page, name) => page.locator(`[data-action="${name}"]`);
const modal = page => page.locator('#modal-root');
const state = page => page.evaluate(key => JSON.parse(localStorage.getItem(key)), storageKey);
const worldOf = data => data.worlds.find(world => world.id === data.worldId);
const branchOf = data => { const world = worldOf(data); return world.branches.find(branch => branch.id === world.branchId); };
const expectedAvatars = story => story.avatars.map(name => `assets/${name}.svg`);

async function imagesLoaded(page, label) {
  await page.waitForFunction(() => [...document.images].every(img => img.complete), { timeout: 8000 });
  const broken = await page.locator('img').evaluateAll(images => images.filter(img => !img.complete || !img.naturalWidth).map(img => img.src));
  assert.deepEqual(broken, [], `${label}: all displayed image resources load`);
}
async function noOverflow(page, label) {
  const sizes = await page.evaluate(() => ({ viewport: innerWidth, html: document.documentElement.scrollWidth, body: document.body.scrollWidth }));
  assert.ok(sizes.html <= sizes.viewport + 1 && sizes.body <= sizes.viewport + 1, `${label}: horizontal overflow ${JSON.stringify(sizes)}`);
}
async function responsiveCheck(page, label) {
  await noOverflow(page, `${label} desktop`);
  await page.setViewportSize(mobile);
  await imagesLoaded(page, `${label} mobile`);
  await noOverflow(page, `${label} mobile`);
  await page.setViewportSize(desktop);
}
async function screenshot(page, name) {
  await imagesLoaded(page, name);
  const target = path.join(artifacts, `${name}.png`);
  await page.screenshot({ path: target, fullPage: true });
  return target;
}
async function nav(page, name) {
  await page.locator(`[data-action="nav"][data-page="${name}"]`).first().click();
}
async function closeModal(page) {
  const close = modal(page).locator('[data-action="close"]').first();
  if (await close.count()) await close.click();
}
async function enterFromGallery(page, story) {
  await page.goto(galleryURL);
  await imagesLoaded(page, `${story.sample} gallery`);
  const entry = page.locator(`[data-concept="${story.concept}"] a.enter`);
  const href = await entry.getAttribute('href');
  const target = new URL(href, galleryURL);
  assert.equal(target.searchParams.get('concept'), story.concept);
  assert.equal(target.searchParams.get('sample'), story.sample);
  assert.equal(target.hash, `#${story.hash}`);
  await responsiveCheck(page, `${story.sample} gallery`);
  await screenshot(page, `${story.sample}-gallery`);
  await entry.click();
  await page.locator('.shell').waitFor();
  assert.equal(new URL(page.url()).protocol, 'file:');
  assert.equal(new URL(page.url()).searchParams.get('concept'), story.concept);
  assert.equal(new URL(page.url()).searchParams.has('sample'), false, 'Story entry parameter is consumed so refresh can retain an imported world');
}
async function assertStory(page, story, expectedId) {
  const data = await state(page);
  const world = worldOf(data);
  assert.equal(world.sampleId, story.sample);
  assert.equal(world.name, story.name);
  assert.equal(world.storyTitle, story.title);
  assert.deepEqual(world.characters.map(character => character.avatar), expectedAvatars(story));
  assert.deepEqual(world.characters.map(character => character.name), story.names);
  if (expectedId) assert.equal(world.id, expectedId);
  assert.equal(await page.locator('body').getAttribute('data-sample'), story.sample);
  assert.ok((await page.title()).includes(story.title));
  return world;
}
async function startPlay(page, story) {
  if (!(await action(page, 'begin-play').count())) await nav(page, 'play');
  await imagesLoaded(page, `${story.sample} selection`);
  assert.equal(await page.locator('.stage-backdrop').getAttribute('src'), story.scene);
  assert.deepEqual(await page.locator('.play-cast img').evaluateAll(images => images.map(image => image.getAttribute('src'))), expectedAvatars(story));
  await action(page, 'begin-play').click();
  await page.locator('.vn-choices').waitFor();
  assert.equal((await state(page)).play.context.sampleId, story.sample);
  assert.equal(await page.locator('.stage-backdrop').getAttribute('src'), story.scene);
  assert.deepEqual(await page.locator('.stage-characters img').evaluateAll(images => images.map(image => image.getAttribute('src'))), expectedAvatars(story));
  await responsiveCheck(page, `${story.sample} playing`);
}
async function makeChoices(page, story) {
  for (let index = 0; index < 3; index++) {
    const before = (await state(page)).play;
    assert.equal(before.status, 'playing');
    assert.ok(before.scene.choices.length > 0);
    const choice = index % 2 === 0 ? before.scene.choices[0] : before.scene.choices.at(-1);
    const button = action(page, 'play-choice').filter({ hasText: choice.text });
    assert.equal(await button.count(), 1);
    await button.click();
    const after = (await state(page)).play;
    assert.equal(after.step, before.step + 1);
  }
  assert.equal((await state(page)).play.status, 'finished');
  await action(page, 'finish-play').waitFor();
  assert.ok((await page.locator('.ending').innerText()).trim().length > 0);
  await noOverflow(page, `${story.sample} ending`);
}
async function downloadModule(page, story) {
  await nav(page, 'publish');
  await page.locator('[data-action="publish-type"][data-type="module"]').click();
  await page.locator('[data-change="export-format"]').selectOption('json');
  await page.locator('[data-change="export-audience"]').selectOption('author');
  const waiting = page.waitForEvent('download');
  await action(page, 'download').click();
  const downloaded = await waiting;
  assert.equal(await downloaded.failure(), null);
  const output = path.join(artifacts, `${story.sample}-roundtrip.json`);
  await downloaded.saveAs(output);
  const data = JSON.parse(await readFile(output, 'utf8'));
  assert.equal(data.format, 'fireside-module');
  assert.equal(data.world.sampleId, story.sample);
  assert.equal(data.world.name, story.name);
  assert.deepEqual(data.world.characters.map(character => character.avatar), expectedAvatars(story));
  assert.ok(data.world.facts.every(fact => fact.scope === 'world'));
  assert.equal(data.story, undefined, 'A module does not carry a previous playthrough');
  await closeModal(page);
  return { output, data };
}
async function importDownloaded(page, story, output, previousId, previousCount) {
  await page.locator('[data-action="import"]:visible').first().click();
  await action(page, 'pick-module').click();
  await page.locator('#import-file').setInputFiles(output);
  await modal(page).locator('[data-action="confirm-import"]').waitFor();
  assert.ok((await modal(page).innerText()).includes(story.name));
  await modal(page).locator('[data-action="confirm-import"]').click();
  const imported = await assertStory(page, story);
  assert.notEqual(imported.id, previousId);
  assert.equal(imported.imported, true);
  assert.equal((await state(page)).worlds.length, previousCount + 1);
  assert.equal(imported.branches.length, 1);
  assert.equal(branchOf(await state(page)).acts.length, 0);
  assert.equal(await page.locator('.stage-backdrop').getAttribute('src'), story.scene);
  await page.reload();
  await page.locator('.shell').waitFor();
  await assertStory(page, story, imported.id);
  assert.equal(worldOf(await state(page)).imported, true, 'Refresh must not switch back to the built-in story');
  return imported;
}
async function scenario(name, fn) {
  if (filter && !name.includes(filter)) return;
  const context = await browser.newContext({ viewport: desktop, acceptDownloads: true, reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const errors = [], external = [];
  function monitor(target) {
    target.on('pageerror', error => errors.push(`pageerror: ${error.message}`));
    target.on('console', message => { if (message.type() === 'error') errors.push(`console: ${message.text()}`); });
    target.on('request', request => { if (!['file:', 'data:', 'blob:'].includes(new URL(request.url()).protocol)) external.push(request.url()); });
    target.on('requestfailed', request => errors.push(`resource: ${request.url()} ${request.failure()?.errorText}`));
  }
  monitor(page);
  context.on('page', monitor);
  try {
    await fn(page);
    assert.deepEqual(external, [], 'The standalone prototype makes no network requests');
    assert.deepEqual(errors, [], 'No console errors, page exceptions, or failed resources');
    results.push({ name, status: 'passed', networkRequests: external.length });
    console.log(`PASS ${name}`);
  } catch (error) {
    const failure = path.join(artifacts, `${name}-failure.png`);
    await page.screenshot({ path: failure, fullPage: true }).catch(() => {});
    results.push({ name, status: 'failed', error: error.stack || String(error), browserErrors: errors, networkRequests: external, screenshot: failure });
    console.error(`FAIL ${name}\n${error.stack || error}\n${errors.join('\n')}`);
  } finally { await context.close(); }
}

try {
  for (const story of stories) {
    await scenario(`file-${story.sample}-full-roundtrip`, async page => {
      await enterFromGallery(page, story);
      const original = await assertStory(page, story);
      const initial = await state(page);
      assert.equal(initial.worlds.filter(world => !world.imported && world.sampleId).length, 3);
      await responsiveCheck(page, `${story.sample} landing`);
      await screenshot(page, `${story.sample}-landing`);
      await page.reload();
      await page.locator('.shell').waitFor();
      await assertStory(page, story, original.id);
      await startPlay(page, story);
      await screenshot(page, `${story.sample}-playing`);
      await page.setViewportSize(mobile);
      await screenshot(page, `${story.sample}-playing-mobile`);
      await page.setViewportSize(desktop);
      await makeChoices(page, story);
      const beforeWriteback = worldOf(await state(page));
      const oldCanon = beforeWriteback.canonId;
      const oldBranchCount = beforeWriteback.branches.length;
      await action(page, 'finish-play').click();
      await modal(page).locator('[data-action="confirm-author"][data-finish="true"]').click();
      let data = await state(page);
      assert.equal(data.viewCharacterId, null);
      assert.equal(worldOf(data).canonId, oldCanon);
      assert.equal(worldOf(data).branches.length, oldBranchCount + 1);
      assert.equal(branchOf(data).playId, data.play.id);
      assert.ok(branchOf(data).acts[0].events.length >= 7);
      const { output } = await downloadModule(page, story);
      await importDownloaded(page, story, output, original.id, data.worlds.length);
      await startPlay(page, story);
      assert.equal((await state(page)).play.step, 0);
      await screenshot(page, `${story.sample}-imported-playing`);
    });
  }

  await scenario('file-old-state-migration-preserves-user-content', async page => {
    const story = stories[0];
    await enterFromGallery(page, story);
    await startPlay(page, story);
    const firstChoice = (await state(page)).play.scene.choices[0];
    await action(page, 'play-choice').filter({ hasText: firstChoice.text }).click();
    await action(page, 'save-game').click();
    await modal(page).locator('[name="name"]').fill('旧版本留下的真实游玩存档');
    await modal(page).locator('[type="submit"]').click();
    await page.waitForFunction(() => !document.querySelector('#modal-root form'));
    const legacy = await state(page);
    delete legacy.sampleCatalogVersion;
    const oldWorld = worldOf(legacy);
    delete oldWorld.sampleId;
    oldWorld.premise = '用户在旧版本写下的设定，迁移时必须完整保留。';
    oldWorld.characters[0].motivation = '用户自行修订的角色动机。';
    legacy.worlds = [oldWorld];
    legacy.profile.name = '旧世界的记录者';
    legacy.profile.avatar = 'assets/linwu.svg';
    legacy.preferences.theme = 'forest';
    delete legacy.play.context.sampleId;
    legacy.saves.forEach(save => { delete save.play.context.sampleId; });
    const saved = legacy.saves[0];
    const expected = { worldId: oldWorld.id, premise: oldWorld.premise, motivation: oldWorld.characters[0].motivation, profile: legacy.profile, saveId: saved.id, saveName: saved.name, history: saved.play.history, step: saved.play.step };
    await page.evaluate(({ key, value }) => localStorage.setItem(key, JSON.stringify(value)), { key: storageKey, value: legacy });
    // Navigate to a newly created page to avoid the old page's beforeunload handler
    // overwriting the deliberately seeded fixture with its in-memory state.
    const next = await page.context().newPage();
    await next.goto(page.url());
    await next.locator('.shell').waitFor();
    for (let pass = 0; pass < 3; pass++) {
      const migrated = await state(next);
      assert.equal(migrated.worlds.length, 3, 'Repeated startup adds each missing built-in world once');
      assert.deepEqual(migrated.worlds.map(world => world.sampleId).sort(), ['campus', 'cyber', 'wuxia']);
      assert.equal(migrated.worldId, expected.worldId);
      assert.equal(worldOf(migrated).premise, expected.premise);
      assert.equal(worldOf(migrated).characters[0].motivation, expected.motivation);
      assert.deepEqual(migrated.profile, expected.profile);
      assert.equal(migrated.preferences.theme, 'forest');
      assert.equal(migrated.saves.length, legacy.saves.length);
      const preserved = migrated.saves.find(save => save.id === expected.saveId);
      assert.equal(preserved.name, expected.saveName);
      assert.equal(preserved.play.step, expected.step);
      assert.deepEqual(preserved.play.history, expected.history);
      assert.equal(preserved.play.context.sampleId, 'wuxia');
      await next.reload();
      await next.locator('.shell').waitFor();
    }
    await imagesLoaded(next, 'migrated state');
    await screenshot(next, 'old-state-migration');
    await next.close();
  });
} finally {
  await browser.close();
  const report = { entry: galleryURL, source: fileURLToPath(import.meta.url), executedAt: new Date().toISOString(), results };
  await writeFile(path.join(artifacts, 'stories-report.json'), JSON.stringify(report, null, 2));
}
if (results.some(result => result.status !== 'passed')) process.exitCode = 1;
console.log(`\n${results.filter(result => result.status === 'passed').length}/${results.length} file-only scenarios passed. Artifacts: ${artifacts}`);
