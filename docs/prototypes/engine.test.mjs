import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

const source = await readFile(new URL('./engine.js', import.meta.url), 'utf8');
const plain = value => JSON.parse(JSON.stringify(value));
function makeStore(memory = new Map()) {
  const localStorage = { getItem: key => memory.get(key) ?? null, setItem: (key, value) => memory.set(key, value) };
  const context = vm.createContext({ window: { localStorage }, Date, JSON });
  vm.runInContext(source, context);
  return { store: new context.window.FiresideEngine.Store('test'), memory, Store: context.window.FiresideEngine.Store, catalog: context.window.FiresideEngine.catalog };
}

test('seed contains a world, six reusable facts, two lines, and distinct role knowledge', () => {
  const { store } = makeStore();
  assert.equal(store.world.name, '雾川镇');
  assert.equal(store.world.facts.filter(f => f.scope === 'world').length, 6);
  assert.equal(store.world.branches.length, 2);
  assert.equal(store.branch.acts.length, 2);
  const secret = store.world.facts.find(f => f.visibility === 'gm');
  assert.ok(store.visibleFacts(null).includes(secret));
  assert.ok(!store.visibleFacts('shenyan').includes(secret));
  const privateEvent = store.visibleEvents('linwu').find(e => e.visibility === 'linwu');
  assert.ok(privateEvent);
  assert.ok(!store.visibleEvents('shenyan').some(e => e.id === privateEvent.id));
  store.setBranch(store.world.branches[1].id);
  assert.equal(store.visibleEvents('shenyan').filter(e => e.kind === 'private').length, 0);
  assert.ok(store.visibleEvents('luli').some(e => Array.isArray(e.visibility)));
  assert.ok(store.visibleEvents('shenyan').some(e => e.text.includes('低声交谈')));
});

test('each parallel line retains its own draft and edits do not mutate shared history', () => {
  const { store } = makeStore();
  const main = store.branch;
  const original = plain(main.acts);
  const draft = store.runAct('把真相公开');
  assert.equal(draft.tokens, 0);
  const other = store.world.branches[1];
  store.setBranch(other.id);
  assert.equal(store.branch.draft, null);
  const otherDraft = store.runAct('保留秘密');
  store.commitAct();
  assert.equal(other.acts.at(-1).id, otherDraft.id);
  store.setBranch(main.id);
  assert.equal(store.branch.draft.id, draft.id);
  assert.deepEqual(plain(main.acts), original);
  store.discardAct();
  const fork = store.forkBranch(main.acts[0].id, '回到渡口');
  assert.equal(fork.acts.length, 1);
  fork.acts[0].events[0].text = '这只是另一条线的修改';
  assert.notEqual(main.acts[0].events[0].text, fork.acts[0].events[0].text);
  assert.equal(main.draft, null);
  const forkAgain = store.forkBranch(fork.acts[0].id, '继续回看');
  assert.equal(forkAgain.parentId, fork.id);
});

test('candidate acceptance remains local until explicitly promoted; scripts use selected line', () => {
  const { store } = makeStore();
  const candidate = store.world.candidates[0];
  const fact = store.acceptCandidate(candidate.id);
  assert.equal(fact.scope, 'story');
  assert.equal(store.acceptCandidate(candidate.id).id, fact.id);
  assert.ok(!store.exportModule().world.facts.some(f => f.id === fact.id));
  const mainId = store.branch.id;
  store.setBranch(store.world.branches[1].id);
  assert.ok(!store.visibleFacts().some(f => f.id === fact.id));
  const picked = store.cherryPickFact(fact.id);
  assert.equal(picked.branchId, store.branch.id);
  assert.notEqual(picked.id, fact.id);
  store.promoteFact(fact.id);
  assert.ok(store.exportModule().world.facts.some(f => f.id === fact.id));
  assert.ok(store.visibleFacts().some(f => f.id === fact.id));
  store.runAct('隐瞒');
  const script = store.exportScript();
  assert.equal(script.story.name, store.branch.name);
  assert.notEqual(store.branch.id, mainId);
  assert.equal(script.story.acts.length, 2);
  assert.ok(!JSON.stringify(script).includes(store.branch.draft.id));
  const explicit = store.exportScript(mainId);
  assert.equal(explicit.story.name, store.world.branches.find(b => b.id === mainId).name);
  assert.throws(() => store.exportScript('missing'), /有效/);
});

