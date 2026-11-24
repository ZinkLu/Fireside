import { MOCK_EQUIPMENT_TYPES, type MockModuleFile, type MockTypeSpec } from "@fireside/mock/moduleFiles";

export type MockSeatRole = "player" | "ai" | "npc" | "gm";

export interface MockCastMember {
  readonly id: string;
  readonly name: string;
  readonly title: string;
  readonly role: MockSeatRole;
  readonly seatIndex: number;
  readonly portrait?: string;
  readonly summary: string;
  readonly hp?: { readonly current: number; readonly max: number };
  readonly status?: string;
}

export interface MockModule {
  readonly id: string;
  readonly title: string;
  readonly series?: string;
  readonly worldTitle: string;
  readonly genre: string;
  readonly ruleSystem: string;
  readonly ruleDie: 6 | 10 | 20;
  readonly themeId: string;
  readonly playersRange: string;
  readonly duration: string;
  readonly version: string;
  readonly tags: readonly string[];
  readonly summary: string;
  readonly fileTree: readonly MockModuleFile[];
  readonly docTypes: readonly MockTypeSpec[];
  readonly backdrop?: string;
  readonly coverPortrait?: string;
  readonly cast: readonly MockCastMember[];
}

export interface MockTableEntry {
  readonly id: string;
  readonly kind: "scene" | "narration" | "speech" | "action" | "roll" | "ooc" | "whisper" | "reveal";
  readonly author_seat_id: string | null;
  readonly text: string;
  readonly visibility: {readonly kind:"scene" | "seats" | "ooc"; readonly group: string | null; readonly seat_ids: readonly string[]};
  readonly detail?: {readonly roll: {readonly actor:string; readonly formula:string; readonly dice:readonly number[]; readonly value:number; readonly target:number; readonly comparator:string}};
}

export interface MockPendingCheck {
  readonly seatName: string;
  readonly reason: string;
  readonly formula: string;
  readonly target: number;
}

export interface MockActiveGame {
  readonly id: string;
  readonly moduleId: string;
  readonly title: string;
  readonly sceneTitle: string;
  readonly status: "active" | "ended";
  readonly updatedLabel: string;
  readonly mySeatName: string;
  readonly mySeatIndex: number;
  readonly gmMode: "ai" | "human";
  readonly turnHint: string;
  readonly lastSpeaker: string;
  readonly lastLine: string;
  readonly eventCount: number;
  readonly goals: readonly { readonly text: string; readonly done: boolean }[];
  readonly pendingCheck?: MockPendingCheck;
}

export interface MockWhisperMessage {
  readonly id: string;
  readonly from: "me" | "gm";
  readonly speaker: string;
  readonly text: string;
  readonly timestamp: string;
}

const pavilionFiles: readonly MockModuleFile[] = [
  {
    id: "opening",
    kind: "file",
    name: "开场·雪夜留灯",
    parent_id: null,
    doc_type: "text",
    body_markdown: "- 时间：腊月十九，戌时，大雪\n- 地点：春风亭",
  },
  { id: "people", kind: "folder", name: "人物", parent_id: null },
  {
    id: "mute-servant",
    kind: "file",
    name: "哑仆",
    parent_id: "people",
    doc_type: "character",
    seat: "npc",
    summary: "春风亭的伙计，用手势和炭画与人交谈。",
    attributes: { level: 1, hp: "10/10", ac: 11 },
    body_markdown: "春风亭的哑巴伙计，胆小却倔强。那夜什么都看见了，拼死护着自己的炭画木板，只信肯护他、把他当人看的人",
  },
  {
    id: "liu-canyang",
    kind: "file",
    name: "柳残阳",
    parent_id: "people",
    doc_type: "character",
    seat: "player",
    summary: "落魄刀客，带着一柄刀柄刻着「活」字的旧刀来到春风亭。",
    attributes: { level: 3, hp: "28/28", ac: 15 },
    body_markdown: "落魄刀客，刀很快，人很穷，话不多但敢扛事。欠沈孤鸿一条命，把债看得比命重，护短且讨厌恃强凌弱",
  },
  {
    id: "yan-shisan",
    kind: "file",
    name: "燕十三",
    parent_id: "people",
    doc_type: "character",
    seat: "npc",
    summary: "人称「一刀」，雪夜里坐在靠窗的位置。",
    attributes: { level: 5, hp: "42/42", ac: 16 },
    body_markdown: "「一刀」。沉默、骄傲、重诺，左手有旧颤。背着凶手骂名却不辩解，但绝不许宵小借沈孤鸿的死发财或伤无辜",
  },
  {
    id: "bai-xiaolou",
    kind: "file",
    name: "白小楼",
    parent_id: "people",
    doc_type: "character",
    seat: "player",
    summary: "年轻剑客，佩着问天剑，今夜来到春风亭。",
    attributes: { level: 3, hp: "24/24", ac: 15 },
    body_markdown: "沈孤鸿的记名弟子，年轻剑客，剑快心热，嘴硬心软。起初咬定燕十三是凶手，但真看到疑点也不瞎盲从，最恨有人在师父死后还往师父身上泼脏水",
  },
  {
    id: "su-wanqing",
    kind: "file",
    name: "苏晚晴",
    parent_id: "people",
    doc_type: "character",
    seat: "player",
    summary: "春风亭的老板娘，左手拨算盘，右眼留意着雪夜里的来客。",
    attributes: { level: 3, hp: "22/22", ac: 15 },
    body_markdown: "春风亭老板娘，表面八面玲珑、算盘打得飞快，实则身手极利落、心思极深。平时息事宁人，但谁敢砸她的店、动她护着的哑仆，她立刻翻脸拔针",
  },
  {
    id: "jin-buhuan",
    kind: "file",
    name: "金不换",
    parent_id: "people",
    doc_type: "character",
    seat: "npc",
    summary: "镇上赌坊的老板，手里总提着礼盒。",
    attributes: { level: 2, hp: "16/16", ac: 13 },
    body_markdown: "赌坊老板，笑面虎，见钱眼开又极度怕死。一面摇着算盘装好人煽动大家杀燕十三，一面急着毁灭酒坛和哑仆的画，生怕天霜教怪罪",
  },
  {
    id: "lady-shuang",
    kind: "file",
    name: "霜夫人",
    parent_id: "people",
    doc_type: "character",
    seat: "npc",
    summary: "沈孤鸿的遗孀，正在寒江剑冢守灵。",
    attributes: { level: 3, hp: "22/22", ac: 14 },
    body_markdown: "沈孤鸿的遗孀，白衣蒙面，冷静决绝，精于医毒与细剑。不哭不诉苦，一面查下毒元凶，一面约燕十三拂晓长亭决一死战",
  },
  { id: "weapons", kind: "folder", name: "武器", parent_id: null },
  {
    id: "old-saber",
    kind: "file",
    name: "旧刀",
    parent_id: "weapons",
    doc_type: "weapon",
    attributes: { weapon_category: "军用近战", attack_ability: "力量", attack_bonus: 0 },
    body_markdown: "沈孤鸿三年前送给 [[柳残阳]] 的雁翎旧刀，刀柄磨得发亮，刻着一个「活」字。双手握持砍劈时威力更足（`1d10` 挥砍）。",
  },
];

