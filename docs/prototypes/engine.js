/* Fireside prototype data engine. Authored demonstrations only; no model or network calls. */
(function (root) {
  'use strict';
  const clone = value => JSON.parse(JSON.stringify(value));
  let sequence = 0;
  const uid = prefix => `${prefix}-${Date.now().toString(36)}-${(++sequence).toString(36)}`;
  const clean = (value, max = 4000) => String(value == null ? '' : value)
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F<>]/g, '').slice(0, max).trim();
  const required = (value, label, max) => {
    if (typeof value !== 'string' || !clean(value, max)) throw new Error(`请填写${label}。`);
    return clean(value, max);
  };
  const avatar = (value, fallback = 'assets/shenyan.svg') => {
    if (typeof value !== 'string') return fallback;
    if (/^assets\/(shenyan|linwu|luli|ono-mio|asakura-haru|nanase-rin|nova|ash|vera)\.svg$/.test(value)) return value;
    if (/^data:image\/(png|jpeg|webp|gif);base64,[a-zA-Z0-9+/=]+$/.test(value) && value.length < 1500000) return value;
    if (value.length <= 12 && !/[<>/:]/.test(value)) return clean(value, 12) || fallback;
    return fallback;
  };
  const canSee = (visibility, characterId) => characterId == null || visibility === 'public' ||
    visibility === characterId || (Array.isArray(visibility) && visibility.includes(characterId));
  const event = (speaker, text, visibility = 'public', kind = 'speech', characterId = null) =>
    ({ id: uid('event'), speaker, text, visibility, kind, characterId });
  const makeBranch = (name, acts = []) => ({ id: uid('line'), name, parentId: null, forkActId: null, acts, draft: null });
  const catalog = {
    wuxia: { label: '中式 · 武侠悬疑', scene: 'assets/mist-town.svg', time: '秋分 · 夜', defaultDirection: '让门派旧案遇上守夜人的承诺；有人想公开证据，有人想保全故人。', obstacle: '守夜人拒绝交出钟室铜钥匙；可以证明门派信物、循旧渡口潜入，或以承诺换一次会面。', diceAction: '辨认门派信物上的旧刻痕', conflictExisting: '钟楼每夜敲响六次。镇民约定，不在钟响时呼唤亡者的名字。', conflictNew: '钟楼每夜敲响七次。镇民约定，不在钟响时呼唤亡者的名字。', hookObservation: '第 1 幕的父亲手稿与第 2 幕的旧船票，都指向七年前门派之间的一次失约；目前还没有人解释两件证物为何同时出现。' },
    campus: { label: '日式 · 青春科幻', scene: 'assets/school-twilight.svg', time: '校庆前日 · 17:17', defaultDirection: '让三人发现多出的一分钟；有人想公布实验记录，有人只想保住明天的约定。', obstacle: '天文台控制柜被校庆供电锁定；可以重接信号、向广播部借频，或等到下一次 17:17。', diceAction: '同步天文台与广播室的时钟信号', conflictExisting: '校园电子钟每天在 17:17 停留一分钟，机械钟继续走动。', conflictNew: '校园电子钟与机械钟每天都在 17:17 同时停留一分钟。', hookObservation: '第 1 幕的第六十一秒录音与第 2 幕没有落日的底片，记录了同一次异常；三人尚未确认装置保存的是时间，还是未履行的约定。' },
    cyber: { label: '美式 · 赛博朋克', scene: 'assets/neon-city.svg', time: '雨夜 · 02:40', defaultDirection: '让记忆信使与企业稽核官对照债务证据；自由与城市继续供电之间必须有人作出取舍。', obstacle: '企业公证节点拒绝未授权记忆接入；可以绕过离网接口、申请人工复核，或用自己的记忆作担保。', diceAction: '校验断网节点的记忆签名', conflictExisting: '记忆租约必须取得当事人的主动签名，才能被企业公证节点执行。', conflictNew: '记忆租约可以由企业代理签名，再由公证节点自动执行。', hookObservation: '第 1 幕的空白记忆匣与第 2 幕的重复租约使用同一枚签名；现有记录尚未说明是谁在不断续租已经偿清的记忆。' },
    generic: { label: '原创 · 自定义世界', scene: 'assets/library-world.svg', time: '此刻', defaultDirection: '让角色面对世界里已经写下的约束，各自选择下一步行动。', obstacle: '一处关键地点暂时无法进入；角色可以交涉、寻找证据，或探索其他路线。', diceAction: '核对关键线索是否完整', conflictExisting: '', conflictNew: '', hookObservation: '对照已经发生的场景与世界设定，检查哪些人物、线索和承诺还没有得到回应。' },
  };
  const sampleIds = ['wuxia', 'campus', 'cyber'];

  function additionalSample(sampleId) {
    const campus = sampleId === 'campus';
    const rawCharacters = campus ? [
      ['ono-mio', '小野澪', '天文部记录员', '在天文部解散前完成三人一起观测流星的约定。', '她曾在停住的一分钟里听到尚未说出口的告别。'],
      ['asakura-haru', '朝仓遥', '广播部少年', '让明天的校庆广播准时响起，也让最重要的朋友听见自己的声音。', '广播室保存着一段由明天的自己录下的求救信号。'],
      ['nanase-rin', '七濑凛', '转学生', '在转学手续生效前，为这段相遇留下真实存在过的证据。', '她的入学照片里没有日期，因为这已经是她第二次经历校庆前日。'],
    ] : [
      ['nova', '诺娃·里德', '记忆信使', '把一份完整而未被出租的童年记忆送回下城区。', '她送出的上一份记忆，实际来自自己已经偿清的租约。'],
      ['ash', '艾许·沃克', '离网工程师', '让下城区在企业断电后仍保有一个不受公证网络控制的避难所。', '他的离网电池一直使用妹妹被租出的睡眠记忆作为担保。'],
      ['vera', '维拉·克罗斯', '企业稽核官', '查明一批永不结清的记忆债务，同时保住自己提交证据的权限。', '她曾签过一份空白复核单，那份签名正被用于自动续租。'],
    ];
    const characters = rawCharacters.map(([id, name, role, motivation, secret]) => ({ id, name, role, motivation, secret, avatar: `assets/${id}.svg`, controller: 'agent' }));
    const [a, b, c] = characters;
    const name = campus ? '青空坂' : '新阿瓦隆';
    const storyTitle = campus ? '放学后的第零秒' : '霓虹断电之后';
    const premise = campus ? '校庆前日，青空坂的傍晚 17:17 多出了一分钟。三个少年必须决定，是留住这段放学后的时间，还是一起走向无法预知的明天。' : '新阿瓦隆把个人记忆当作可出租的资产。一场下城区断电，使记忆信使、离网工程师与企业稽核官发现：有些债务从未被允许结清。';
    const first = { id: `${sampleId}-act-1`, number: 1, title: campus ? '第六十一秒的录音' : '没有童年的记忆匣', direction: campus ? '让校庆彩排出现一处可以反复核对的时间异常。' : '让信使的交付遇上企业即将执行的断电令。', tokens: 0,
      events: campus ? [event('旁白', '17:17，青空坂的电子钟停住了。广播里的蝉鸣却多响了整整六十秒。', 'public', 'narration'), event(a.name, '机械秒针没有停。多出来的不是一段录音，是我们站在这里的时间。', 'public', 'speech', a.id), event(b.name, '先别交给老师。录音里还有一句话，我想让你们亲耳听。', 'public', 'speech', b.id), event(`${b.name}的记忆`, b.secret, b.id, 'private', b.id)] : [event('旁白', '02:40，霓虹在暴雨中逐区熄灭。诺娃打开记忆匣，只看见一张从童年中被挖空的餐桌。', 'public', 'narration'), event(a.name, '收件人已经付清了钱。为什么交付目录里没有他的童年？', 'public', 'speech', a.id), event(b.name, '因为企业只认在线的账本。今晚断电以后，下城区的还款凭证就读不出来了。', 'public', 'speech', b.id), event(`${b.name}的记忆`, b.secret, b.id, 'private', b.id)],
      summary: { achieved: campus ? '三人确认电子钟与机械钟读数不同，留下可复听的录音。' : '记忆缺失与断电同时进入现场；信使决定查验原始租约。', departures: [campus ? '广播员没有立刻交出完整录音，实验问题变成了朋友间的信任问题。' : '工程师没有接受企业的设备故障解释，坚持寻找离线凭证。'], candidates: [campus ? '广播室的旧磁带能够保留第六十一秒的声音。' : '离网终端仍可读取带实体签名的旧租约。'] } };
    const second = { id: `${sampleId}-act-2`, number: 2, title: campus ? '没有落日的底片' : '永不结清的租约', direction: campus ? '让转学生带来一份与录音不一致的观测证据。' : '让稽核官把企业账本带进离网的下城区。', tokens: 0,
      events: campus ? [event('旁白', '七濑凛把一张天台底片压在课桌上。画面里的夕阳没有移动，窗帘却被风吹到了另一边。', 'public', 'narration'), event(c.name, '这是上一次 17:17 拍到的。别问我是怎么知道还有上一次的。', 'public', 'speech', c.id), event(a.name, '把录音和底片送上校庆广播吧。我们需要更多见证人。', 'public', 'speech', a.id), event(b.name, '可是广播一旦接上天文台，明天也许就真的来了。', 'public', 'speech', b.id)] : [event('旁白', '维拉的稽核屏幕在离网终端上亮起：同一段童年，被续租了四十七次。', 'public', 'narration'), event(c.name, '这些人每次都已还清债务。续租签名却仍然通过了公证。', 'public', 'speech', c.id), event(a.name, '我要把这张账单送到下城区的每一面屏幕。', 'public', 'speech', a.id), event(b.name, '先让我确认备用电源。公开证据以后，企业不会等我们把灯点亮。', 'public', 'speech', b.id)],
      summary: { achieved: campus ? '录音与底片互相印证；三人面对是否公开异常的分歧。' : '重复续租被核实；公开证据与保住供电形成直接冲突。', departures: [campus ? '朝仓遥担心实验结束会带走某个人，公开时间表没有达成一致。' : '信使准备立即广播，而工程师要求先接通备用能源。'], candidates: [campus ? '天文台与广播室共用一条可以手动切断的同步线路。' : '下城区的备用电源能够脱离企业公证网维持一小时。'] } };
    const main = makeBranch(campus ? '把第零秒播给大家' : '让债务账本见光', [first, second]);
    const alternate = makeBranch(campus ? '把明天再留一分钟' : '在断电前达成交易', [clone(first), { ...clone(second), id: `${sampleId}-act-private`, title: campus ? '天台上未说完的话' : '屏幕熄灭前的担保',
      events: campus ? [event('旁白', `${b.name}与${c.name}在天台水箱旁低声交谈了片刻。`, 'public', 'narration'), event(b.name, '如果明天真的来了，你会不会再一次从照片里消失？', [b.id, c.id], 'private', b.id), event(c.name, '不要为了留住我，让每个人都失去明天。先听完那段录音。', [b.id, c.id], 'private', c.id), event(a.name, '你们把天台门关上了。我在楼梯口等一句解释。', 'public', 'speech', a.id)] : [event('旁白', `${b.name}与${c.name}在断线机柜后交换了一份凭证。`, 'public', 'narration'), event(c.name, '我可以延后断电令，但需要一份能在总部复核的担保。', [b.id, c.id], 'private', c.id), event(b.name, '别再拿任何人的童年担保。先把我的离网装置写进协议。', [b.id, c.id], 'private', b.id), event(a.name, '你们谈完了。现在告诉我，这份交易把谁留在了黑暗里？', 'public', 'speech', a.id)],
      summary: { achieved: campus ? '校庆广播暂缓；两人决定先补完私人约定。' : '断电时间暂缓；交易的担保范围仍待核对。', departures: [campus ? '小野澪被排除在天台谈话之外，需要重新建立信任。' : '诺娃没有参与担保谈判，对证据的保管方式产生分歧。'], candidates: [campus ? '天台水箱旁可以在不接通广播的情况下读取装置日志。' : '人工复核期间，断电令可以暂缓十五分钟。'] } }]);
    alternate.parentId = main.id; alternate.forkActId = first.id;
    const texts = campus ? [
      ['青空坂高中建在海边坡道上；校庆天文展原定明晚向全校开放。', 'public'],
      [catalog.campus.conflictExisting, 'public'],
      ['天文部的相位观测装置与广播室共用一条同步线路。', 'public'],
      ['旧磁带与银盐底片可以留下异常时段的记录，联网设备会把它们校正为普通一分钟。', 'public'],
      ['三人约定在校庆后的第一场流星雨一起登上天台；天文部将在校庆后解散。', 'public'],
      ['相位装置以未完成的约定维持时间停留。释放第零秒会让时间继续，也会让七濑凛必须面对已经签下的转学决定。', 'gm'],
    ] : [
      ['新阿瓦隆的上城区靠记忆租赁融资，下城区的居民以个人记忆抵押住房与供电。', 'public'],
      [catalog.cyber.conflictExisting, 'public'],
      ['断网后，离线还款凭证必须由稽核官人工复核，才能写回企业总账。', 'public'],
      ['下城区的霓虹电网与记忆公证节点共用能源，企业可以用停电暂停记忆赎回。', 'public'],
      ['记忆信使使用实体匣运送原始片段；封条破损后，交付记录会失去自动公证资格。', 'public'],
      ['企业将维拉的空白复核签名复制为自动续租授权；永久注销授权会暴露伪造，也会触发对离网担保能源的冻结。', 'gm'],
    ];
    const facts = texts.map(([text, visibility]) => ({ id: uid('fact'), text, scope: 'world', visibility, branchId: null, source: 'author' }));
    facts.push({ id: uid('fact'), text: campus ? '这次校庆彩排还剩二十分钟，广播同步测试尚未完成。' : '本次断电令将在凌晨三点生效，离网中继尚未连通。', scope: 'story', visibility: 'public', branchId: main.id, source: 'author', actId: null });
    return { id: uid('world'), sampleId, name, premise, storyTitle, mode: 'writer', characters, facts, branches: [main, alternate], branchId: main.id, canonId: main.id, candidates: [main, alternate].map(branch => ({ id: uid('candidate'), text: branch.acts[1].summary.candidates[0], visibility: 'public', branchId: branch.id, actId: branch.acts[1].id, status: 'pending' })) };
  }

  function seed() {
    const characters = [
      { id: 'shenyan', name: '沈砚', role: '归乡的抄书人', motivation: '查清七年前父亲失踪的真相。', secret: '父亲留下的书页里，记着钟楼从未公开的第七声。', avatar: 'assets/shenyan.svg', controller: 'agent' },
      { id: 'linwu', name: '林雾', role: '钟楼守夜人', motivation: '守住镇民与钟楼之间脆弱的约定。', secret: '她的母亲是上一个代替全镇保管记忆的人。', avatar: 'assets/linwu.svg', controller: 'agent' },
      { id: 'luli', name: '陆离', role: '摆渡人', motivation: '在天明前把最后一位乘客送过雾河。', secret: '他每晚摆渡的乘客中，有人从七年前便没有变老。', avatar: 'assets/luli.svg', controller: 'agent' },
    ];
    const first = {
      id: 'act-return', number: 1, title: '雾里归人', direction: '让归乡者与守夜人相遇，留下钟声的疑问。', tokens: 0,
      events: [event('旁白', '雾川镇的雨停在傍晚。沈砚抱着父亲的手稿，踏上渡口。', 'public', 'narration'), event('沈砚', '七年前的钟声，你也听见了吗？', 'public', 'speech', 'shenyan'), event('林雾', '镇上的钟，一夜只响六次。', 'public', 'speech', 'linwu'), event('林雾的记忆', '母亲交给我的钥匙，仍在钟楼最顶层。', 'linwu', 'private', 'linwu')],
      summary: { achieved: '归乡者与守夜人相遇；手稿线索进入现场。', departures: ['林雾回避了问题，没有按原意带沈砚直接上楼。'], candidates: ['守夜人持有一把通往钟室的铜钥匙。'] },
    };
    const second = {
      id: 'act-ferry', number: 2, title: '无人认领的船票', direction: '让陆离带来与旧事有关的证据。', tokens: 0,
      events: [event('旁白', '第二声钟响时，陆离将一张潮湿的船票放在桌上。', 'public', 'narration'), event('陆离', '这张票上写的是你父亲的名字，可日期是今晚。', 'public', 'speech', 'luli'), event('沈砚', '我想让所有人都看看这张船票。', 'public', 'speech', 'shenyan'), event('林雾', '别在广场上念出名字。先跟我去钟楼。', 'public', 'speech', 'linwu')],
      summary: { achieved: '船票成为可追踪线索；三人形成暂时同行关系。', departures: ['沈砚提出公开证据，与守夜人的保密意图相冲突。'], candidates: ['今晚的渡船仍接受七年前发行的船票。'] },
    };
    const main = makeBranch('让真相被听见', [first, second]);
    const alternative = makeBranch('守住第七声', [clone(first), {
      ...clone(second), id: 'act-secret', title: '钟楼下的约定',
      events: [event('旁白', '林雾与陆离在门廊低声交谈了片刻。', 'public', 'narration'), event('陆离', '船票上的日期被人改过。先不要告诉沈砚。', ['linwu', 'luli'], 'private', 'luli'), event('林雾', '我会带他去找原来的账本。', ['linwu', 'luli'], 'private', 'linwu'), event('沈砚', '你们回来得太快了。发生了什么？', 'public', 'speech', 'shenyan')],
      summary: { achieved: '秘密保留；调查转向旧账本。', departures: ['沈砚观察到密谈，对同行者产生疑问。'], candidates: ['渡口保留着七年前的账本。'] },
    }]);
    alternative.parentId = main.id;
    alternative.forkActId = first.id;
    const facts = [
      ['雾川镇坐落在两条河流交汇处；每逢秋分，河雾三日不散。', 'public'],
      ['钟楼每夜敲响六次。镇民约定，不在钟响时呼唤亡者的名字。', 'public'],
      ['渡口在第六声钟响后停航，陆离是唯一仍保留夜航资格的摆渡人。', 'public'],
      ['七年前的镇志缺失了同一夜的记录，旧账本仍由渡口保存；三家门派都曾在那一夜立下停战的誓约。', 'public'],
      ['钟楼的铜钥匙由守夜人世代保管，钥匙可以打开顶层钟室；持有归雁门信物的人，可请求守夜人兑现一次旧诺。', 'public'],
      ['第七声钟会唤回被镇民交出去的记忆；代价是当前守夜人失去自己的名字。', 'gm'],
    ].map(([text, visibility]) => ({ id: uid('fact'), text, visibility, scope: 'world', branchId: null, source: 'author' }));
    facts.push({ id: uid('fact'), text: '这次归乡恰逢秋分前夜，旧船票将在天亮后失效。', visibility: 'public', scope: 'story', branchId: main.id, source: 'author' });
    const world = { id: uid('world'), sampleId: 'wuxia', name: '雾川镇', premise: '三家门派以遗忘换来停战的小镇，在第七声钟响前迎来归雁门的归乡者。一桩七年旧案，与守夜人不能违背的承诺，将重新相遇。', storyTitle: '第七声钟响', mode: 'writer', characters, facts, branches: [main, alternative], branchId: main.id, canonId: main.id,
      candidates: [{ id: uid('candidate'), text: '今晚的渡船仍接受七年前发行的船票。', visibility: 'public', branchId: main.id, status: 'pending' }, { id: uid('candidate'), text: '渡口保留着七年前的账本。', visibility: 'public', branchId: alternative.id, status: 'pending' }] };
    return { version: 1, sampleCatalogVersion: 2, worlds: [world, additionalSample('campus'), additionalSample('cyber')], worldId: world.id, profile: { name: '归来的旅人', avatar: 'assets/shenyan.svg' }, preferences: { theme: 'default', fontSize: 16, motion: true, sound: false, volume: 35 }, play: null, saves: [] };
  }

  class Store {
    constructor(storageKey = 'fireside-prototype-v1') {
      this.storageKey = storageKey;
      this.data = seed();
      const availableSamples = this.data.worlds;
      this.storageError = null;
      try {
        const raw = root.localStorage && root.localStorage.getItem(storageKey);
        if (raw) {
          const saved = JSON.parse(raw);
          if (saved.version === 1 && Array.isArray(saved.worlds) && saved.worlds.length && saved.worlds.some(w => w.id === saved.worldId)) {
            if (saved.worlds.every(w => Array.isArray(w.characters) && Array.isArray(w.facts) && Array.isArray(w.branches) && w.branches.some(b => b.id === w.branchId))) {
              this.data = saved;
              this.data.saves = Array.isArray(saved.saves) ? saved.saves : [];
              this.data.profile = { name: '归来的旅人', avatar: 'assets/shenyan.svg', ...saved.profile };
              this.data.preferences = { theme: 'default', fontSize: 16, motion: true, sound: false, volume: 35, ...saved.preferences };
              saved.worlds.forEach(w => {
                w.candidates = w.candidates || []; w.mode = w.mode || 'writer';
                if (w.sampleId === undefined) w.sampleId = w.characters.some(c => c.id === 'shenyan') && w.branches.some(b => b.acts.some(a => a.id === 'act-return')) ? 'wuxia' : null;
              });
              if (!saved.sampleCatalogVersion || saved.sampleCatalogVersion < 2) {
                availableSamples.forEach(sample => { if (!saved.worlds.some(w => !w.imported && w.sampleId === sample.sampleId)) saved.worlds.push(sample); });
                saved.sampleCatalogVersion = 2;
              }
              [saved.play, ...this.data.saves.map(s => s.play)].filter(Boolean).forEach(play => {
                if (play.context && play.context.sampleId === undefined) play.context.sampleId = saved.worlds.find(w => w.id === play.worldId)?.sampleId || null;
              });
              this.save();
            }
          }
        }
      } catch (error) { this.storageError = '本地记录无法读取，已使用示例世界。'; }
    }
    get world() { return this.data.worlds.find(w => w.id === this.data.worldId); }
    get branch() { return this.world.branches.find(b => b.id === this.world.branchId); }
    save() {
      try {
        if (!root.localStorage) throw new Error('storage unavailable');
        root.localStorage.setItem(this.storageKey, JSON.stringify(this.data));
        this.storageError = null;
      } catch (error) { this.storageError = '浏览器未能保存本地记录；请导出文件留存当前作品。'; }
      return this.data;
    }
    reset() { this.data = seed(); this.save(); return this.data; }
    createWorld(name, premise = '') {
      const title = required(name, '世界名称', 100);
      const branch = makeBranch('故事的起点');
      const world = { id: uid('world'), sampleId: null, name: title, premise: clean(premise), storyTitle: `${title}的故事`, mode: 'writer', characters: [], facts: [], branches: [branch], branchId: branch.id, canonId: branch.id, candidates: [] };
      this.data.worlds.push(world); this.data.worldId = world.id; this.save(); return world;
    }
    updateWorld(patch) {
      if (patch.name !== undefined) this.world.name = required(patch.name, '世界名称', 100);
      if (patch.premise !== undefined) this.world.premise = clean(patch.premise);
      if (patch.storyTitle !== undefined) this.world.storyTitle = required(patch.storyTitle, '作品名称', 160);
      if (patch.mode !== undefined) this.world.mode = patch.mode === 'trpg' ? 'trpg' : 'writer';
      this.save(); return this.world;
    }
    checkVisibility(value, world = this.world) {
      if (value === 'public' || value === 'gm' || world.characters.some(c => c.id === value)) return value;
      if (Array.isArray(value) && value.length && value.every(id => world.characters.some(c => c.id === id))) return [...new Set(value)];
      throw new Error('请选择公开、主持人秘密或有效角色。');
    }
    addFact(text, scope = 'world', visibility = 'public') {
      const fact = { id: uid('fact'), text: required(text, '设定内容', 6000), scope: scope === 'world' ? 'world' : 'story', visibility: this.checkVisibility(visibility), branchId: scope === 'world' ? null : this.branch.id, source: 'author', actId: scope === 'world' ? null : (this.branch.draft ? this.branch.draft.id : this.branch.acts.length ? this.branch.acts[this.branch.acts.length - 1].id : null) };
      this.world.facts.push(fact); this.save(); return fact;
    }
    deleteFact(id) { this.world.facts = this.world.facts.filter(f => f.id !== id); this.save(); }
    promoteFact(id) {
      const fact = this.world.facts.find(f => f.id === id);
      if (!fact) throw new Error('未找到这条设定。');
      fact.scope = 'world'; fact.branchId = null; fact.source = 'author'; this.save(); return fact;
    }
    cherryPickFact(id) {
      const fact = this.world.facts.find(f => f.id === id);
      if (!fact) throw new Error('未找到这条设定。');
      if (fact.scope === 'world' || fact.branchId === this.branch.id) return fact;
      const picked = { ...clone(fact), id: uid('fact'), branchId: this.branch.id, source: 'author', sourceFactId: fact.id, actId: this.branch.draft ? this.branch.draft.id : this.branch.acts.length ? this.branch.acts[this.branch.acts.length - 1].id : null };
      this.world.facts.push(picked); this.save(); return picked;
    }
    addCharacter(values) {
      const character = { id: uid('character'), name: required(values.name, '角色姓名', 80), role: clean(values.role, 160), motivation: clean(values.motivation), secret: clean(values.secret), avatar: avatar(values.avatar), controller: values.controller === 'human' ? 'human' : 'agent' };
      this.world.characters.push(character); this.save(); return character;
    }
    updateCharacter(id, patch) {
      const character = this.world.characters.find(c => c.id === id);
      if (!character) throw new Error('未找到角色。');
      if (patch.name !== undefined) character.name = required(patch.name, '角色姓名', 80);
      ['role', 'motivation', 'secret'].forEach(key => { if (patch[key] !== undefined) character[key] = clean(patch[key]); });
      if (patch.avatar !== undefined) character.avatar = avatar(patch.avatar, character.avatar);
      if (patch.controller !== undefined) character.controller = patch.controller === 'human' ? 'human' : 'agent';
      this.save(); return character;
    }
    visibleFacts(viewCharacterId = null) {
      const knownActs = new Set(this.branch.acts.map(a => a.id));
      if (this.branch.draft) knownActs.add(this.branch.draft.id);
      return this.world.facts.filter(f => (f.scope === 'world' || (f.branchId === this.branch.id && (!f.actId || knownActs.has(f.actId)))) && canSee(f.visibility, viewCharacterId));
    }
    visibleEvents(viewCharacterId = null, act = null) {
      const acts = act ? [typeof act === 'string' ? this.branch.acts.find(a => a.id === act) || (this.branch.draft && this.branch.draft.id === act ? this.branch.draft : null) : act] : [...this.branch.acts, ...(this.branch.draft ? [this.branch.draft] : [])];
      return acts.filter(Boolean).flatMap(a => (a.events || []).filter(e => canSee(e.visibility, viewCharacterId)).map(e => ({ ...e, actId: a.id, actNumber: a.number, actTitle: a.title })));
    }
    runAct(direction = '') {
      if (this.branch.draft) throw new Error('请先定稿或放弃当前试演。');
      const setting = catalog[this.world.sampleId] || catalog.generic;
      const intent = clean(direction) || setting.defaultDirection;
      const [first, second, third] = this.world.characters;
      const lead = first ? first.name : '旅人';
      const companion = second ? second.name : '同行者';
      const isTRPG = this.world.mode === 'trpg';
      const open = /公开|真相|揭开|告诉|广播|释放|解放/.test(intent);
      const number = this.branch.acts.length + 1;
      const publicFact = this.visibleFacts('public').find(f => f.visibility === 'public');
      const packet = {
        wuxia: { titles: ['三家旧誓', '钟室里的旧诺'], narration: '雾从渡口漫上石阶，一枚归雁门信物被放在三家门派的誓书之间。', lead: open ? '我会把父亲的手稿交给三家门派，当着江湖人的面重新对证。' : '我答应过先查清失约的人，再决定要不要让这段旧案重见天日。', companion: '守夜人欠归雁门一个承诺。可我不能拿全镇人的名字，换你想要的公道。', third: '当年替三家门派摆渡的船还在。先认清船底留下的是谁的剑痕。', candidate: '旧渡船的船底留有归雁门与另一家门派交手时的剑痕。', place: '钟楼外的门廊', progress: '门派信物与旧誓同时进入现场，追索公道与保全承诺发生碰撞。' },
        campus: { titles: ['向明天发送的频率', '只属于天台的一分钟'], narration: '青空坂的广播指示灯闪了两次，天文台装置却在同一秒打印出两种明天的校庆时间表。', lead: open ? '让全校都听见第六十一秒吧。如果时间会继续，至少我们一起知道原因。' : '广播先不要接通。我们还欠彼此一句能带到明天的回答。', companion: '我能借来全校的扬声器，却不知道明天的我们还会不会坐在同一间教室。', third: '别把我当成需要修好的异常。问问我想不想留下，再决定怎么接那根线。', candidate: '相位装置断开校园广播后，仍可用三台机械钟留下同步记录。', place: '天台水箱旁', progress: '三人发现新的时刻表，并把实验决定与校庆后的约定放到一起讨论。' },
        cyber: { titles: ['让所有租约见光', '黑屏里的私人协议'], narration: '新阿瓦隆的霓虹又暗了一层，离网终端把同一笔已经偿清的债务列出了四十七次。', lead: open ? '我会把原始签名广播到每条街区。记忆的主人有权知道是谁在替他们续租。' : '先把最后一份未被改写的租约藏进离网终端，再去谈企业愿意给什么条件。', companion: '我能让中继继续亮十五分钟。之后得有人决定，拿回记忆还是保住企业控制的电。', third: '只要我仍有人工复核权，这份签名就不能被当成不存在。但总部会追问是谁递给我的。', candidate: '企业公证节点保留一条可由稽核官手动冻结自动续租的复核通道。', place: '断线机柜后', progress: '重复债务与原始签名被对照；公开权利与维持能源之间出现明确分歧。' },
        generic: { titles: ['让线索被看见', '暂时保留的决定'], narration: `${this.world.name}的一次会面，让已经写下的约束变得无法回避。`, lead: open ? '我想请所有相关的人一起核对这条线索。' : '我想先保留线索，等我们核对完再决定。', companion: '先听听其他人的理由。这个决定会影响在场的每一个人。', third: '我愿意寻找下一位见证人，但需要知道我们已经确认了什么。', candidate: `${this.world.name}仍保存着一份可以独立核对的原始记录。`, place: '会面地点的门外', progress: '角色针对当前线索提出不同处理方式，下一步的约束被记录下来。' },
      }[this.world.sampleId || 'generic'] || null;
      const script = packet || { titles: ['公开的线索', '尚未完成的讨论'], narration: `${this.world.name}的角色再次聚到一起。`, lead: '我想先核对已经发生的事。', companion: '我会说明自己的理由，再由大家决定下一步。', third: '让我们寻找一个能独立验证的线索。', candidate: `${this.world.name}留有一份可核对的原始记录。`, place: '会面地点', progress: '角色围绕已有设定交换了意见。' };
      const candidateText = script.candidate;
      const act = { id: uid('act'), number, title: isTRPG ? `障碍 · ${script.titles[open ? 0 : 1]}` : script.titles[open ? 0 : 1], direction: intent, tokens: 0, demo: true,
        events: [event(isTRPG ? '主持人障碍备忘' : '导演手记', isTRPG ? `本幕障碍准备：${intent}。${setting.obstacle}` : `本幕意图：${intent}`, 'gm', 'private'), event('旁白', `${script.narration}${publicFact ? `\n已知：${publicFact.text}` : this.world.premise}`, 'public', 'narration'), event(lead, script.lead, 'public', 'speech', first ? first.id : null), event(companion, script.companion, 'public', 'speech', second ? second.id : null)],
        summary: { achieved: isTRPG ? `预写演示中，角色尝试${setting.diceAction}；固定判定样例 14 对难度 12，获得可继续调查的线索。` : script.progress, departures: [isTRPG ? '本幕只播放了一次预写的尝试；其他应对路线尚未演示。' : open ? '立即公开的意图遭遇了同伴保留，如何承担后果仍需继续讨论。' : '角色暂缓公开，但并未就下一步需要保护谁达成一致。'], candidates: [candidateText] } };
      if (second && second.secret) act.events.push(event(`${second.name}的独白`, second.secret, second.id, 'private', second.id));
      act.events.push(event('旁白', `${companion}在${script.place}停留片刻，随后回到众人身边。`, 'public', 'narration'));
      if (third) act.events.push(event(third.name, script.third, 'public', 'speech', third.id));
      if (isTRPG) {
        act.events.push(event(lead, `我想先${setting.diceAction}。`, 'public', 'speech', first ? first.id : null));
        act.events.push(event('裁定记录', `演示判定：${setting.diceAction}，掷骰 14，难度 12，获得线索。本结果固定，不代表随机掷骰。`, 'public', 'narration'));
        act.events.push(event('桌外', `预写演示：有人选择直接${setting.diceAction}，有人希望探索其他应对方式。这里记录游玩行为，不给作品评分。`, 'gm', 'private'));
      }
      this.branch.draft = act; this.save(); return act;
    }
    commitAct() {
      const act = this.branch.draft;
      if (!act) throw new Error('当前没有待定稿的幕。');
      this.branch.acts.push(act); this.branch.draft = null;
      act.summary.candidates.forEach(text => { if (!this.world.candidates.some(c => c.text === text && c.branchId === this.branch.id)) this.world.candidates.push({ id: uid('candidate'), text, visibility: 'public', branchId: this.branch.id, actId: act.id, status: 'pending' }); });
      this.save(); return act;
    }
    discardAct() {
      const act = this.branch.draft;
      if (act) {
        this.world.facts = this.world.facts.filter(f => !(f.scope === 'story' && f.branchId === this.branch.id && f.actId === act.id));
        this.world.candidates = this.world.candidates.filter(c => !(c.branchId === this.branch.id && c.actId === act.id));
      }
      this.branch.draft = null; this.save(); return act;
    }
    forkBranch(actId, name = '另一种可能') {
      const source = this.branch.acts.some(a => a.id === actId) ? this.branch : this.world.branches.find(b => b.acts.some(a => a.id === actId));
      if (!source) throw new Error('请选择一个已经定稿的幕作为起点。');
      const index = source.acts.findIndex(a => a.id === actId);
      const branch = makeBranch(required(name, '平行线名称', 100), clone(source.acts.slice(0, index + 1)));
      branch.parentId = source.id; branch.forkActId = actId;
      this.world.facts.filter(f => f.scope === 'story' && f.branchId === source.id && (!f.actId || branch.acts.some(a => a.id === f.actId))).forEach(f => this.world.facts.push({ ...clone(f), id: uid('fact'), branchId: branch.id }));
      this.world.branches.push(branch); this.world.branchId = branch.id; this.save(); return branch;
    }
    setBranch(id) { if (!this.world.branches.some(b => b.id === id)) throw new Error('未找到这条平行线。'); this.world.branchId = id; this.save(); return this.branch; }
    setCanon(id) { if (!this.world.branches.some(b => b.id === id)) throw new Error('未找到这条平行线。'); this.world.canonId = id; this.save(); return this.world.branches.find(b => b.id === id); }
    acceptCandidate(id) {
      const candidate = this.world.candidates.find(c => c.id === id);
      if (!candidate) throw new Error('未找到设定候选。');
      if (candidate.status === 'accepted') return this.world.facts.find(f => f.candidateId === id);
      if (candidate.status !== 'pending') throw new Error('这条候选已处理。');
      const fact = { id: uid('fact'), text: candidate.text, scope: 'story', visibility: candidate.visibility, branchId: candidate.branchId, source: 'candidate', candidateId: id, actId: candidate.actId || null };
      candidate.status = 'accepted'; this.world.facts.push(fact); this.save(); return fact;
    }
    rejectCandidate(id) { const candidate = this.world.candidates.find(c => c.id === id); if (candidate && candidate.status === 'pending') candidate.status = 'rejected'; this.save(); }
    exportModule() {
      const w = this.world;
      return { format: 'fireside-module', version: 1, exportedAt: new Date().toISOString(), world: { name: w.name, premise: w.premise, storyTitle: w.storyTitle, mode: w.mode, sampleId: w.sampleId || null,
        characters: w.characters.map(c => ({ id: c.id, name: c.name, role: c.role, motivation: c.motivation, secret: c.secret, avatar: c.avatar, controller: c.controller })),
        facts: w.facts.filter(f => f.scope === 'world').map(f => ({ id: f.id, text: f.text, scope: 'world', visibility: clone(f.visibility), source: 'author' })) } };
    }
    exportScript(branchId = this.world.branchId) {
      const selected = this.world.branches.find(b => b.id === branchId);
      if (!selected) throw new Error('请选择有效的平行线导出。');
      return { format: 'fireside-script', version: 1, exportedAt: new Date().toISOString(), world: { name: this.world.name, premise: this.world.premise, storyTitle: this.world.storyTitle, sampleId: this.world.sampleId || null, characters: clone(this.world.characters), facts: clone(this.world.facts.filter(f => f.scope === 'world' || (f.branchId === selected.id && (!f.actId || selected.acts.some(a => a.id === f.actId))))) }, story: { name: selected.name, acts: clone(selected.acts) }, note: '作者版剧本包含角色私密场景与主持人资料；仅包含所选平行线中已经定稿的幕。' };
    }
    importModule(input) {
      if (!input || typeof input !== 'object' || Array.isArray(input) || input.format !== 'fireside-module' || input.version !== 1 || !input.world) throw new Error('请选择 Fireside v1 模组文件；剧本文件不能作为模组加载。');
      if (JSON.stringify(input).length > 6000000) throw new Error('模组过大，请使用小于 6 MB 的原型文件。');
      const source = input.world;
      if (source.sampleId != null && !sampleIds.includes(source.sampleId)) throw new Error('模组的示例故事类型无效；自定义世界请使用空的 sampleId。');
      const name = required(source.name, '模组世界名称', 100);
      if (!Array.isArray(source.characters) || source.characters.length > 30 || !Array.isArray(source.facts) || source.facts.length > 500) throw new Error('模组角色或设定格式无效。');
      const ids = new Map();
      const characters = source.characters.map(c => {
        if (!c || typeof c !== 'object' || typeof c.id !== 'string' || !c.id || ids.has(c.id)) throw new Error('模组角色标识缺失或重复。');
        const id = uid('character'); ids.set(c.id, id);
        return { id, name: required(c.name, '角色姓名', 80), role: clean(c.role, 160), motivation: clean(c.motivation), secret: clean(c.secret), avatar: avatar(c.avatar), controller: 'agent' };
      });
      const facts = source.facts.map(f => {
        if (!f || typeof f !== 'object' || (f.scope && f.scope !== 'world')) throw new Error('模组只能包含世界设定。');
        const visibility = f.visibility || 'public';
        let mapped;
        if (visibility === 'public' || visibility === 'gm') mapped = visibility;
        else if (typeof visibility === 'string' && ids.has(visibility)) mapped = ids.get(visibility);
        else if (Array.isArray(visibility) && visibility.length && visibility.every(id => ids.has(id))) mapped = [...new Set(visibility.map(id => ids.get(id)))];
        else throw new Error('模组包含无法对应角色的私密设定。');
        return { id: uid('fact'), text: required(f.text, '设定内容', 6000), scope: 'world', visibility: mapped, branchId: null, source: 'author' };
      });
      const branch = makeBranch('新的故事');
      const world = { id: uid('world'), sampleId: source.sampleId || null, name, premise: clean(source.premise), storyTitle: clean(source.storyTitle, 160) || `${name}的故事`, mode: source.mode === 'trpg' ? 'trpg' : 'writer', characters, facts, branches: [branch], branchId: branch.id, canonId: branch.id, candidates: [], imported: true };
      this.data.worlds.push(world); this.data.worldId = world.id; this.save(); return world;
    }
    startPlay(characterId) {
      const character = this.world.characters.find(c => c.id === characterId);
      if (!character) throw new Error('请先创建或选择一个可扮演的角色。');
      const play = { id: uid('play'), worldId: this.world.id, characterId, nodeId: 'arrival', step: 0, status: 'playing', history: [], flags: {}, ending: null, recordedBranchId: null,
        context: { worldName: this.world.name, premise: this.world.premise, storyTitle: this.world.storyTitle, sampleId: this.world.sampleId || null, character: clone(character), facts: clone(this.world.facts.filter(f => f.scope === 'world' && canSee(f.visibility, characterId))), characters: this.world.characters.map(c => ({ id: c.id, name: c.name, role: c.role, avatar: c.avatar })) } };
      this.data.play = play;
      this.setPlayScene('arrival'); this.save(); return play;
    }
    setPlayScene(nodeId) {
      const play = this.data.play, ctx = play.context;
      const companion = ctx.characters.find(c => c.id !== play.characterId);
      const guide = companion ? companion.name : '引路人';
      const fact = ctx.facts.filter(f => f.visibility === 'public')[0];
      const common = { note: '预写演示场景 · 不调用模型', background: (catalog[ctx.sampleId] || catalog.generic).scene };
      let scenes = {
        arrival: { title: '序幕 · 抵达', location: `${ctx.worldName} · 入口`, speaker: '旁白', text: `${ctx.character.name}，你以${ctx.character.role || '旅人'}的身份来到${ctx.worldName}。${ctx.premise || '一段尚未被写下的故事在此展开。'}\n${fact ? `你已知的设定：${fact.text}` : '此地尚未录入公开设定；你决定先向附近的人问路。'}\n你看见一份被遗落的记录。`, choices: [{ id: 'ask', text: `向${guide}询问记录的来历` }, { id: 'observe', text: '先独自查看现场的痕迹' }] },
        meeting: { title: '第一幕 · 有人记得', location: `${ctx.worldName} · 旧街`, speaker: guide, text: `${play.flags.arrival === 'ask' ? `${guide}把你带到街角，指出纸页上反复出现的名字。` : '你在纸页的折痕里发现一处被擦去的名字。'}\n「这份记录还有另一半。公开寻找可能会引来更多人，也可能让保管者把它藏起来。」`, privateNote: `你的目标：${ctx.character.motivation || '找到缺失的记录。'}`, choices: [{ id: 'share', text: '公开手中的线索，邀请更多人加入' }, { id: 'protect', text: '先保护线索，私下寻找保管者' }] },
        threshold: { title: '第二幕 · 最后一扇门', location: `${ctx.worldName} · 档案室`, speaker: '旁白', text: `${play.flags.meeting === 'share' ? '街上的人听到了你的请求，带来另一半记录。' : '保管者回应了你的私下请求，将另一半记录交给你。'}\n${guide}站在门边，等待你决定如何处理两份记录。\n这一次，决定将成为故事的结尾。`, choices: [{ id: 'publish', text: '将两份记录放在一起，让所有人自行阅读' }, { id: 'safekeep', text: '留下可被找到的线索，暂时封存完整记录' }] },
      };
      const personalGoal = `你的目标：${ctx.character.motivation || '找到自己愿意守住的东西。'}`;
      const known = fact ? `\n你已知的设定：${fact.text}` : '';
      let authoredEnding = null;
      if (ctx.sampleId === 'wuxia') {
        scenes = {
          arrival: { title: '序幕 · 雾渡归人', location: `${ctx.worldName} · 归雁渡`, speaker: '旁白', text: `${ctx.character.name}以${ctx.character.role || '江湖来客'}的身份踏上归雁渡。三家门派的旧旗被雨打湿，一页写着七年前停战誓约的手稿，从渡船夹层中露出来。${known}\n${guide}握着一枚磨损的门派信物，等你先开口。`, choices: [{ id: 'ask', text: `以门派旧诺，向${guide}问一声当年` }, { id: 'observe', text: '先察看渡船剑痕，与手稿上的记号对证' }] },
          meeting: { title: '第一幕 · 三家旧誓', location: `${ctx.worldName} · 祠堂檐下`, speaker: guide, text: `${play.flags.arrival === 'ask' ? `${guide}认出了信物，愿意当面说出曾经立誓的三家门派。` : '渡船上三道不同的剑痕，证明当年同船的不只有一家门派。'}\n「说出名字以后，停了七年的仇怨可能重新开始。你是想请各家当面对证，还是先保全那位失约者留下的证词？」`, privateNote: personalGoal, choices: [{ id: 'share', text: '请三家门派共赴祠堂，让证物在众目之下对照' }, { id: 'protect', text: '暂时守住姓名，循旧诺私下寻找当年的证人' }] },
          threshold: { title: '第二幕 · 钟响之前', location: `${ctx.worldName} · 钟楼石阶`, speaker: '旁白', text: `${play.flags.meeting === 'share' ? '三家的执事带着各自的誓书来到石阶下。手稿里被删去的一行，终于可以拼完整。' : '当年的证人递来第二份誓书，要求你先保证他的家人不会卷入门派寻仇。'}\n${guide}把铜钥匙放在你掌心。第六声钟已经落下，你可以把旧案的证据挂上钟楼，也可以先立下保护证人的新约。`, choices: [{ id: 'publish', text: '把三份誓书一并公开，请江湖见证重审旧案' }, { id: 'safekeep', text: '封存证据、护送证人，约定来日当面清算' }] },
        };
        const reveal = play.flags.threshold === 'publish';
        authoredEnding = { title: reveal ? '旧誓重见天光' : '一诺渡江', text: `${ctx.character.name}${reveal ? '把证物挂上钟楼，三家门派第一次必须面对同一份旧案记录。争执没有结束，查清真相的道路却不再只由一个人承担。' : '携证人登上渡船，把公道暂时写成一份活人能够履行的承诺。旧案仍待清算，但有人终于安全地渡过了这条河。'}${play.flags.meeting === 'share' ? '祠堂前的见证者记下了这一夜。' : `${guide}与守诺的人一道留在了渡口。`}\n雾尚未散，你已经决定下一次钟响时，要以什么身份回来。` };
      } else if (ctx.sampleId === 'campus') {
        scenes = {
          arrival: { title: '序幕 · 第六十一秒', location: `${ctx.worldName} · 放学后的广播室`, speaker: '旁白', text: `${ctx.character.name}推开广播室的门。17:17 的校庆彩排刚刚结束，磁带却又录下了一分钟蝉鸣。天文台的观测灯在无人操作时亮了。${known}\n${guide}把耳机递给你：「这次，先听声音，还是先看时钟？」`, choices: [{ id: 'listen-tape', text: '戴上耳机，听完多出来的一分钟' }, { id: 'compare-clocks', text: '带上机械秒表，去天台对照观测装置' }] },
          meeting: { title: '第一幕 · 明天的声音', location: `${ctx.worldName} · 天台水箱旁`, speaker: guide, text: `${play.flags.arrival === 'listen-tape' ? '磁带里，三个人约好明天再来这里。但其中一个声音说：如果明天来的不是我，请记得今天。' : '机械秒表走到了 17:18，观测装置仍打印着 17:17。两张相邻的底片里，三人的影子朝着不同方向。'}\n「我们可以把记录放进校庆广播，让大家一起确认。也可以先关上这扇门，把答应彼此的那句话说完。」`, privateNote: personalGoal, choices: [{ id: 'broadcast-proof', text: '把录音和观测记录交给全校，共同见证异常' }, { id: 'keep-promise', text: '暂缓广播，先听每个人对明天的愿望' }] },
          threshold: { title: '第二幕 · 相位归零', location: `${ctx.worldName} · 天文台控制台`, speaker: '旁白', text: `${play.flags.meeting === 'broadcast-proof' ? '广播里的同学们一起报出时间，三个不同步的时钟终于有了共同参照。' : '三人在日志里写下各自的愿望。没有人保证明天仍然相同，但每个人都愿意认真回答。'}\n装置出现两个可以手动选择的状态：释放相位，让时间继续；保留一次观测窗口，再共同度过多出的一分钟。${guide}把手放在开关旁，等你的决定。`, choices: [{ id: 'release-tomorrow', text: '释放第零秒，把约定带到会改变的明天' }, { id: 'one-more-minute', text: '保留最后一分钟，一起完成这次观测再道别' }] },
        };
        const release = play.flags.threshold === 'release-tomorrow';
        authoredEnding = { title: release ? '明天，天台见' : '最后一分钟的合影', text: `${ctx.character.name}${release ? '按下相位释放键，电子钟第一次与机械秒表同时跳到 17:18。明天未必还在同一个教室，但三人把流星雨的约定重新写进了各自的日历。' : '保留了最后一个观测窗口。三人对着银盐相机站好，在没有人能保证重来的时刻留下合影，随后一起断开装置。'}${play.flags.meeting === 'broadcast-proof' ? '校庆广播里传来一声迟到的放学铃。' : '那些没有公开播放的话，留在愿意彼此倾听的人之间。'}\n海风吹上青空坂。这个傍晚结束了，他们的明天才刚开始。` };
      } else if (ctx.sampleId === 'cyber') {
        scenes = {
          arrival: { title: '序幕 · 黑屏交付', location: `${ctx.worldName} · 下城区记忆中继站`, speaker: '旁白', text: `${ctx.character.name}走进一间只剩备用灯的中继站。记忆匣里的餐桌还在，坐在桌边的人却被租赁水印遮住了脸。墙上显示：下一轮断电，十五分钟后。${known}\n${guide}递来离线接口，询问你要先验签，还是先从企业网络断开。`, choices: [{ id: 'verify-signature', text: '读取原始签名，追踪这份租约的公证来源' }, { id: 'go-offline', text: '断开企业接入，把记忆匣转移到离网终端' }] },
          meeting: { title: '第一幕 · 已偿清的债', location: `${ctx.worldName} · 离网维修铺`, speaker: guide, text: `${play.flags.arrival === 'verify-signature' ? '验签结果显示：这份债务早已偿清，自动续租使用的却是一枚不断复制的授权。' : '离线缓存找回四十七张还款凭证，每张都被在线总账标记成等待复核。'}\n「街区中继还能亮一刻钟。我们可以广播凭证，让所有记忆的主人作证；也可以找稽核官，以原始签名换一次人工复核。」`, privateNote: personalGoal, choices: [{ id: 'neighborhood-network', text: '接通街区中继，把还款凭证交给记忆的主人' }, { id: 'audit-bargain', text: '与稽核官谈判，申请冻结自动续租' }] },
          threshold: { title: '第二幕 · 公证网的最后一秒', location: `${ctx.worldName} · 企业公证节点`, speaker: '旁白', text: `${play.flags.meeting === 'neighborhood-network' ? '一张张独立凭证从街区终端返回，企业无法再把这批租约称为孤立故障。' : '人工复核窗口打开，断电令暂缓执行。总部要求保留全部原始签名以完成调查。'}\n${guide}指出两条路径：将可核验的凭证发还个人，切断这批记忆的自动租赁；或把证据封存于独立中继，以维持供电换取一场公开复核。`, choices: [{ id: 'return-memories', text: '发还凭证并注销自动租赁，让记忆回到本人手里' }, { id: 'independent-escrow', text: '独立托管证据，要求供电持续到公开复核结束' }] },
        };
        const freedom = play.flags.threshold === 'return-memories';
        authoredEnding = { title: freedom ? '记忆不再按月付费' : '黑暗里的独立见证', text: `${ctx.character.name}${freedom ? '把签名凭证发还个人终端。街区第一次能自行证明这些债务已经结清，自动租赁水印从一张张熟悉的脸上消失。企业主网随即关闭，离网灯依次亮起。' : '把完整证据锁进独立中继，由居民与稽核官共同保管。电没有立刻熄灭，企业却再也不能悄悄删除这份已经有了见证人的账本。'}${play.flags.meeting === 'neighborhood-network' ? '街区屏幕滚动显示着凭证的校验值。' : '人工复核的收件回执已经送达每一位当事人。'}\n霓虹尚未恢复，新阿瓦隆已经留下了一段无法被再次出租的共同记录。` };
      }
      let scene;
      if (nodeId === 'ending') {
        const published = play.flags.threshold === 'publish';
        const together = play.flags.meeting === 'share';
        play.ending = authoredEnding || { title: published ? '众人都能读到的名字' : '留给下一位旅人的灯', text: `${ctx.character.name}${published ? '公开了两份记录' : '为记录找到了一处安全的归宿'}。${together ? '曾回应召集的人们共同见证了这一刻。' : `${guide}成为保管这一段经历的见证人。`}\n${ctx.worldName}的故事在此暂歇；你的选择已经记入本次游玩记录。` };
        scene = { title: `终幕 · ${play.ending.title}`, location: ctx.worldName, speaker: '旁白', text: play.ending.text, choices: [] };
        play.status = 'finished';
      } else scene = scenes[nodeId];
      play.nodeId = nodeId;
      play.scene = { ...common, ...scene };
      play.history.push({ ...event(scene.speaker, scene.text, 'public', 'narration'), nodeId, step: play.step });
      return play.scene;
    }
    playChoice(choiceIdOrText) {
      const play = this.data.play;
      if (!play || play.status !== 'playing') throw new Error('当前没有进行中的游玩。');
      const value = required(choiceIdOrText, '行动', 1000);
      const selected = play.scene.choices.find(c => c.id === value || c.text === value);
      const choice = selected || { id: 'custom', text: value };
      play.flags[play.nodeId] = choice.id;
      play.history.push({ ...event(play.context.character.name, choice.text, 'public', 'speech', play.characterId), nodeId: play.nodeId, step: play.step, choiceId: choice.id });
      if (!selected) play.history.push({ ...event('演示说明', '已记录自定义行动。原型继续播放当前节点的预写后续；正式的自由行动演绎需要接入模型。', 'public', 'narration'), nodeId: play.nodeId, step: play.step });
      play.step += 1;
      this.setPlayScene({ arrival: 'meeting', meeting: 'threshold', threshold: 'ending' }[play.nodeId]);
      this.save(); return play;
    }
    saveGame(name = '旅途存档') {
      if (!this.data.play) throw new Error('请先开始游玩。');
      const save = { id: uid('save'), name: required(name, '存档名称', 100), createdAt: new Date().toISOString(), worldId: this.data.play.worldId, play: clone(this.data.play) };
      this.data.saves.unshift(save); this.save(); return save;
    }
    loadGame(id) {
      const saved = this.data.saves.find(s => s.id === id);
      if (!saved) throw new Error('未找到这份存档。');
      if (!this.data.worlds.some(w => w.id === saved.worldId)) throw new Error('存档对应的世界已不存在。');
      this.data.worldId = saved.worldId; this.data.play = clone(saved.play);
      // Continuing an older save is another possible history, never an overwrite of a finished one.
      if (this.world.branches.some(b => b.playId === this.data.play.id) && !this.data.play.recordedBranchId) this.data.play.id = uid('play');
      this.save(); return this.data.play;
    }
    finishPlay() {
      const play = this.data.play;
      if (!play) throw new Error('请先开始游玩。');
      const world = this.data.worlds.find(w => w.id === play.worldId);
      if (!world) throw new Error('游玩对应的世界已不存在。');
      const existing = world.branches.find(b => b.playId === play.id);
      if (existing) return { branch: existing, act: existing.acts[0], play };
      play.status = 'finished';
      if (!play.ending) play.ending = { title: '旅程暂歇', text: '这次游玩停在途中；已经作出的选择被保留。' };
      const act = { id: uid('act'), number: 1, title: play.ending.title, direction: '真人扮演的演示游玩记录', events: clone(play.history), summary: { achieved: `记录了 ${play.step} 次选择。`, departures: ['此处使用预写演示场景；未调用模型。'], candidates: [] }, tokens: 0, demo: true };
      const branch = makeBranch(`游玩记录 · ${play.context.character.name}`, [act]); branch.playId = play.id;
      world.branches.push(branch); world.branchId = branch.id; play.recordedBranchId = branch.id; this.data.worldId = world.id;
      this.save(); return { branch, act, play };
    }
  }
  root.FiresideEngine = { Store, canSee, clone, catalog };
})(typeof window !== 'undefined' ? window : globalThis);