test('forking an earlier act does not inherit story facts authored in later acts or drafts', () => {
  const { store } = makeStore();
  const firstActId = store.branch.acts[0].id;
  const secondActId = store.branch.acts[1].id;
  const later = store.addFact('第二幕以后才决定的本次故事设定', 'story');
  assert.equal(later.actId, secondActId);
  const draft = store.runAct('检查原始记录');
  const duringDraft = store.addFact('试演第三幕才出现的本次故事设定', 'story');
  assert.equal(duringDraft.actId, draft.id);
  const fork = store.forkBranch(firstActId, '从第一幕出发');
  assert.ok(!store.visibleFacts().some(f => f.text === later.text || f.text === duringDraft.text));
  assert.ok(store.visibleFacts().some(f => f.scope === 'story' && f.branchId === fork.id && !f.actId));
});

test('screenplay exports exclude facts belonging to an unfinished or discarded draft', () => {
  const { store } = makeStore();
  const committedFact = store.addFact('已经定稿时写下的故事约束', 'story');
  store.runAct('保管记录');
  const draftFact = store.addFact('只在草稿中写下的发现', 'story');
  const worldFact = store.addFact('作者明确赋予整个世界的规则', 'world');
  let exported = store.exportScript().world.facts;
  assert.ok(exported.some(f => f.id === committedFact.id));
  assert.ok(exported.some(f => f.id === worldFact.id));
  assert.ok(!exported.some(f => f.id === draftFact.id));
  store.discardAct();
  assert.ok(!store.exportScript().world.facts.some(f => f.id === draftFact.id));
  assert.ok(!store.world.facts.some(f => f.id === draftFact.id), 'Discarding a scene also discards its local discoveries');
  store.runAct('再检查记录');
  const confirmedFact = store.addFact('这次会定稿的发现', 'story');
  store.commitAct();
  assert.ok(store.exportScript().world.facts.some(f => f.id === confirmedFact.id));
});

test('discarded scene facts and candidates cannot leak into later knowledge, rehearsal, or forks', () => {
  const { store } = makeStore();
  const parentAct = store.branch.acts[0].id;
  const draft = store.runAct('探索遗失的名单');
  const localFact = store.addFact('仅这份试演存在的失踪者名单。', 'story');
  const worldFact = store.addFact('作者明确保存为世界规则的墨水颜色。', 'world');
  store.world.candidates.push({ id: 'draft-candidate', text: '仅本幕发现', actId: draft.id, branchId: store.branch.id, status: 'pending', visibility: 'public' });
  assert.ok(store.visibleFacts('shenyan').some(f => f.id === localFact.id));
  store.discardAct();
  assert.ok(!store.visibleFacts(null).some(f => f.id === localFact.id));
  assert.ok(store.visibleFacts('shenyan').some(f => f.id === worldFact.id));
  assert.ok(!store.world.candidates.some(c => c.id === 'draft-candidate'));
  const next = store.runAct('再核对一次');
  assert.ok(!JSON.stringify(next).includes(localFact.text));
  store.discardAct();
  store.forkBranch(parentAct, '从未见到名单');
  assert.ok(!store.visibleFacts(null).some(f => f.text === localFact.text));
  const orphan = { ...localFact, branchId: store.branch.id, id: 'legacy-orphan' };
  store.world.facts.push(orphan);
  assert.ok(!store.visibleFacts(null).some(f => f.id === orphan.id), 'Legacy orphan records remain outside the visible timeline');
});