const chapelFiles: readonly MockModuleFile[] = [
  {
    id: "opening",
    kind: "file",
    name: "开场·丧钟第一响",
    parent_id: null,
    doc_type: "text",
    body_markdown: "- 时间：暮秋雨夜，戌末\n- 地点：炉火与麦酒酒馆",
  },
  { id: "people", kind: "folder", name: "人物", parent_id: null },
  {
    id: "thorin",
    kind: "file",
    name: "托林",
    parent_id: "people",
    doc_type: "character",
    seat: "player",
    summary: "丘陵矮人战士，总把战斧和盾牌带在身边。",
    attributes: { level: 3, hp: "28/28", ac: 18 },
    body_markdown: "脾气火爆、义气当头的丘陵矮人战士。爱吹牛、爱喝麦酒，把铁匠行当视作半个家人，打起架来永远冲在最前面",
  },
  {
    id: "erin",
    kind: "file",
    name: "艾琳",
    parent_id: "people",
    doc_type: "character",
    seat: "player",
    summary: "携带法术书和拓片的法师。",
    attributes: { level: 3, hp: "20/20", ac: 15 },
    body_markdown: "好奇心爆棚的年轻奥术学者。随身带着旧书拓片和魔杖，平时有点书呆子气，可一旦看见有人滥用死灵法术亵渎古墓，立刻变得犀利果断",
  },
  {
    id: "lyra",
    kind: "file",
    name: "莱拉",
    parent_id: "people",
    doc_type: "character",
    seat: "player",
    summary: "腰佩刺剑的游荡者，动作敏捷。",
    attributes: { level: 3, hp: "24/24", ac: 15 },
    body_markdown: "嘴毒心热、手脚麻利的半精灵游荡者。见宝眼开、擅长开锁拆陷阱和暗中背刺，嘴上说只为了钱，真见人落难绝不丢下队友",
  },
  { id: "spells", kind: "folder", name: "法术", parent_id: null },
  {
    id: "shield",
    kind: "file",
    name: "护盾术",
    parent_id: "spells",
    doc_type: "spell",
    attributes: { spell_level: "1环", casting_time: "1 反应（被攻击命中或成为魔法飞弹目标时）", spell_range: "自身" },
    body_markdown: "瞬间撑起透明力场屏障，直到你下回合开始前 **AC +5**（[[艾琳]] AC 从 15 暴涨至 **20**，包括抵挡触发本次反应的攻击！），并完全免疫魔法飞弹。消耗 1 个 1 环法术位。",
  },
  { id: "armor", kind: "folder", name: "护甲", parent_id: null },
  {
    id: "chain-mail-and-shield",
    kind: "file",
    name: "链甲与盾牌",
    parent_id: "armor",
    doc_type: "armor",
    attributes: { armor_category: "重甲", base_ac: 18, max_dex_bonus: 0 },
    body_markdown: "[[托林]] 穿戴的矮人链甲（AC 16）配包铁圆盾（AC +2），总护甲等级高达 **18**；缺点是走动哗啦作响，隐匿检定带劣势。",
  },
];

