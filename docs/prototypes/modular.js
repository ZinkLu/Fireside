/* Product structure prototype: navigation and layout previews only. No storage, network, AI, or gameplay. */
(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
  const paths = {
    flame: 'M12 3c1 5-3 5-3 9 0 2 2 3 3 1 1 2 3 2 3 0 3 3 2 8-3 8-6 0-9-7-4-12 0 3 2 2 2 0 0-2 1-4 2-6Z',
    grid: 'M3 3h7v7H3ZM14 3h7v7h-7ZM3 14h7v7H3ZM14 14h7v7h-7Z',
    world: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM3 12h18M12 3c-5 5-5 13 0 18 5-5 5-13 0-18Z',
    stage: 'M3 4h18v13H3ZM8 21h8M12 17v4M8 4v5l-5 3M16 4v5l5 3',
    publish: 'M12 16V3M7 8l5-5 5 5M4 14v7h16v-7',
    book: 'M4 4h6c2 0 2 1 2 2 0-1 0-2 2-2h6v15h-6c-2 0-2 1-2 1s0-1-2-1H4ZM12 6v14',
    play: 'm8 4 12 8-12 8Z',
    palette: 'M12 3a9 9 0 1 0 0 18h2c2 0 2-3 0-4-2-1-1-3 1-3h3c5 0 4-11-6-11ZM7 8h.01M12 6h.01M17 8h.01M6 13h.01',
    settings: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2',
    arrow: 'M4 12h16M14 6l6 6-6 6',
    plus: 'M12 5v14M5 12h14',
    check: 'm4 12 5 5L20 6',
    import: 'M4 14v7h16v-7M12 3v12M7 10l5 5 5-5',
    fork: 'M6 3v12a5 5 0 0 0 5 5h7M6 8h7a5 5 0 0 0 5-5M15 17l3 3-3 3',
    users: 'M9 4a3 3 0 1 0 0 6 3 3 0 0 0 0-6ZM3 21v-4a6 6 0 0 1 12 0v4M17 4a3 3 0 0 1 0 6M18 13a5 5 0 0 1 3 4v4',
    eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',
    chat: 'M3 4h18v13H8l-5 4ZM7 8h10M7 12h7',
    image: 'M3 3h18v18H3ZM3 17l6-6 4 4 3-3 5 5M16 7h.01',
  };
  const icon = name => `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name] || paths.book}"/></svg>`;
  const link = (label, route, cls = '', glyph = '') => `<a class="button ${cls}" href="#${route}">${glyph ? icon(glyph) : ''}${esc(label)}</a>`;
  const textLink = (label, route) => `<a class="text-link" href="#${route}">${esc(label)}${icon('arrow')}</a>`;
  const action = (label, id, cls = '', glyph = '') => `<button type="button" class="button ${cls}" data-explain="${esc(id)}">${glyph ? icon(glyph) : ''}${esc(label)}</button>`;
  const tag = (label, tone = '') => `<span class="tag ${tone}">${esc(label)}</span>`;
  const heading = (kicker, title, description, actions = '') => `<div class="page-heading"><div><div class="eyebrow">${esc(kicker)}</div><h1 tabindex="-1">${esc(title)}</h1><p>${esc(description)}</p></div>${actions ? `<div class="heading-actions">${actions}</div>` : ''}</div>`;
  const sectionHead = (title, extra = '') => `<div class="section-head"><h2>${esc(title)}</h2>${extra}</div>`;
  const panelTitle = (title, extra = '') => `<div class="panel-title"><h2>${esc(title)}</h2>${extra}</div>`;
  const details = rows => `<div class="detail-list">${rows.map(([label, value]) => `<div class="detail-row"><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join('')}</div>`;
  const field = (label, value, hint = '', full = false) => `<div class="field ${full ? 'full' : ''}"><span class="field-label">${esc(label)}</span><div class="field-box">${esc(value)}</div>${hint ? `<small>${esc(hint)}</small>` : ''}</div>`;
  const note = (text, tone = '') => `<div class="note ${tone}">${esc(text)}</div>`;
  const checklist = items => `<div class="checklist">${items.map(item => `<div class="checkline">${icon('check')}<span>${esc(item)}</span></div>`).join('')}</div>`;
  const avatar = (path, name) => `<img class="avatar" src="assets/${path}.svg" alt="${esc(name)}">`;
  const chars = [
    { name: '沈砚', image: 'shenyan', role: '归乡的调查者', control: '你 · 真人' },
    { name: '林雾', image: 'linwu', role: '守着旧案的医者', control: 'Agent' },
    { name: '陆离', image: 'luli', role: '钟楼的守夜人', control: 'Agent' },
  ];
  const worlds = {
    mist: { name: '雾川镇', image: 'mist-town', genre: '武侠 · 悬疑', description: '第七声钟响过后，一桩旧案把三个人重新带回雾川镇。', places: '钟楼 / 药铺 / 渡口', faction: '守钟人', item: '铜铃', counts: [3, 12, 2], cast: chars },
    campus: { name: '青空坂', image: 'school-twilight', genre: '青春 · 科幻', description: '放学后的第零秒，三个学生听见同一段异常电波。', places: '旧校舍 / 天文社 / 校园', faction: '天文社', item: '收音机', counts: [3, 8, 1], cast: [{ name: '小野澪', image: 'ono-mio', role: '追寻电波的学生' }, { name: '朝仓遥', image: 'asakura-haru', role: '天文社成员' }, { name: '七濑凛', image: 'nanase-rin', role: '旧校舍的知情者' }] },
    cyber: { name: '新阿瓦隆', image: 'neon-city', genre: '赛博朋克', description: '停电的城市里，一份被出租的记忆等待它真正的主人。', places: '高架桥 / 维修舱 / 记忆站', faction: '记忆交易所', item: '记忆芯片', counts: [3, 10, 1], cast: [{ name: '诺娃·里德', image: 'nova', role: '携带记忆的信使' }, { name: '艾许·沃克', image: 'ash', role: '城市维修师' }, { name: '维拉·克罗斯', image: 'vera', role: '记忆交易者' }] },
  };
  const explanations = {
    'new-world': ['新建世界', '建立一个独立的世界，填写简介、人物、地点、物件、势力与初始设定。世界可以支撑多部剧本；新建世界之后，再选择是否创建推演项目。', '此处展示入口与信息结构，不创建真实数据。'],
    'edit-world': ['编辑世界资料', '编辑世界简介与可复用的设定。人物的“怎么演”、设定的“谁知道”、素材的出处分别在对应页签管理。推演中发生的事保留在所属剧本里。'],
    'entity': ['编辑对象与角色档案', '人物记录姓名、身份、目标、声音与表演方式；地点、物件、势力和概念记录各自属性。画像、表情图与角色档案在这里关联。'],
    'fact': ['管理设定与谁知道', '每条设定标注属于世界还是只属于这次，以及所有人知道、只有指定角色知道或只有作者知道。修订设定会建立新版本，原记录保留；撤回与谁知道在这里管理。采纳新的设定与解决相抵，由创作者决定。'],
    'media': ['素材与画风', '上传画像、场景图、封面或音频，记录出处并绑定到人物、地点或幕。生成入口填写描述、选择画风并先看预计花费。此原型只展示配置说明。'],
    'other-project': ['同一世界的另一部剧本', '每部剧本独立保存写法、参与席位、平行线、幕与用量，可以共享雾川镇的世界设定。详细页面以《第七声钟响》为示例。'],
    'run': ['开演流程', '把方向、当前线生效的设定、在场角色与席位交给推演。角色席和导演席均可由 Agent 参与；演出结束后生成总结，创作者处理新设定与相抵，再决定是否定稿。', '原型不运行 Agent，不生成台词，不计算花费。'],
    'commit': ['这一幕定稿', '先查看达成度、偏离与新冒出的设定，并处理需要确认的事项。定稿后保留这一幕，下一幕沿当前平行线继续。需要重演时另开一条路，原记录仍可回看。'],
    'event-source': ['从某个发生的事开始推演', '选中的发生的事定位到它所在的幕。“从这里继续”从该定稿幕后开一条平行线；“回到这里，换一条路”从该幕之前分开并重演这一幕。方向描述具体想改变的条件。'],
    'curation': ['采纳、保留与相抵', '新冒出的设定可以采纳、只留这次或不采纳。两条设定相抵时由作者决定哪个作数；确定可以复用的设定可“收进世界”。系统提供事实与提醒，不替作者判断作品质量。'],
    'canon': ['选择正传', '选择某条平行线作为当前正传，其他线保留为另一种可能。导出剧本时仍需明确选择哪一条线。'],
    'publish': ['发布交付说明', '检查作品名、交付版本、受众、内容范围、开局方式与素材。剧本用于阅读或重建历史后续玩；模组用于新的开局。', '本页是发布流程提案。现有设计定义导出、交换包与席位邀请；发布目的地与在线目录尚待确定，此处不执行发布。'],
    'package': ['打包交付说明', 'JSON 用于交换内容，ZIP 可包含交换文档与素材文件。可读剧本可导出 Markdown、HTML 或 PDF；跑团内容可导出 Foundry 包。需保留素材出处，并按用途检查秘密内容。', '此处只展示格式与范围，不生成或下载文件。'],
    'import': ['导入模组', '选择结构化模组或含素材包，检查格式、世界设定、角色与素材清单，再创建新的世界。旧推演里的发生的事不会进入这次开局。', '此处展示检查结果示例，不读取本地文件。'],
    'import-script': ['导入剧本', '剧本导入重建所选平行线的历史、受众与角色认知，创建独立的新剧本后续玩。此能力属于设计中的后续阶段。'],
    'rulebook': ['从规则书导入', '由创作者选择目标世界，解析资料后批量审阅人物与设定候选，再接受需要的内容。与直接加载结构化模组是两个入口。'],
    'invite': ['邀请真人入席', '角色席位可以由你扮演、交给 Agent，或留为空席并向朋友提供席位链接。主持席也可以由真人或 Agent 占据。此处仅展示席位安排，不发送邀请。'],
    'turn': ['玩家行动与发言', '在公屏输入自己的角色想说或想做的事。跑团写法下可以请求裁定；编剧写法下按照席位安排推进场景。玩家只接收自己角色可见的发生的事。'],
    'private': ['私下与桌外说话', '私下交谈只向指定席位展示；桌外说话用于参与者讨论，不直接成为世界里的事实。原型只描述入口与可见范围。'],
    'save': ['存档与续玩', '保存当前游戏的位置、角色席位与已发生的事。继续游戏回到对应会话。新的游戏拥有自己的进度，不改写创作者交付的原作品。'],
    'presentation': ['主舞台呈现方案', '稿纸按幕阅读旁白与对白；聊天把演出展示为连续的公屏；视觉小说以背景、立绘与字幕组织当前场景。三种形式展示同一份内容，规则与角色知情范围由游戏本身决定。', '这里只提供静态版式预览，不实现呈现切换、打字、自动播放或音频效果。'],
    'theme': ['主题偏好', '炉边书房、世界手札、雾中剧场是视觉风格；日光、深夜、跟随系统是明暗偏好。主题只影响颜色与材质，左侧导航和页内页签保持原位。', '此原型展示主题样稿，不应用或保存主题。'],
    'settings': ['设置入口', '个人资料、钥匙、分层用模型、花费策略、素材生成路由与本地数据在此集中管理。写法和席位放在具体剧本或游戏设置中。', '这里展示设置项，不连接服务，也不保存配置。'],
    'player-access': ['玩家视角', '剧场只呈现所扮演角色可见的公屏、我所知与自己的操作。作者方向、设定候选、总结、平行线和秘密管理属于创作工作台。', '左侧是本原型的评审导航，便于跨工作区查看页面；真实玩家入口只开放获准的游玩功能。'],
  };
  const groups = [
    ['', '', [['overview', '产品总览', 'grid', '00']]],
    ['创作者', 'CREATE', [['worlds', '世界管理', 'world', '01'], ['projects', '推演工作台', 'stage', '02'], ['publish', '发布与打包', 'publish', '03']]],
    ['玩家', 'PLAY', [['library', '作品与模组', 'book', '04'], ['games', '游戏会话', 'play', '05']]],
    ['共用', 'PREFERENCES', [['presentation', '呈现与主题', 'palette', '06'], ['settings', '设置', 'settings', '07']]],
  ];
  const routeNames = { overview: '产品总览', worlds: '世界管理', world: '世界管理', projects: '推演工作台', project: '推演工作台', publish: '发布与打包', library: '作品与模组', games: '游戏会话', lobby: '游戏会话', game: '游戏会话', presentation: '呈现与主题', settings: '设置' };
  const activeNav = page => ({ world: 'worlds', project: 'projects', lobby: 'games', game: 'games' }[page] || page);
  let route;
  const tabs = (page, entries, current, query = '') => `<nav class="tabs" aria-label="${esc(routeNames[page])}内的功能">${entries.map(([id, label]) => `<a href="#${page}/${id}${query}" class="${id === current ? 'active' : ''}" ${id === current ? 'aria-current="page"' : ''}>${esc(label)}</a>`).join('')}</nav>`;
  const getTab = (allowed, fallback) => allowed.includes(route.tab) ? route.tab : fallback;
  function shell(inner) {
    const active = activeNav(route.page);
    const workspace = ['worlds', 'projects', 'publish'].includes(active) ? '创作者工作区' : ['library', 'games'].includes(active) ? '玩家工作区' : '产品原型';
    return `<div class="shell"><aside class="sidebar"><a class="brand" href="#overview">${icon('flame')}<span><strong>Fireside</strong><small>围炉，让故事发生</small></span></a><nav aria-label="原型模块导航">${groups.map(([label, english, items]) => `<div class="${label ? 'nav-group' : ''}">${label ? `<div class="nav-group-title">${label}<span>${english}</span></div>` : ''}${items.map(([id, title, glyph, number]) => `<a class="nav-link ${id === active ? 'active' : ''}" href="#${id}" ${id === active ? 'aria-current="page"' : ''}>${icon(glyph)}<span>${title}</span><span class="nav-index">${number}</span></a>`).join('')}</div>`).join('')}</nav><div class="sidebar-bottom"><p class="sidebar-note">产品结构原型<br>固定导航 · 功能与流程示意</p><div class="profile"><span class="profile-mark">炉</span><span>原型浏览者<small>示例资料 · 无真实操作</small></span></div></div></aside><div class="workspace"><header class="topbar"><div class="breadcrumbs"><a href="#overview">${workspace}</a><span>/</span><strong>${routeNames[route.page]}</strong></div><div class="top-actions"><span class="prototype-label">结构原型 · 示例数据</span><a href="#presentation/themes">${icon('palette')}主题方案</a><a href="#settings">${icon('settings')}设置</a></div></header><main class="content" id="main-content">${inner}<footer class="prototype-foot"><span>原型说明：页面导航与版式预览可浏览；业务按钮仅展示流程说明。</span><span>Fireside · 世界 / 推演 / 游玩</span></footer></main></div></div>`;
  }
  function overview() {
    const moduleItems = [
      ['world', '世界管理', '人物、地点、物件、势力、设定与素材。一个世界，可以承载多部剧本。', 'worlds', '01'],
      ['stage', '推演工作台', '围绕某个发生的事设置方向，安排席位，演出、总结、定稿与平行线对照。', 'projects', '02'],
      ['publish', '发布与打包', '选择交付范围、版本与受众，区分可读剧本、可续玩剧本与重新开局的模组。', 'publish', '03'],
      ['book', '作品与模组', '查看创作者交付的作品；导入剧本或模组，并明确每种内容如何开始游玩。', 'library', '04'],
      ['play', '游戏会话', '创建开局、分配真人与 Agent 席位、进入剧场，或从自己的存档继续。', 'games', '05'],
      ['palette', '呈现与主题', '稿纸、聊天与视觉小说的舞台样稿；主题、明暗与阅读偏好分开表达。', 'presentation', '06'],
    ];
    return `${heading('PRODUCT STRUCTURE / 产品结构', '一个世界，两种进入方式。', '创作者搭建世界、推演故事并交付作品；玩家取用作品，在自己的游戏中继续故事。', link('查看创作工作区', 'worlds', 'primary', 'arrow'))}
      <div class="grid-2"><section class="panel flow-card">${tag('创作者工作区')}<h2>创造、推演，然后交付。</h2><p>世界资产和某一次故事的演出记录分开管理。</p><div class="flow">${[['01', '管理世界', '人物 / 设定 / 关系 / 素材'], ['02', '围绕事件推演', '方向 / 席位 / 平行线'], ['03', '整理与交付', '剧本 / 模组 / 素材包']].map(([number, title, detail]) => `<div class="flow-item"><span>${number}</span><strong>${title}</strong><small>${detail}</small></div>`).join('')}</div>${textLink('进入世界管理', 'worlds')}</section>
      <section class="panel flow-card">${tag('玩家工作区', 'indigo')}<h2>选择作品，开始自己的故事。</h2><p>取用已交付内容，也可以加载自己的模组。</p><div class="flow">${[['01', '取用内容', '已发布剧本 / 导入模组'], ['02', '准备开局', '角色 / 写法 / 真人与 Agent'], ['03', '进入剧场', '行动 / 我所知 / 存档续玩']].map(([number, title, detail]) => `<div class="flow-item"><span>${number}</span><strong>${title}</strong><small>${detail}</small></div>`).join('')}</div>${textLink('进入作品与模组', 'library')}</section></div>
      <section class="section">${sectionHead('贯穿产品的对象关系', '<p>世界可复用；每一次故事都有自己的记录。</p>')}<div class="panel object-strip"><div><h3>世界</h3><p>人物、设定、关系、素材<br>长期保存与复用</p></div>${icon('arrow')}<div><h3>剧本 / 牌局</h3><p>来自某个世界的推演项目<br>拥有席位、平行线与幕</p></div>${icon('arrow')}<div><h3>交付内容 → 玩家游戏</h3><p>模组重新开局，剧本可续玩<br>游戏保存独立进度</p></div></div></section>
      <section class="section">${sectionHead('模块地图', '<p>点击进入具体页面与功能说明</p>')}<div class="grid-3">${moduleItems.map(([glyph, title, description, href, number]) => `<article class="panel module-card"><div class="module-top">${icon(glyph)}<span class="small">${number}</span></div><h3>${title}</h3><p>${description}</p>${textLink('查看模块', href)}</article>`).join('')}</div></section>
      ${note('导航约定：一级模块始终在左侧；子功能始终在内容区顶部；右侧仅放当前对象的详情。舞台形式与主题都沿用这个框架。', 'green')}`;
  }
  function worldLibrary() {
    return `${heading('CREATOR / 世界管理', '我的世界', '管理可复用的人物与世界设定，再从这个世界创建不同的推演项目。', action('新建世界', 'new-world', 'primary', 'plus'))}<div class="grid-3">${Object.entries(worlds).map(([id, w]) => `<article class="panel"><div class="world-cover"><img src="assets/${w.image}.svg" alt="${w.name}场景">${tag(w.genre)}</div><div class="world-copy"><h2>${w.name}</h2><p>${w.description}</p><div class="metric-row"><span>${w.counts[0]} 位人物</span><span>${w.counts[1]} 条设定</span><span>${w.counts[2]} 个推演项目</span></div><div class="card-footer">${textLink('管理世界', `world/overview?world=${id}`)}${link('从这里推演', `projects/new?world=${id}`, 'small')}</div></div></article>`).join('')}</div><section class="section">${sectionHead('世界管理包含什么')}<div class="grid-3">${[['人物与对象', '人物、地点、物件、势力、概念分别建档；人物另有怎么演的角色档案。'], ['设定与关系', '记录属于世界的设定、谁知道以及出处，用关系图查看对象间的连接。'], ['素材与画风', '画像、场景图、封面、配乐与环境音归于世界，再绑定到具体对象或幕。']].map(([title, body]) => `<article class="panel panel-pad"><h3>${title}</h3><p class="description">${body}</p></article>`).join('')}</div></section>${note('“世界”是创作底座。“剧本 / 牌局”在推演工作台管理，不把某一次演出的结果直接当作世界的初始设定。')}`;
  }
  function worldDetail() {
    const id = Object.hasOwn(worlds, route.query.get('world')) ? route.query.get('world') : 'mist';
    const w = worlds[id];
    const tab = getTab(['overview', 'entities', 'facts', 'graph', 'media'], 'overview');
    const fact = id === 'mist' ? '雾川镇的钟楼每夜只响六次，第七声钟响是一种异常信号。' : id === 'campus' ? '旧校舍的广播会在放学后多播放一秒无法解释的电波。' : '停电期间，记忆交易所的离线备份仍然可以被读取。';
    const header = heading('CREATOR / 世界档案', w.name, w.description, link('返回世界库', 'worlds', '', 'world') + link('新建推演', `projects/new?world=${id}`, 'primary', 'plus'));
    const context = `<div class="context-bar"><div><strong>世界资产</strong><span> · ${w.genre} · 可供多部剧本使用</span></div>${action('编辑世界资料', 'edit-world', 'small')}</div>`;
    let content;
    if (tab === 'overview') content = `<div class="grid-3">${[[`${w.counts[0]}`, '人物档案', '另外管理地点、物件、势力与概念'], [`${w.counts[1]}`, '世界设定', '逐条标记出处与谁知道'], [`${w.counts[2]}`, '关联推演项目', '每个项目独立管理幕与平行线']].map(([number, title, body]) => `<article class="panel summary-card"><h3>${title}</h3><strong>${number}</strong><p>${body}</p></article>`).join('')}</div><section class="section">${sectionHead('世界概要')}<div class="grid-2"><section class="panel panel-pad"><h3>这个世界如何运转</h3><p class="description">${fact}</p><div class="row">${tag('人物与地点', 'neutral')}${tag('世界设定')}${tag('素材与出处', 'neutral')}</div></section><section class="panel">${panelTitle('基于这个世界的推演')}${id === 'mist' ? `<div class="list-row"><div><h3>第七声钟响</h3><p>编剧 · 3 条平行线 · 第 3 幕草稿</p></div>${textLink('打开', 'project/stage')}</div><div class="list-row"><div><h3>未寄出的信</h3><p>跑团 · 1 条平行线 · 开局准备</p></div>${action('项目说明', 'other-project', 'small')}</div>` : `<div class="list-row"><div><h3>${id === 'campus' ? '放学后的第零秒' : '霓虹断电之后'}</h3><p>示例项目 · 可从世界重新设置开场</p></div>${link('设置开场', `projects/new?world=${id}`, 'small')}</div>`}</section></div></section>`;
    if (tab === 'entities') content = `<div class="details-grid"><div><section class="panel">${panelTitle('人物', action('添加人物', 'entity', 'small', 'plus'))}${w.cast.map(c => `<div class="list-row"><div class="list-main">${avatar(c.image, c.name)}<div><h3>${c.name}</h3><p>${c.role} · 档案 / 怎么演 / 画像</p></div></div>${action('查看档案', 'entity', 'small')}</div>`).join('')}</section><section class="section panel">${panelTitle('其他对象')}<div class="table-scroll"><table><thead><tr><th>类型</th><th>已收录</th><th>管理内容</th></tr></thead><tbody>${[['地点', w.places, '描述、场景图与关联设定'], ['物件', w.item, '属性、持有关系与用途'], ['势力', w.faction, '成员、立场与关系'], ['概念', '世界运行规则', '规则说明与来源']].map(row => `<tr>${row.map(value => `<td>${value}</td>`).join('')}</tr>`).join('')}</tbody></table></div></section></div><aside><section class="panel">${panelTitle('角色档案结构')}${details([['身份', '名字、经历与目标'], ['怎么演', '说话方式、动机与底线'], ['所知设定', '从设定的知晓范围关联'], ['素材', '默认画像与表情图']])}</section>${note('人物是世界对象，秘密与知晓范围在设定页管理。由真人还是 Agent 扮演，属于具体剧本或游戏的席位配置。')}</aside></div>`;
    if (tab === 'facts') content = `<section class="panel">${panelTitle('世界设定', action('新增设定', 'fact', 'small', 'plus'))}${[[fact, '所有人知道', '公共设定'], [id === 'mist' ? '第七声钟响是守钟人的求救暗号；林雾尚未告诉沈砚。' : `${w.cast[1].name}保管着关键线索，但还没有告诉${w.cast[0].name}。`, `只有${w.cast[1].name}知道`, '秘密设定'], ['开场的异常现象有一个尚未揭露的原因。', '只有作者知道', '幕后设定']].map(([body, knowledge, type]) => `<div class="list-row"><div class="fact-copy"><div class="row">${tag('属于世界')}${tag(type, 'neutral')}</div><p>${body}</p><p class="small">谁知道：${knowledge} · 来源：作者设定</p></div>${action('修订 / 谁知道', 'fact', 'small')}</div>`).join('')}</section>${note('“属于世界 / 只属于这次”决定是否复用；“谁知道”决定可见范围。这是两个独立的属性。')}`;
    if (tab === 'graph') content = `<div class="details-grid"><section class="panel">${panelTitle('世界关系示意', tag('关系图样稿', 'neutral'))}<div class="graph"><div class="graph-col">${w.cast.slice(0, 2).map(c => `<div class="graph-node">${c.name}<br><span class="small">人物</span></div>`).join('')}</div><div class="graph-edge">与旧线索有关 ──<br>共同来到 ──<br>由某人保管 ──</div><div class="graph-col"><div class="graph-node">${w.places.split(' / ')[0]}<br><span class="small">地点</span></div><div class="graph-node">${w.item}<br><span class="small">物件</span></div></div></div></section><aside><section class="panel panel-pad"><h3>关系图负责什么</h3><p class="description">用节点表示世界对象，用连接表示已有设定中的关系。选择对象可查看它关联的设定与来源。</p>${action('对象详情说明', 'entity', 'small')}</section></aside></div>`;
    if (tab === 'media') content = `<div class="grid-3"><article class="panel media-card portrait"><img src="assets/${w.cast[0].image}.svg" alt="${w.cast[0].name}画像"><h3>${w.cast[0].name} · 默认画像</h3><p>图片 · 绑定人物 · 原型示例素材</p></article><article class="panel media-card"><img src="assets/${w.image}.svg" alt="${w.name}场景图"><h3>${w.name} · 场景图</h3><p>图片 · 绑定地点 · 原型示例素材</p></article><article class="panel panel-pad"><div class="eyebrow">AUDIO / 音频</div><h3>环境音与配乐</h3><p class="description">配置场景环境音、段落配乐与音量；按世界、地点或幕关联。</p>${tag('音频槽位示意', 'neutral')}<div class="section">${action('上传 / 生成素材', 'media', 'small', 'image')}</div></article></div><section class="section panel">${panelTitle('世界画风与素材管理')}${details([['默认画风', `${w.genre} · 示意方案`], ['素材出处', '上传来源 / 生成记录 / 使用说明'], ['绑定位置', '人物、地点、世界封面、幕'], ['打包策略', '素材清单或含文件的素材包']])}</section>${note('素材、画风、生成与绑定在这个模块集中表达；此版不生成图片，不播放音频。')}`;
    return `${header}${context}${tabs('world', [['overview', '概览'], ['entities', '人物与对象'], ['facts', '设定与秘密'], ['graph', '关系图'], ['media', '素材与画风']], tab, `?world=${id}`)}${content}`;
  }
  function projectLibrary() {
    if (route.tab === 'new') return newProject();
    return `${heading('CREATOR / 推演工作台', '推演项目', '每个项目选用一个世界，独立管理写法、席位、平行线与演出记录。', link('新建推演', 'projects/new', 'primary', 'plus'))}<section class="panel">${panelTitle('我的剧本与牌局', '<span class="small">按世界归属查看</span>')}<div class="table-scroll"><table><thead><tr><th>项目</th><th>所属世界</th><th>写法 / 席位</th><th>当前进度</th><th>进入</th></tr></thead><tbody><tr><td><strong>第七声钟响</strong><small>围绕钟楼求救信号推演</small></td><td>雾川镇</td><td>编剧<small>导演 + 3 位角色</small></td><td>${tag('第 3 幕草稿', 'rust')}<small>正传 + 2 条平行线</small></td><td>${link('打开工作台', 'project/stage', 'small')}</td></tr><tr><td><strong>未寄出的信</strong><small>同一世界下的另一场故事</small></td><td>雾川镇</td><td>跑团<small>GM + 3 位角色</small></td><td>${tag('开局准备', 'neutral')}</td><td>${action('查看项目说明', 'other-project', 'small')}</td></tr><tr><td><strong>放学后的第零秒</strong><small>从校园异常电波展开</small></td><td>青空坂</td><td>编剧<small>导演 + 3 位角色</small></td><td>${tag('开场示例', 'neutral')}</td><td>${link('设置开场', 'projects/new?world=campus', 'small')}</td></tr></tbody></table></div></section><section class="section">${sectionHead('一个推演项目的功能边界')}<div class="grid-3">${[['舞台与席位', '写方向、看演出、安排人类或 Agent 参与。草稿经总结与作者确认后定稿。', 'project/stage'], ['平行线与对照', '从某个发生的事定位到幕，尝试另一种可能，保留并比较不同结果。', 'project/lines'], ['整理与观察', '处理新设定与相抵，收回可复用内容；观察悬置线索与使用情况。', 'project/curation']].map(([title, body, target]) => `<article class="panel module-card"><h3>${title}</h3><p>${body}</p>${textLink('查看示例', target)}</article>`).join('')}</div></section>`;
  }
  function newProject() {
    const id = Object.hasOwn(worlds, route.query.get('world')) ? route.query.get('world') : 'mist';
    const w = worlds[id];
    const event = id === 'mist' ? '钟楼在深夜响起第七声，守夜人没有出现。' : id === 'campus' ? '放学后，旧校舍的广播多播放了一秒电波。' : '全城停电后，一份记忆芯片突然发出定位信号。';
    return `${heading('CREATOR / 新建推演', '围绕一个事件，展开故事。', '先确定世界与起始条件，再选择写法与席位。也可以从某一幕已有的发生的事继续。', link('返回项目列表', 'projects'))}<div class="step-strip">${['选择世界', '起始事件', '写法与席位', '进入工作台'].map((item, index) => `<div class="${index === 1 ? 'current' : ''}"><b>0${index + 1}</b>${item}</div>`).join('')}</div><div class="details-grid"><section class="panel">${panelTitle('推演开场配置', tag('字段示意', 'neutral'))}<div class="panel-pad"><div class="form-grid">${field('所属世界', w.name, '人物与初始设定来自这个世界。')}${field('项目名称', id === 'mist' ? '第七声钟响' : id === 'campus' ? '放学后的第零秒' : '霓虹断电之后')}${field('起始事件', event, '新开场写下事件；已有演出则选择发生的事所在的幕。', true)}${field('想观察的方向', '如果一位知情者选择隐瞒，其他角色会怎样发现线索？', '描述想观察的碰撞与条件，不指定角色必须得出什么结论。', true)}${field('来源', '新开场 / 已有幕中的发生的事', '已有记录提供“从这里继续”与“回到这里换一条路”。')}${field('写法', '编剧 / 跑团', '写法决定推进方式、旁白、裁定与桌外说话。')}${field('在场角色', w.cast.map(c => c.name).join('、'))}${field('席位安排', '导演 / GM：Agent；角色：你、Agent、空席', '真人与 Agent 都是席位占据者。')}${field('Agent 游玩风格', '探索 / 社交 / 战斗 / 挑战规则', '跑团时的参与风格，与角色的怎么演分开配置。', true)}</div><div class="form-actions"><p>配置仅作结构示意；下页查看雾川镇的完整工作台样稿。</p>${link('查看示例工作台', 'project/stage', 'primary', 'arrow')}</div></div></section><aside><section class="panel">${panelTitle('两种起点')}${details([['新的事件', '建立首幕与开场条件'], ['已有发生的事', '定位到所属幕'], ['从这里继续', '在定稿幕后开线'], ['回到这里换一条路', '另开平行线重演该幕']])}</section>${note('原来的定稿记录保留。改变开场条件、角色反应或方向，在另一条平行线上观察结果。')}${action('事件起点说明', 'event-source', 'small', 'fork')}</aside></div>`;
  }
  function projectDetail() {
    const tab = getTab(['stage', 'lines', 'compare', 'curation', 'insights', 'settings'], 'stage');
    const head = heading('CREATOR / 推演项目', '第七声钟响', '雾川镇 · 编剧写法 · 由导演与角色席位共同推进故事。', link('项目列表', 'projects') + link('交付这个作品', 'publish/script', '', 'publish'));
    const context = `<div class="context-bar"><div><strong>当前项目：第七声钟响</strong><span> · 当前线：正传 · 第 3 幕草稿</span></div>${textLink('查看世界资产', 'world/overview?world=mist')}</div>`;
    let content;
    if (tab === 'stage') content = `${note('舞台中心展示演出；方向、席位与总结放在正文之外。这里以稿纸为创作主舞台，其他形式在“呈现与主题”查看。', 'green')}<div class="details-grid"><section class="panel"><div class="stage-toolbar"><span>第 3 幕 · 药铺的来客</span><div class="row">${tag('草稿', 'rust')}${link('查看版式方案', 'presentation/script', 'small')}</div></div>${paper('author')}<div class="direction"><div class="row between"><h3>下一步方向</h3><span class="small">简单方向 / 具体场景</span></div><p>让沈砚追问第七声钟响的来源；林雾可以选择隐瞒。先观察两人的反应，再决定是否让陆离进场。</p><div class="row between">${action('开演', 'run', 'primary', 'play')}${link('查看总结与设定整理', 'project/curation', 'small', 'arrow')}</div></div></section><aside><section class="panel seat-list">${panelTitle('本次席位', link('配置', 'project/settings', 'small'))}<div class="list-row"><div class="list-main">${icon('stage')}<div><h3>导演席</h3><p>Agent · 旁白与推进</p></div></div>${tag('驱动席', 'neutral')}</div>${chars.map(c => `<div class="list-row"><div class="list-main">${avatar(c.image, c.name)}<div><h3>${c.name}</h3><p>${c.control}</p></div></div>${tag('角色席', 'neutral')}</div>`).join('')}</section><section class="section panel">${panelTitle('一幕的推进过程')}<div class="phase-list">${[['方向', '确定本次想观察什么'], ['演出', '真人或 Agent 占席参与'], ['总结与整理', '查看达成度、偏离与新设定'], ['这一幕定稿', '由作者确认，留作下一幕起点']].map(([title, body], index) => `<div class="phase ${index === 2 ? 'current' : ''}"><strong>${title}</strong><p>${body}</p></div>`).join('')}</div></section>${action('这一幕定稿', 'commit', 'small', 'check')}</aside></div>`;
    if (tab === 'lines') content = `<section class="panel">${panelTitle('幕与平行线', action('从发生的事开线', 'event-source', 'small', 'fork'))}<div class="timeline">${[['正传', '目前采用的故事线', [['第 1 幕', '钟楼异响', ''], ['第 2 幕', '药铺问讯', ''], ['第 3 幕', '药铺的来客', 'draft']]], ['另一种可能 A', '从第 2 幕之前分开', [['共同起点', '第 1 幕', ''], ['第 2 幕', '林雾坦白', 'parallel']]], ['另一种可能 B', '从第 2 幕之后继续', [['共同历史', '第 1、2 幕', ''], ['第 3 幕', '绕道渡口', 'parallel']]]].map(([label, hint, nodes]) => `<div class="timeline-row"><div class="timeline-label">${label}<small>${hint}</small></div><div class="timeline-nodes">${nodes.map(([name, caption, cls], index) => `${index ? '<span class="connector">→</span>' : ''}<span class="act-node ${cls}">${name}<small>${caption}</small></span>`).join('')}</div></div>`).join('')}</div></section><section class="section panel">${panelTitle('选择已有的发生的事作为推演起点')}<div class="list-row"><div><h3>第 2 幕 · 林雾把铜铃藏进药柜</h3><p>角色动作 · 已定稿 · 先定位到所属幕，再选如何分开。</p></div><div class="row">${action('从这里继续', 'event-source', 'small')}${link('回到这里，换一条路', 'projects/new?world=mist', 'small')}</div></div></section><div class="row">${link('对照两条线', 'project/compare', 'primary', 'fork')}${action('把另一条线选作正传', 'canon')}</div>${note('平行线共同保留分开之前的历史；重演产生新的幕，不修改已定稿的原记录。')}`;
    if (tab === 'compare') content = `<div class="context-bar"><span>对照范围：共同起点之后的发生的事与当前生效设定</span>${tag('正传 ↔ 另一种可能 A', 'indigo')}</div><div class="grid-2"><section class="panel">${panelTitle('正传', tag('第 2 幕已定稿'))}<div class="panel-pad"><h3>林雾继续隐瞒</h3><p class="description">沈砚只听见“钟楼出了故障”的解释。铜铃留在药柜，药铺成为下一幕的调查目标。</p>${tag('沈砚尚不知道铜铃位置', 'neutral')}</div></section><section class="panel">${panelTitle('另一种可能 A', tag('第 2 幕已定稿', 'indigo'))}<div class="panel-pad"><h3>林雾选择坦白</h3><p class="description">沈砚得到铜铃，并知道第七声是求救信号。两人决定先去钟楼。</p>${tag('沈砚知道求救信号', 'indigo')}</div></section></div><section class="section panel">${panelTitle('差异按事实呈现')}<div class="table-scroll"><table><thead><tr><th>对照项</th><th>正传</th><th>另一种可能 A</th></tr></thead><tbody><tr><td>铜铃的位置</td><td>药柜</td><td>沈砚手中</td></tr><tr><td>沈砚所知</td><td>只有故障的说法</td><td>知道守钟人的求救信号</td></tr><tr><td>独有的发生的事</td><td>沈砚留下调查药铺</td><td>两人约定前往钟楼</td></tr></tbody></table></div></section><div class="row">${action('把这条设定捡回正传', 'curation', 'small')}${action('选择正传', 'canon', 'small')}</div>`;
    if (tab === 'curation') content = `<div class="grid-3"><article class="panel panel-pad"><div class="eyebrow">总结 · 达成度</div><h3>追问钟声来源</h3><p class="description">沈砚开始调查铜铃，林雾给出了间接回应。来源尚未揭明。</p></article><article class="panel panel-pad"><div class="eyebrow">总结 · 偏离</div><h3>出现新的去向</h3><p class="description">陆离的来访让调查转向渡口，原方向仍可继续。</p></article><article class="panel panel-pad"><div class="eyebrow">总结 · 新冒出的设定</div><h3>2 条等待作者决定</h3><p class="description">演出产生候选，不会自动变成世界设定。</p></article></div><section class="section panel">${panelTitle('新冒出的设定', tag('作者决定', 'rust'))}${[['铜铃由林雾保管多年。', '只属于这次'], ['守钟人与渡口船工有固定的联络暗号。', '可考虑收进世界']].map(([body, hint]) => `<div class="list-row"><div class="fact-copy"><p>${body}</p><p>${hint} · 来源：第 3 幕演出</p></div><div class="row">${action('采纳', 'curation', 'small')}${action('只留这次', 'curation', 'small')}${action('不采纳', 'curation', 'small')}</div></div>`).join('')}</section><section class="panel">${panelTitle('相抵 · 哪个作数', tag('1 项', 'rust'))}<div class="list-row"><div><h3>铜铃究竟在谁手里？</h3><p>当前线第 2 幕：林雾将它藏在药柜。第 3 幕新候选：陆离已拿到铜铃。</p></div>${action('查看并决定', 'curation', 'small')}</div></section><div class="section row">${action('收进世界', 'curation', '', 'world')}${action('这一幕定稿', 'commit', 'primary', 'check')}</div>`;
    if (tab === 'insights') content = `<div class="grid-3">${[['2', '尚未回应的线头', '铜铃与渡口来信'], ['3', '尚未用到的世界设定', '只列使用情况'], ['1', '尚未决定的相抵', '等待创作者处理']].map(([number, title, body]) => `<article class="panel summary-card"><h3>${title}</h3><strong>${number}</strong><p>${body}</p></article>`).join('')}</div><section class="section panel">${panelTitle('观察手记', tag('只呈现事实与提醒', 'neutral'))}<div class="list-row"><div><h3>铜铃在第 2 幕出现，尚未揭示用途</h3><p>线头 · 可在下一幕方向中引用；也可以继续留待后文。</p></div>${action('这幕用它', 'curation', 'small')}</div><div class="list-row"><div><h3>渡口来信仍未被任何角色读到</h3><p>悬置物件 · 首次出现于第 1 幕。</p></div>${action('知道了', 'curation', 'small')}</div></section>${note('观察手记用于回看线索、设定使用与待处理事项；取舍与故事方向由创作者决定。')}`;
    if (tab === 'settings') content = `<div class="grid-2"><section class="panel">${panelTitle('写法与推进规则')}<div class="setting-row"><div><h3>编剧 / 跑团</h3><p>编剧围绕方向与表演；跑团围绕行动、障碍与裁定。</p></div><span class="control-preview">编剧 · 示例</span></div><div class="setting-row"><div><h3>导演 / GM 席位</h3><p>编剧由导演推进，跑团由 GM 主持；真人与 Agent 均可入席。</p></div>${action('查看席位规则', 'invite', 'small')}</div><div class="setting-row"><div><h3>旁白、私下、桌外说话、裁定</h3><p>按写法开放对应入口；不会随主题或舞台版式变化。</p></div>${tag('按写法配置', 'neutral')}</div></section><section class="panel">${panelTitle('参与席位')}${chars.map(c => `<div class="setting-row"><div class="list-main">${avatar(c.image, c.name)}<div><h3>${c.name}</h3><p>角色席位 · ${c.control}</p></div></div>${action('换成我 / Agent / 空席', 'invite', 'small')}</div>`).join('')}</section></div><section class="section panel">${panelTitle('花费与模型')}<div class="setting-row"><div><h3>预计花费与运行上限</h3><p>开演前显示预计花费；按项目设置预算与同时推进的线数。</p></div>${action('配置说明', 'settings', 'small')}</div><div class="setting-row"><div><h3>分层用模型</h3><p>角色、旁白、总结与素材生成分别选择服务；详细配置在全局设置。</p></div>${link('全局设置', 'settings/models', 'small')}</div></section>`;
    return `${head}${context}${tabs('project', [['stage', '舞台'], ['lines', '平行线'], ['compare', '对照'], ['curation', '总结与设定整理'], ['insights', '观察手记'], ['settings', '项目设置']], tab)}${content}`;
  }
  function paper(view) {
    return `<article class="paper"><div class="scene-label">雾川镇 · 药铺 · 夜雨</div><h2>药铺的来客</h2><p class="narration">门外的雨没有停。沈砚放下油纸伞，望向柜台后那只没有系绳的铜铃。</p><div class="speech"><strong>沈砚</strong><p>“昨夜的第七声，是谁敲的？”</p></div><div class="speech"><strong>林雾</strong><p>“钟楼的事，你应该去问守夜人。”</p></div>${view === 'author' ? '<p class="narration">林雾的手停在药柜前，话说到一半，又收了回去。</p><div class="stage-cue">作者所见 · 演出记录在此阅读，方向与整理在正文之外。</div>' : '<p class="narration">她抬起头，门口传来第二个人的脚步声。</p><div class="stage-cue">你的角色：沈砚 · 公屏只呈现你看得见的内容。</div>'}</article>`;
  }
  function publish() {
    const tab = getTab(['script', 'module', 'bundle'], 'script');
    const labels = { script: '剧本', module: '模组', bundle: '素材包' };
    const options = [
      ['script', '剧本', '交付某条平行线已定稿的设定与发生的事，供阅读或重建历史后续玩。', '阅读 / 续玩'],
      ['module', '模组', '交付世界的初始设定与人物，不带旧的演出记录，供玩家重新开局。', '新的游戏'],
      ['bundle', '含素材的包', '把剧本或模组与画像、场景、音频一起打包，保留素材清单与出处。', '携带素材交付'],
    ];
    return `${heading('CREATOR / 发布与打包', '把故事整理成可以交付的作品。', '先选择用途与内容范围，再表达版本、受众、格式及玩家如何使用。', action('发布说明', 'publish', '', 'publish'))}<div class="choice-grid">${options.map(([id, title, body, purpose]) => `<a class="choice ${tab === id ? 'active' : ''}" href="#publish/${id}" ${tab === id ? 'aria-current="page"' : ''}>${tag(purpose, id === 'script' ? 'indigo' : '')}<h3>${title}</h3><p>${body}</p><small>${tab === id ? '当前交付类型' : '查看配置 →'}</small></a>`).join('')}</div><div class="details-grid"><section class="panel">${panelTitle(`${labels[tab]}交付配置`, tag('流程样稿', 'neutral'))}<div class="panel-pad"><div class="form-grid">${field('作品名称', tab === 'module' ? '雾川镇 · 开局模组' : '第七声钟响')}${field('交付版本', 'v1.0 · 版本说明样稿')}${field('内容来源', tab === 'module' ? '雾川镇 · 世界设定的初始值' : '第七声钟响 · 正传 · 已定稿第 1–2 幕', tab === 'script' ? '第 3 幕仍是草稿，本次不交付。' : tab === 'module' ? '排除旧演出造成的变化，保留作者最新修订的世界设定。' : '基础内容可选择剧本或模组。')}${field('玩家使用方式', tab === 'module' ? '重新开局' : tab === 'script' ? '阅读 / 从已有历史继续' : '按包内剧本或模组进入')}${field('受众与秘密', '玩家公开讲义 / 主持资料 / 完整交换包', '公开讲义只含可公开正文；完整交换包保留主持资料与受众范围。')}${field('交付格式', tab === 'bundle' ? 'ZIP · 交换文档 + 素材文件' : tab === 'module' ? 'JSON / Foundry / 含素材 ZIP' : 'Markdown / HTML / PDF / JSON', '可读格式与可导入格式分开选择。')}${field('开局说明', tab === 'module' ? '钟楼响起第七声；沈砚返回雾川镇。选择编剧或跑团写法，再安排席位。' : '从第 2 幕之后开始。玩家在独立的新剧本中继续这段历史。', '开场场景与席位说明随作品交付；首幕配置表达为开局模板。', true)}</div><div class="form-actions"><p>发布、导出与打包在这里表达用途，不执行外部操作。</p><div class="row">${action('打包文件', 'package', '', 'import')}${action('发布作品', 'publish', 'primary', 'publish')}</div></div></div></section><aside><section class="cover-preview"><div class="eyebrow">DELIVERY PREVIEW / 交付封面</div>${tag(tab === 'module' ? '重新开局' : '阅读与续玩')}<h2>${tab === 'module' ? '雾川镇' : '第七声钟响'}</h2><p>${tab === 'module' ? '一座钟楼，一声不该响起的钟声。你的角色将亲自进入这个世界。' : '雨夜的药铺里，三个人守着同一桩旧案的不同部分。'}</p><div class="row">${tag('v1.0 · 样稿', 'neutral')}${tag(labels[tab], 'neutral')}</div></section><section class="section panel">${panelTitle('交付前确认')}${checklist(['已明确来源与定稿范围', '已明确谁能看到秘密', '已区分阅读与开局用途', '素材记录出处与使用说明'])}</section></aside></div>${note('发布是本轮补充的产品流程提案，发布目的地与在线作品目录尚待确定；已确定的设计能力包括导出、交换包、素材包与席位邀请。')}`;
  }
  function library() {
    const tab = getTab(['collection', 'import'], 'collection');
    let content;
    if (tab === 'collection') content = `<div class="grid-3"><article class="panel"><div class="world-cover"><img src="assets/mist-town.svg" alt="雾川镇场景">${tag('已发布剧本 · 示例', 'indigo')}</div><div class="world-copy"><h2>第七声钟响</h2><p>已定稿的第 1–2 幕。可阅读已有推演，也可从第 2 幕后接着玩。</p><div class="metric-row"><span>来自创作者交付</span><span>v1.0 样稿</span></div><div class="card-footer">${action('阅读说明', 'import-script', 'small')}${link('从这里续玩', 'lobby?source=script', 'small primary')}</div></div></article><article class="panel"><div class="world-cover"><img src="assets/mist-town.svg" alt="模组场景">${tag('模组 · 示例')}</div><div class="world-copy"><h2>雾川镇</h2><p>包含人物、初始设定与开局说明。从钟楼异响开始一次新的游戏。</p><div class="metric-row"><span>世界底座</span><span>不带旧演出</span></div><div class="card-footer">${action('内容说明', 'import', 'small')}${link('用模组开局', 'lobby?source=module', 'small primary')}</div></div></article><article class="panel"><div class="world-cover"><img src="assets/school-twilight.svg" alt="青空坂场景">${tag('导入的模组 · 示例', 'neutral')}</div><div class="world-copy"><h2>青空坂</h2><p>角色与校园设定已完成检查。可以查看导入步骤，了解如何准备开局。</p><div class="metric-row"><span>本地内容库</span><span>含画像与场景</span></div><div class="card-footer">${textLink('查看导入流程', 'library/import')}</div></div></article></div>${note('作品库汇集创作者交付与自己导入的内容。“已发布”是流程样稿中的状态，不代表公共作品市场。', 'green')}<section class="section panel">${panelTitle('选择什么内容，就以什么方式开始')}<div class="table-scroll"><table><thead><tr><th>内容类型</th><th>包含内容</th><th>进入游戏后</th></tr></thead><tbody><tr><td>剧本</td><td>所选线的定稿历史、受众与相关设定</td><td>重建为新剧本，从已有历史续玩</td></tr><tr><td>模组</td><td>世界初始设定、人物与素材说明</td><td>创建新世界，重新配置开局</td></tr><tr><td>开局模板</td><td>模组 + 开场场景、写法与席位建议</td><td>按建议准备，进入新的游戏</td></tr></tbody></table></div></section>`;
    else content = `<div class="grid-3">${[['结构化模组', 'JSON / 含素材 ZIP。检查后载入新世界，不带以前的演出记录。', 'import'], ['剧本记录', '重建已有历史与角色可见范围，创建独立剧本后续玩。后续阶段能力。', 'import-script'], ['规则书与资料', '由创作者解析并批量审阅人物和设定候选，接受后收进目标世界。', 'rulebook']].map(([title, body, id]) => `<article class="panel panel-pad"><h3>${title}</h3><p class="description">${body}</p>${action('查看导入说明', id, 'small', 'import')}</article>`).join('')}</div><section class="section details-grid"><section class="panel">${panelTitle('加载模组 · 示例检查结果')}<div class="panel-pad"><div class="import-box">${icon('import')}<h3>选择模组文件或含素材包</h3><p>入口示意 · 此版本不读取或上传文件</p>${action('选择文件 · 说明', 'import', '', 'import')}</div><div class="section">${sectionHead('待加载内容：雾川镇')}${checklist(['格式可识别，世界设定可读取', '3 位角色，12 条初始设定', '画像与场景素材清单完整', '无旧演出记录，适合重新开局'])}</div><div class="form-actions"><p>这里从检查样稿进入开局准备。</p>${link('查看加载后的开局', 'lobby?source=module', 'primary', 'arrow')}</div></div></section><aside><section class="panel">${panelTitle('导入流程')}${details([['01', '选择内容类型与文件'], ['02', '检查范围、素材与格式'], ['03', '载入新世界或新剧本'], ['04', '配置写法、角色与席位']])}</section>${note('规则书导入需要审阅候选；结构化模组直接还原内容。不要把这两种流程合并。')}</aside></section>`;
    return `${heading('PLAYER / 作品与模组', '找到下一段想进入的故事。', '取用已发布的推演作品，或加载自己的模组；每一次游玩建立独立的进度。', link('加载 / 导入内容', 'library/import', 'primary', 'import'))}${tabs('library', [['collection', '我的内容库'], ['import', '导入中心']], tab)}${content}`;
  }
  function games() {
    return `${heading('PLAYER / 游戏会话', '我的游戏', '从作品或模组创建游戏，安排人类与 Agent 入席，也可以继续已有存档。', link('创建新游戏', 'lobby?source=module', 'primary', 'plus'))}<section class="panel">${panelTitle('继续游玩', tag('会话与存档示例', 'neutral'))}<div class="list-row"><div class="list-main">${avatar('shenyan', '沈砚')}<div><h3>第七声钟响 · 我的第一次开局</h3><p>你扮演沈砚 · 主持人 Agent · 林雾与陆离由 Agent 参与</p><p>来源：雾川镇模组 · 第 1 幕 · 药铺</p></div></div>${link('继续游戏', 'game/chat', 'primary', 'play')}</div><div class="list-row"><div><h3>第七声钟响 · 从第 2 幕续玩</h3><p>来源：已发布剧本 · 保留交付历史 · 等待选择角色席位</p></div>${link('准备席位', 'lobby?source=script', 'small')}</div></section><section class="section grid-2"><article class="panel panel-pad"><div class="eyebrow">NEW GAME / 新的开局</div><h3>使用作品或模组</h3><p class="description">发布的剧本从已有历史续玩；模组重新开始。角色席与主持席都可以由真人或 Agent 占据。</p>${textLink('选择内容', 'library')}</article><article class="panel panel-pad"><div class="eyebrow">SESSION / 进度管理</div><h3>存档、暂停与继续</h3><p class="description">每次游戏保存独立进度与席位。暂停后从这里回来；重新开局建立另一份游戏记录。</p>${action('查看存档说明', 'save', 'small')}</article></section>`;
  }
  function lobby() {
    const fromScript = route.query.get('source') === 'script';
    return `${heading('PLAYER / 开局准备', '把席位留给你，也留给 Agent。', fromScript ? '选用《第七声钟响》交付剧本，重建第 1–2 幕历史后，在新剧本里继续。' : '选用雾川镇模组，从世界初始设定重新开局，不带旧的演出记录。', link('返回作品库', 'library'))}<div class="step-strip">${['选用内容', '写法与开场', '安排席位', '进入剧场'].map((item, index) => `<div class="${index === 2 ? 'current' : ''}"><b>0${index + 1}</b>${item}</div>`).join('')}</div><div class="details-grid"><div><section class="panel">${panelTitle('这次游戏的开场', tag(fromScript ? '续玩已有历史' : '模组重新开局', 'indigo'))}<div class="panel-pad form-grid">${field('内容来源', fromScript ? '第七声钟响 · 剧本 v1.0' : '雾川镇 · 模组 v1.0')}${field('写法', '编剧 / 跑团', '写法影响游戏规则；主题与版式不影响规则。')}${field('开场位置', fromScript ? '从第 2 幕结束后继续；林雾仍未交代铜铃来源。' : '钟楼响起第七声。沈砚来到药铺询问林雾。', '样稿以下均用药铺相遇展示游戏舞台。', true)}</div></section><section class="section panel seat-list">${panelTitle('角色与主持席', action('席位说明', 'invite', 'small', 'users'))}<div class="list-row"><div class="list-main">${icon('stage')}<div><h3>主持人</h3><p>旁白、场景推进；跑团时负责主持与裁定。</p></div></div><span class="control-preview">Agent / 真人</span></div>${chars.map((c, index) => `<div class="list-row"><div class="list-main">${avatar(c.image, c.name)}<div><h3>${c.name}</h3><p>${c.role}</p></div></div><span class="control-preview">${index === 0 ? '你来扮演' : 'Agent'} · 可换真人或空席</span></div>`).join('')}</section></div><aside><section class="panel">${panelTitle('开局摘要')}${details([['你的角色', '沈砚'], ['主持人', 'Agent'], ['其他角色', '2 位 Agent'], ['真人与邀请', '可把角色留作空席'], ['进度', '独立的新游戏'], ['Agent 游玩风格', '探索 / 社交 / 战斗 / 挑战规则'], ['舞台样稿', '聊天 / 稿纸 / 视觉小说']])}</section><div class="section">${link('开始游戏 · 预览', `game/chat?source=${fromScript ? 'script' : 'module'}`, 'primary', 'play')}</div>${note('此按钮进入静态开局样稿。席位安排、Agent 推进、邀请与存档只表达功能，不运行。')}</aside></div>`;
  }
  function chat() {
    return `<div class="chat"><p class="narration">夜雨 · 药铺内<br>沈砚放下油纸伞，望向柜台上的铜铃。</p><div class="chat-line mine"><div><strong>沈砚 · 你</strong><div class="chat-bubble">昨夜的第七声，是谁敲的？</div></div>${avatar('shenyan', '沈砚')}</div><div class="chat-line">${avatar('linwu', '林雾')}<div><strong>林雾 · Agent</strong><div class="chat-bubble">钟楼的事，你应该去问守夜人。</div></div></div><p class="narration">门口传来第二个人的脚步声。</p></div>`;
  }
  function vn() {
    return `<div class="vn"><img class="vn-background" src="assets/mist-town.svg" alt="雾川镇夜雨场景"><div class="vn-title">雾川镇 · 药铺 · 夜雨</div><div class="vn-cast"><img src="assets/shenyan.svg" alt="沈砚立绘"><img src="assets/linwu.svg" alt="林雾立绘"></div><div class="vn-dialogue"><strong>林雾 · Agent</strong><p>“钟楼的事，你应该去问守夜人。”</p><div class="small">同一段演出，以背景、立绘与字幕展示。</div></div></div>`;
  }
  function inputPreview() {
    return `<div class="input-preview"><div class="input-placeholder">说出沈砚想说的话，或描述他想做的事……</div><div class="row between"><div class="row">${action('私下', 'private', 'small')}${action('桌外说话', 'private', 'small')}</div>${action('行动 / 发言', 'turn', 'small primary', 'chat')}</div></div>`;
  }
  function game() {
    const tab = getTab(['chat', 'script', 'vn', 'known'], 'chat');
    const fromScript = route.query.get('source') === 'script';
    const source = `?source=${fromScript ? 'script' : 'module'}`;
    const central = tab === 'chat' ? chat() : tab === 'script' ? paper('player') : tab === 'vn' ? vn() : `<div class="panel-pad"><h3>沈砚目前知道的事</h3><p class="description">钟楼昨夜响了第七声；林雾建议去问守夜人；铜铃出现在药铺柜台。</p>${tag('来自可见的世界设定与发生的事')}<div class="section">${note('未知秘密不会以“还有几条隐藏内容”的方式泄露；此处只列角色已经知道的内容。', 'green')}</div></div>`;
    return `${heading('PLAYER / 剧场', '第七声钟响', '游戏舞台样稿 · 你扮演沈砚 · 所有内容均为预写示例。', link('我的游戏', 'games') + action('存档 / 暂停', 'save', '', 'book'))}<div class="mode-banner"><span>玩家视角 · 你现在是沈砚，只看得见角色所知。</span>${action('视角说明', 'player-access', 'small', 'eye')}</div><div class="context-bar"><div><strong>${fromScript ? '从交付历史续玩' : '来自模组的新开局'}</strong><span> · ${fromScript ? '第 3 幕' : '第 1 幕'} · 药铺的来客</span></div><span>以下页签用于评审舞台样稿，未实现呈现切换。</span></div>${tabs('game', [['chat', '聊天样稿'], ['script', '稿纸样稿'], ['vn', '视觉小说样稿'], ['known', '我所知']], tab, source)}<div class="details-grid"><section class="panel">${central}${tab !== 'known' ? inputPreview() : ''}</section><aside><section class="panel seat-list">${panelTitle('参与席位')}<div class="list-row"><div class="list-main">${icon('stage')}<div><h3>主持人</h3><p>Agent · 推进场景</p></div></div></div>${chars.map(c => `<div class="list-row"><div class="list-main">${avatar(c.image, c.name)}<div><h3>${c.name}</h3><p>${c.control}</p></div></div></div>`).join('')}</section><section class="section panel">${panelTitle('游戏操作')}${checklist(['公屏行动与发言', '私下与桌外说话', '查看我所知', '存档、暂停与继续'])}</section><p class="small">当前版式仅展示内容与功能位置。演出推进、打字、立绘切换、音频与裁定均未实现。</p></aside></div>`;
  }
  function presentation() {
    const tab = getTab(['script', 'chat', 'vn', 'themes'], 'script');
    let content;
    if (tab === 'themes') {
      content = `<div class="grid-3">${[['study', '炉边书房', '深色书桌与浅色稿纸，保留创作桌的安静感。'], ['atlas', '世界手札', '明亮的档案色调，人物、设定与关系更便于阅读。'], ['theatre', '雾中剧场', '深夜舞台色调，让场景与对白具有沉浸氛围。']].map(([id, title, description]) => `<article class="panel panel-pad"><h3>${title}</h3><div class="swatch theme-${id}" aria-label="${title}主题色稿"><div class="mini-rail"><i></i><i></i><i></i><i></i><i></i></div><div class="mini-main"><div class="mini-page"><i></i><i></i><i></i></div></div></div><p class="description">${description}</p>${tag('左侧导航位置相同', 'neutral')}${action('主题说明', 'theme', 'small ghost')}</article>`).join('')}</div><section class="section panel">${panelTitle('外观与阅读偏好 · 配置项示意')}<div class="setting-row"><div><h3>明暗偏好</h3><p>独立于视觉主题选择。</p></div><span class="control-preview">日光 / 深夜 / 跟随系统</span></div><div class="setting-row"><div><h3>阅读偏好</h3><p>字号、行距、正文宽度、是否跟随最新内容。</p></div><span class="control-preview">标准字号 · 疏朗行距</span></div><div class="setting-row"><div><h3>动态与音频</h3><p>减少动态、自动推进与配乐音量等偏好集中在这里。</p></div><span class="control-preview">功能位置示意</span></div></section>${note('三个主题是同一产品的色彩与材质样稿。此版本不应用主题、不保存偏好；导航位置与模块层级保持一致。', 'green')}`;
    } else {
      const meta = {
        script: ['稿纸', '创作与回看', '按幕连续阅读旁白与对白；方向与总结放在稿纸外，便于作者修改下一步条件。', '创作者工作台的默认方案；玩家也可使用稿纸阅读。'],
        chat: ['聊天', '连续参与', '旁白、角色发言与行动按照时间组成公屏；输入区在底部，私下和桌外说话从这里进入。', '适合真人与 Agent 轮流发言、跑团或多人参与。'],
        vn: ['视觉小说', '场景化游玩', '背景提供场景，立绘标识在场角色，字幕承载当前对白；底部仍保留玩家行动入口。', '适合素材充分的故事；动作、字幕推进和音频仅表达为后续能力。'],
      }[tab];
      content = `<div class="details-grid"><section class="panel">${panelTitle(`${meta[0]} · 主舞台样稿`, tag('静态预览', 'neutral'))}${tab === 'script' ? paper('player') : tab === 'chat' ? chat() : vn()}${inputPreview()}</section><aside><section class="panel panel-pad"><div class="eyebrow">${meta[1]}</div><h2>${meta[0]}如何组织内容</h2><p class="description">${meta[2]}</p><p class="description">${meta[3]}</p>${action('呈现方案说明', 'presentation', 'small')}</section><section class="section panel">${panelTitle('三个独立维度')}${details([['写法', '编剧 / 跑团 → 游戏规则'], ['舞台形式', '稿纸 / 聊天 / 视觉小说'], ['主题', '颜色、材质与明暗偏好']])}</section>${note('这里是在浏览不同样稿，不是在切换真实游戏。默认形式与最终选型可继续评审。')}</aside></div><section class="section panel">${panelTitle('所有舞台方案共用的功能位置')}<div class="object-strip"><div><h3>中央 · 演出</h3><p>旁白、对白与发生的事</p></div>${icon('arrow')}<div><h3>底部 · 自己的操作</h3><p>行动、发言、私下、桌外说话</p></div>${icon('arrow')}<div><h3>右侧 · 当前详情</h3><p>席位与角色所知；创作页显示作者工具</p></div></div></section>`;
    }
    return `${heading('PRESENTATION / 呈现与主题', '舞台的形式，可以不同。', '用同一段内容比较三种呈现。写法、舞台形式、主题分别配置；全局导航始终沿用固定布局。')}${tabs('presentation', [['script', '稿纸'], ['chat', '聊天'], ['vn', '视觉小说'], ['themes', '主题与阅读']], tab)}${content}`;
  }
  function settings() {
    const tab = getTab(['profile', 'models', 'policy', 'data'], 'profile');
    let content;
    if (tab === 'profile') content = `<div class="grid-2"><section class="panel">${panelTitle('个人资料')}<div class="setting-row"><div class="list-main"><span class="profile-mark">炉</span><div><h3>称呼与头像</h3><p>自己的身份资料；角色画像在世界素材里管理。</p></div></div>${action('修改说明', 'settings', 'small')}</div><div class="setting-row"><div><h3>语言与地区</h3><p>界面语言、花费显示货币与日期格式。</p></div><span class="control-preview">简体中文 · 人民币</span></div></section><section class="panel">${panelTitle('呈现偏好')}<div class="setting-row"><div><h3>舞台形式</h3><p>稿纸、聊天与视觉小说的形式样稿。</p></div>${link('查看方案', 'presentation', 'small')}</div><div class="setting-row"><div><h3>主题与阅读</h3><p>色彩、明暗、字号、行距与动态偏好。</p></div>${link('查看主题', 'presentation/themes', 'small')}</div></section></div>`;
    if (tab === 'models') content = `<div class="grid-2"><section class="panel">${panelTitle('你的钥匙与服务')}<div class="setting-row"><div><h3>服务提供方</h3><p>添加服务地址与钥匙，验证可用性；敏感内容使用遮蔽显示。</p></div>${action('配置说明', 'settings', 'small')}</div><div class="setting-row"><div><h3>本地模型</h3><p>允许连接本地兼容服务，按实际能力选择。</p></div><span class="control-preview">服务地址 · 占位</span></div></section><section class="panel">${panelTitle('分层用模型')}${details([['角色发言', '按角色或层级选择'], ['旁白与推进', '导演 / GM 所用'], ['总结与整理', '独立任务选择'], ['素材生成', '图像 / 音频路由']])}</section></div><section class="section panel">${panelTitle('素材生成配置')}<div class="setting-row"><div><h3>用哪个来画 / 来配</h3><p>支持的生成服务、默认画风与生成前报价；生成记录归于世界素材库。</p></div>${action('生成配置说明', 'media', 'small')}</div></section>`;
    if (tab === 'policy') content = `<section class="panel">${panelTitle('花费与运行策略 · 配置项示意')}${[['开演先报价', '在创作动作执行前展示预计花费。', '开启 / 关闭'], ['单次与项目预算', '设置单次上限与项目累计预算。', '按项目配置'], ['同时推进的线数', '限制并行推演，达到上限时明确提示。', '运行上限'], ['用量记录', '按世界、剧本、幕与时间查看实际使用。', '查看记录'], ['失败与重试', '服务不可用或生成失败时说明原因，并给出恢复入口。', '状态说明']].map(([title, body, control]) => `<div class="setting-row"><div><h3>${title}</h3><p>${body}</p></div><span class="control-preview">${control}</span></div>`).join('')}</section>`;
    if (tab === 'data') content = `<section class="panel">${panelTitle('本地数据与交换')}${[['保存与备份', '备份世界与剧本记录，检查保存位置。', 'save'], ['加载与导入', '分别处理模组、剧本和规则资料。', 'import'], ['打包交付', '按内容范围生成交换文档与含素材包。', 'package']].map(([title, body, id]) => `<div class="setting-row"><div><h3>${title}</h3><p>${body}</p></div>${action('查看说明', id, 'small')}</div>`).join('')}</section>${note('本原型不读取、写入或清理你的本地数据，也不保存示例游戏。')}`;
    return `${heading('SETTINGS / 全局设置', '资料、服务与偏好，各有归处。', '全局设置集中管理个人资料、服务与花费。写法、席位与幕的配置属于具体推演项目或游戏。')}${tabs('settings', [['profile', '个人与偏好'], ['models', '钥匙与模型'], ['policy', '花费与策略'], ['data', '本地数据']], tab)}${content}`;
  }
  const renderers = { overview, worlds: worldLibrary, world: worldDetail, projects: projectLibrary, project: projectDetail, publish, library, games, lobby, game, presentation, settings };
  function render(focus = false) {
    const [path, search = ''] = location.hash.slice(1).split('?');
    const [page, tab] = path.split('/');
    route = { page: Object.hasOwn(renderers, page) ? page : 'overview', tab, query: new URLSearchParams(search) };
    $('#app').innerHTML = shell(renderers[route.page]());
    document.title = `${routeNames[route.page]} · Fireside 产品原型`;
    if (focus) {
      window.scrollTo(0, 0);
      $('#main-content h1').focus({ preventScroll: true });
    }
  }
  document.addEventListener('click', event => {
    const explanationButton = event.target.closest('[data-explain]');
    if (explanationButton) {
      const content = explanations[explanationButton.dataset.explain];
      if (!content) return;
      $('#dialog-title').textContent = content[0];
      $('#dialog-content').innerHTML = content.slice(1).map(text => `<p>${esc(text)}</p>`).join('');
      $('#explanation').showModal();
    }
    if (event.target.closest('[data-close]')) $('#explanation').close();
    const jump = event.target.closest('.skip-link');
    if (jump) {
      event.preventDefault();
      $('#main-content h1').focus();
    }
  });
  $('#explanation').addEventListener('click', event => {
    if (event.target === $('#explanation')) {
      const box = event.target.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) event.target.close();
    }
  });
  window.addEventListener('hashchange', () => render(true));
  render();
})();