test('export → import → play → save → restore → finish preserves source world and secret visibility', () => {
  const { store, Store } = makeStore();
  store.addFact('只有林雾知道的钥匙位置', 'world', 'linwu');
  store.addFact('摆渡人与守夜人的暗号', 'world', ['linwu', 'luli']);
  const oldWorld = plain(store.world);
  const oldCanon = oldWorld.canonId;
  const module = store.exportModule();
  assert.equal(module.format, 'fireside-module');
  assert.ok(!JSON.stringify(module).includes('events'));
  assert.ok(!JSON.stringify(module).includes('潮湿的船票'));
  const imported = store.importModule(module);
  assert.notEqual(imported.id, oldWorld.id);
  assert.deepEqual(plain(store.data.worlds[0]), oldWorld);
  assert.equal(imported.branches.length, 1);
  assert.equal(imported.branches[0].acts.length, 0);
  assert.equal(imported.candidates.length, 0);
  const lin = imported.characters.find(c => c.name === '林雾');
  const shen = imported.characters.find(c => c.name === '沈砚');
  assert.notEqual(lin.id, 'linwu');
  assert.ok(store.visibleFacts(lin.id).some(f => f.text.includes('钥匙位置')));
  assert.ok(!store.visibleFacts(shen.id).some(f => f.text.includes('钥匙位置')));
  assert.ok(!store.visibleFacts(shen.id).some(f => Array.isArray(f.visibility)));
  assert.ok(store.visibleFacts(lin.id).some(f => Array.isArray(f.visibility)));
  store.startPlay(shen.id);
  assert.ok(store.data.play.scene.text.includes(imported.name));
  assert.ok(!store.data.play.context.facts.some(f => f.visibility === 'gm'));
  store.playChoice('observe');
  const save = store.saveGame('旧街的分岔');
  const savedPlay = plain(store.data.play);
  store.playChoice('share');
  store.playChoice('publish');
  assert.equal(store.data.play.status, 'finished');
  assert.equal(store.data.play.step, 3);
  const completed = store.finishPlay();
  assert.equal(completed.branch.acts.length, 1);
  assert.ok(completed.act.events.some(e => e.choiceId === 'publish'));
  assert.equal(store.world.canonId, imported.canonId);
  assert.notEqual(store.world.canonId, completed.branch.id);
  assert.deepEqual(plain(store.data.worlds[0]), oldWorld);
  assert.equal(store.data.worlds[0].canonId, oldCanon);
  assert.equal(store.finishPlay().branch.id, completed.branch.id);
  const restored = new Store('test');
  restored.loadGame(save.id);
  assert.equal(restored.data.play.step, savedPlay.step);
  assert.equal(restored.data.play.nodeId, savedPlay.nodeId);
  assert.deepEqual(plain(restored.data.play.history), savedPlay.history);
  restored.playChoice('protect');
  restored.playChoice('safekeep');
  const alternate = restored.finishPlay();
  assert.notEqual(alternate.branch.id, completed.branch.id);
  assert.notEqual(restored.data.play.ending.title, completed.play.ending.title);
  assert.ok(restored.world.branches.some(b => b.id === completed.branch.id));
});

test('arbitrary worlds use their own cast and facts in the authored play fixture', () => {
  const { store } = makeStore();
  store.createWorld('火星九号', '一艘失去导航的飞船正在接近陌生星球。');
  store.addFact('船上只剩下三日氧气。');
  const captain = store.addCharacter({ name: '季夏', role: '飞船舰长', motivation: '让所有船员返回地球。', secret: '她曾来过这里。' });
  store.addFact('休眠舱有隐藏乘客。', 'world', 'gm');
  store.startPlay(captain.id);
  assert.ok(store.data.play.scene.text.includes('季夏'));
  assert.ok(store.data.play.scene.text.includes('火星九号'));
  assert.ok(store.data.play.scene.text.includes('三日氧气'));
  assert.ok(!JSON.stringify(store.data.play).includes('隐藏乘客'));
  store.playChoice('我先检查船员通讯');
  assert.ok(store.data.play.history.some(e => e.text.includes('预写后续')));
  assert.equal(store.data.play.step, 1);
});