function previewCast(files: readonly MockModuleFile[]): MockCastMember[] {
  const seated = files.filter(file => file.seat);
  const ordered = [...seated.filter(file => file.seat === "player"), ...seated.filter(file => file.seat === "npc")];
  return ordered.map((file, index) => ({
    id: file.id,
    name: file.name,
    title: file.seat === "npc" ? "独立 NPC" : "玩家人物",
    role: file.seat === "npc" ? "npc" : "player",
    seatIndex: index + 1,
    summary: file.summary ?? "",
  }));
}

// Page mockups draw their reference material and seats from one bundled module tree.
export const MOCK_MODULES: readonly MockModule[] = [
  {
    id: "spring-pavilion",
    title: "春风亭·雪夜刀",
    worldTitle: "春风镇",
    genre: "武侠悬疑",
    ruleSystem: "D&D 5E SRD 5.2.1",
    ruleDie: 20,
    themeId: "spring-pavilion",
    playersRange: "1–3 位玩家",
    duration: "单幕冒险",
    version: "示例",
    tags: ["武侠", "调查"],
    summary: "大雪封镇，三日前遇害的沈孤鸿留下了一间从内闩死的密室。今夜，「一刀」燕十三带着空鞘来到春风亭。",
    docTypes: MOCK_EQUIPMENT_TYPES,
    fileTree: pavilionFiles,
    cast: previewCast(pavilionFiles),
  },
  {
    id: "sunken-belfry",
    title: "沉钟礼拜堂",
    worldTitle: "石桥镇",
    genre: "地城冒险",
    ruleSystem: "D&D 5E SRD 5.2.1",
    ruleDie: 20,
    themeId: "fireside",
    playersRange: "1–3 位玩家",
    duration: "单幕冒险",
    version: "示例",
    tags: ["奇幻", "探索"],
    summary: "暴雨冲开了旧礼拜堂的地下墓室。青铜丧钟响起时，铁匠老巴伦闯进酒馆，悬赏寻找失踪的学徒。",
    docTypes: MOCK_EQUIPMENT_TYPES,
    fileTree: chapelFiles,
    cast: previewCast(chapelFiles),
  },
];

export const MOCK_ACTIVE_GAMES: readonly MockActiveGame[] = [
  {
    id: "snow-evening", moduleId: "spring-pavilion", title: "雪夜留灯", sceneTitle: "春风亭大堂",
    status: "active", updatedLabel: "刚刚", mySeatName: "柳残阳", mySeatIndex: 1, gmMode: "ai",
    turnHint: "轮到你行动", lastSpeaker: "GM", lastLine: "通往后院的门开了。", eventCount: 3,
    goals: [{ text: "看看哑仆护着的木板", done: false }],
  },
  {
    id: "first-bell", moduleId: "sunken-belfry", title: "丧钟第一响", sceneTitle: "石桥镇",
    status: "active", updatedLabel: "昨天", mySeatName: "托林", mySeatIndex: 1, gmMode: "human",
    turnHint: "等待 GM", lastSpeaker: "GM", lastLine: "铁匠推开了酒馆的门。", eventCount: 3,
    goals: [{ text: "找到失踪的学徒", done: false }],
  },
];

const scene = {kind:"scene", group:"main", seat_ids:[]} as const;
export const MOCK_TABLE_FEEDS: Readonly<Record<string, readonly MockTableEntry[]>> = {
  "spring-pavilion": [
    {id:"snow-1", kind:"scene", text:"春风亭大堂", author_seat_id:"gm", visibility:scene},
    {id:"snow-2", kind:"narration", text:"窗外又起风了。有人用肩膀撞开通往后院的门。", author_seat_id:"gm", visibility:scene},
    {id:"snow-3", kind:"roll", text:"察看木板", author_seat_id:"gm", visibility:scene,
      detail:{roll:{actor:"柳残阳", formula:"1d20+2", dice:[12], value:14, comparator:">=", target:13}}},
  ],
  "sunken-belfry": [
    {id:"bell-1", kind:"scene", text:"石桥镇", author_seat_id:"gm", visibility:scene},
    {id:"bell-2", kind:"narration", text:"钟声从地底传来。老巴伦的靴底沾满了泥。", author_seat_id:"gm", visibility:scene},
    {id:"bell-3", kind:"roll", text:"辨认钟声", author_seat_id:"gm", visibility:scene,
      detail:{roll:{actor:"托林", formula:"1d20+1", dice:[9], value:10, comparator:">=", target:12}}},
  ],
};
export const MOCK_NEXT_BEATS: Readonly<Record<string, readonly Omit<MockTableEntry, "id">[]>> = {
  "spring-pavilion": [{kind:"narration", author_seat_id:"gm", visibility:scene, text:"哑仆把木板推到灯下，指了指缺失的半边。"}],
  "sunken-belfry": [{kind:"narration", author_seat_id:"gm", visibility:scene, text:"老巴伦在桌面画出礼拜堂的位置。"}],
};