test('private character motivation remains a personal scene note, never a public play event', () => {
  const { store } = makeStore();
  const character = store.world.characters[0];
  store.startPlay(character.id);
  store.playChoice('ask');
  assert.ok(store.data.play.scene.privateNote.includes(character.motivation));
  assert.ok(!store.data.play.scene.text.includes(character.motivation));
  assert.ok(!store.data.play.history.some(e => e.visibility === 'public' && e.text.includes(character.motivation)));
  store.playChoice('protect');
  store.playChoice('safekeep');
  store.finishPlay();
  const publicEvents = store.exportScript().story.acts.flatMap(a => a.events).filter(e => e.visibility === 'public');
  assert.ok(!publicEvents.some(e => e.text.includes(character.motivation)));
  assert.ok(!publicEvents.some(e => e.text.includes(character.secret)));
});

test('invalid imports fail atomically and unsafe avatar paths are not accepted', () => {
  const { store } = makeStore();
  const original = plain(store.data);
  const mod = store.exportModule();
  mod.world.facts.push({ text: '错误的私密设定', visibility: 'missing' });
  assert.throws(() => store.importModule(mod), /无法对应/);
  assert.deepEqual(plain(store.data), original);
  assert.throws(() => store.importModule(store.exportScript()), /剧本文件/);
  const good = store.exportModule();
  good.world.characters[0].avatar = 'javascript:alert(1)';
  good.world.name = '<script>something</script>';
  good.world.events = [{ text: '不应被导入的事件' }];
  const world = store.importModule(good);
  assert.equal(world.characters[0].avatar, 'assets/shenyan.svg');
  assert.ok(!world.name.includes('<'));
  assert.ok(!JSON.stringify(world).includes('不应被导入的事件'));
});

test('TRPG includes public deterministic adjudication and author-only table talk', () => {
  const { store } = makeStore();
  store.updateWorld({ mode: 'trpg' });
  const draft = store.runAct('探索钟楼');
  assert.ok(!draft.events.some(e => e.speaker === '导演手记'));
  assert.ok(draft.events.some(e => e.speaker === '主持人障碍备忘'));
  assert.ok(store.visibleEvents('shenyan', draft).some(e => e.speaker === '裁定记录'));
  assert.ok(!store.visibleEvents('shenyan', draft).some(e => e.speaker === '桌外'));
  assert.ok(store.visibleEvents(null, draft).some(e => e.speaker === '桌外'));
  assert.equal(draft.tokens, 0);
});

test('unavailable storage is visible without discarding in-memory work', () => {
  const context = vm.createContext({ window: {}, Date, JSON });
  vm.runInContext(source, context);
  const store = new context.window.FiresideEngine.Store();
  store.createWorld('离线世界');
  assert.equal(store.world.name, '离线世界');
  assert.match(store.storageError, /导出/);
});

test('the three built-in worlds have independent genres, casts, established scenes, and rehearsals', () => {
  const { store, catalog } = makeStore();
  assert.equal(store.data.worlds.length, 3);
  const expected = [
    ['wuxia', '雾川镇', '第七声钟响', 'shenyan', '门派'],
    ['campus', '青空坂', '放学后的第零秒', 'ono-mio', '广播'],
    ['cyber', '新阿瓦隆', '霓虹断电之后', 'nova', '记忆'],
  ];
  const titles = [], candidates = [], adjudications = [];
  for (const [sampleId, name, storyTitle, firstId, distinctive] of expected) {
    const world = store.data.worlds.find(w => w.sampleId === sampleId);
    store.data.worldId = world.id;
    assert.equal(world.name, name);
    assert.equal(world.storyTitle, storyTitle);
    assert.equal(world.characters.length, 3);
    assert.equal(world.characters[0].id, firstId);
    assert.equal(world.facts.filter(f => f.scope === 'world').length, 6);
    assert.ok(world.facts.some(f => f.visibility === 'gm'));
    assert.ok(world.facts.some(f => f.text === catalog[sampleId].conflictExisting), 'Conflict examples match an entire existing fact');
    assert.equal(world.branches.length, 2);
    assert.ok(world.branches.every(b => b.acts.length === 2));
    assert.notEqual(world.branches[0].acts[1].title, world.branches[1].acts[1].title);
    const act = store.runAct();
    assert.ok(JSON.stringify(act).includes(distinctive));
    if (sampleId !== 'wuxia') assert.ok(!JSON.stringify(act).includes('钟楼'));
    titles.push(act.title); candidates.push(act.summary.candidates[0]);
    store.discardAct(); store.updateWorld({ mode: 'trpg' });
    const tabletop = store.runAct();
    adjudications.push(tabletop.events.find(e => e.speaker === '裁定记录').text);
    assert.ok(!store.visibleEvents(firstId, tabletop).some(e => e.speaker === '桌外'));
    store.discardAct();
  }
  assert.equal(new Set(titles).size, 3);
  assert.equal(new Set(candidates).size, 3);
  assert.equal(new Set(adjudications).size, 3);
});

test('each sample round-trips as its own playable story with distinct choices and two endings', () => {
  const { store } = makeStore();
  const builtins = [...store.data.worlds];
  const allEndingTitles = new Set(), firstChoices = new Set();
  for (const builtin of builtins) {
    store.data.worldId = builtin.id;
    const original = plain(builtin);
    const module = store.exportModule();
    assert.equal(module.world.sampleId, builtin.sampleId);
    assert.ok(!JSON.stringify(module).includes('"events"'));
    const imported = store.importModule(module);
    assert.equal(imported.sampleId, builtin.sampleId);
    assert.ok(imported.characters.every(c => /^assets\/[a-z-]+\.svg$/.test(c.avatar)));
    assert.equal(imported.branches[0].acts.length, 0);
    assert.equal(imported.facts.filter(f => f.visibility === 'gm').length, 1);
    const character = imported.characters[0];
    store.startPlay(character.id);
    firstChoices.add(store.data.play.scene.choices[0].id);
    assert.ok(store.data.play.scene.text.includes(imported.name) || store.data.play.scene.location.includes(imported.name));
    assert.ok(store.data.play.scene.background.startsWith('assets/'));
    assert.ok(!store.data.play.context.facts.some(f => f.visibility === 'gm'));
    const saved = store.saveGame(`${builtin.sampleId}-开场`);
    for (let step = 0; step < 3; step++) store.playChoice(store.data.play.scene.choices[0].id);
    assert.equal(store.data.play.status, 'finished');
    const firstEnding = store.data.play.ending.title;
    allEndingTitles.add(firstEnding);
    const firstLine = store.finishPlay().branch;
    store.loadGame(saved.id);
    assert.equal(store.data.play.context.sampleId, builtin.sampleId);
    for (let step = 0; step < 3; step++) store.playChoice(store.data.play.scene.choices[1].id);
    assert.notEqual(store.data.play.ending.title, firstEnding);
    allEndingTitles.add(store.data.play.ending.title);
    const secondLine = store.finishPlay().branch;
    assert.notEqual(secondLine.id, firstLine.id);
    assert.equal(store.exportScript().world.sampleId, builtin.sampleId);
    assert.deepEqual(plain(store.data.worlds.find(w => w.id === builtin.id)), original);
    assert.ok(!store.data.play.history.some(e => e.visibility === 'public' && e.text.includes(character.motivation)));
    if (builtin.sampleId !== 'wuxia') assert.ok(!JSON.stringify(store.data.play.history).includes('钟楼'));
  }
  assert.equal(allEndingTitles.size, 6);
  assert.equal(firstChoices.size, 3);
});

test('custom worlds retain a neutral generic rehearsal and play story through module import', () => {
  const { store } = makeStore();
  store.createWorld('沙海邮局', '信件只能由沙行鲸带到远方。');
  store.addCharacter({ name: '阿砂', role: '送信人', motivation: '送达最后一封信。' });
  store.addFact('沙行鲸每次停留三天。');
  const module = store.exportModule();
  assert.equal(module.world.sampleId, null);
  const imported = store.importModule(module);
  assert.equal(imported.sampleId, null);
  const act = store.runAct();
  assert.ok(!/钟楼|青空坂|新阿瓦隆|归雁门/.test(JSON.stringify(act)));
  store.startPlay(imported.characters[0].id);
  assert.ok(store.data.play.scene.text.includes('沙行鲸'));
  assert.equal(store.data.play.scene.background, 'assets/library-world.svg');
  assert.ok(!/钟楼|青空坂|新阿瓦隆/.test(store.data.play.scene.text));
  const invalid = plain(module); invalid.world.sampleId = 'not-a-real-story';
  const count = store.data.worlds.length;
  assert.throws(() => store.importModule(invalid), /类型无效/);
  assert.equal(store.data.worlds.length, count);
});

test('legacy storage receives new samples once without overwriting edits, saves, or active world', () => {
  const { store, memory, Store } = makeStore();
  const old = store.data.worlds[0];
  store.data.worlds = [old];
  store.updateWorld({ name: '被作者改名的雾川', premise: '作者已经改写的开场。' });
  store.updateCharacter('shenyan', { motivation: '用户自己的动机。' });
  store.startPlay('shenyan'); store.playChoice('ask'); store.saveGame('升级前的进度');
  store.data.preferences.theme = 'forest';
  store.data.profile.name = '保留这个称呼';
  delete store.data.sampleCatalogVersion; delete old.sampleId;
  delete store.data.play.context.sampleId;
  store.data.saves.forEach(s => delete s.play.context.sampleId);
  store.save();
  const oldSnapshot = plain(old), originalId = old.id;
  const updated = new Store('test');
  assert.equal(updated.data.worlds.length, 3);
  assert.equal(updated.data.worldId, originalId);
  assert.equal(updated.world.sampleId, 'wuxia');
  const currentWithoutMetadata = plain(updated.world); delete currentWithoutMetadata.sampleId;
  assert.deepEqual(currentWithoutMetadata, oldSnapshot);
  assert.equal(updated.data.play.step, 1);
  assert.equal(updated.data.play.context.sampleId, 'wuxia');
  assert.equal(updated.data.saves[0].name, '升级前的进度');
  assert.equal(updated.data.saves[0].play.context.sampleId, 'wuxia');
  assert.equal(updated.data.preferences.theme, 'forest');
  assert.equal(updated.data.profile.name, '保留这个称呼');
  const again = new Store('test');
  assert.equal(again.data.worlds.length, 3);
  assert.equal(again.data.sampleCatalogVersion, 2);
  again.data.worlds = again.data.worlds.filter(w => w.sampleId !== 'campus');
  again.save();
  assert.equal(new Store('test').data.worlds.length, 2, 'A sample deliberately deleted after upgrade is not resurrected');
  assert.ok(memory.get('test').includes('保留这个称呼'));
});

test('an imported sample does not replace a missing built-in during a legacy upgrade', () => {
  const { store, Store } = makeStore();
  store.data.worldId = store.data.worlds.find(w => w.sampleId === 'campus').id;
  const imported = store.importModule(store.exportModule());
  store.data.worlds = [imported];
  delete store.data.sampleCatalogVersion;
  store.save();
  const upgraded = new Store('test');
  assert.equal(upgraded.data.worldId, imported.id);
  assert.equal(upgraded.data.worlds.filter(w => !w.imported).length, 3);
  assert.equal(upgraded.data.worlds.filter(w => w.sampleId === 'campus').length, 2);
  assert.equal(new Store('test').data.worlds.length, 4);
});

test('picking a sample discovery into another line anchors it to that line and preserves its source', () => {
  const { store } = makeStore();
  for (const sampleId of ['campus', 'cyber']) {
    store.data.worldId = store.data.worlds.find(w => w.sampleId === sampleId).id;
    const original = store.acceptCandidate(store.world.candidates[0].id);
    const sourceId = original.branchId;
    store.setBranch(store.world.branches[1].id);
    const picked = store.cherryPickFact(original.id);
    assert.equal(picked.sourceFactId, original.id);
    assert.equal(picked.actId, store.branch.acts.at(-1).id);
    assert.ok(store.visibleFacts(null).some(f => f.id === picked.id));
    assert.ok(store.exportScript().world.facts.some(f => f.id === picked.id));
    assert.equal(store.world.facts.find(f => f.id === original.id).branchId, sourceId);
    store.forkBranch(store.branch.acts[0].id, '摘取之前');
    assert.ok(!store.visibleFacts(null).some(f => f.sourceFactId === original.id));
  }
});
