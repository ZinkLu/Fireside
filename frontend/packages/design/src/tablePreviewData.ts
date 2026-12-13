import { rollVerdictOf, type RollComparator, type StateValue } from "@fireside/play-ui";

export type PreviewRole = "player" | "gm" | "spectator";

export type PreviewScenario =
  | "idle"
  | "myTurn"
  | "reading"
  | "typing"
  | "roll"
  | "drafting"
  | "waiting"
  | "paused"
  | "error"
  | "ended";

export interface MockSeat {
  id: string;
  name: string;
  initial: string;
  role: "gm" | "player" | "npc";
  roleLabel: string;
  seatColor?: string;
  occupantKind: "ai" | "human";
  occupantLabel: string;
  present: boolean;
  summary: string;
  states: { key: string; value: string }[];
  body: string[];
  clues: { id: string; title: string; text: string; isNew?: boolean }[];
}

export interface MockRoll {
  actor: string;
  reason: string;
  formula: string;
  dice: number[];
  value: number;
  target: number | null;
  comparator: ">=" | "<=" | ">" | "<";
  success: boolean | null;
  secret: boolean;
  outcome: "crit-success" | "crit-fail" | "success" | "fail" | "neutral";
  verdictLabel: string | null;
}

export interface MockStoryItem {
  id: string;
  kind: "scene" | "narration" | "speech" | "action" | "roll" | "state" | "calc" | "cue";
  seatId?: string;
  speaker?: string;
  text: string;
  meta?: string;
  isOwn?: boolean;
  roll?: MockRoll;
  stateOwner?: string;
  stateFrom?: StateValue;
  stateTo?: StateValue;
  stateKey?: string;
  privateHint?: string;
  calcReason?: string;
  calcCode?: string;
  calcResult?: StateValue;
  gmOnly?: boolean;
  liveCheck?: boolean;
}

export interface MockWhisper {
  id: string;
  seatId: string;
  fromGm: boolean;
  revealTitle?: string;
  text: string;
}

export interface MockOoc {
  id: string;
  author: string;
  text: string;
}

export interface MockBookEntry {
  id: string;
  path: string;
  docType: string;
  summary: string;
  facts: { key: string; value: string }[];
  body: string;
}

export const MOCK_SEATS: readonly MockSeat[] = [
  {
    id: "gm",
    name: "GM",
    initial: "GM",
    role: "gm",
    roleLabel: "讲述与裁定",
    occupantKind: "ai",
    occupantLabel: "AI 主持",
    present: true,
    summary: "负责推进雪夜春风亭的局势流转、演绎各方人物并裁定检定。",
    states: [],
    body: [],
    clues: [],
  },
  {
    id: "bai",
    name: "白小楼",
    initial: "白",
    role: "player",
    roleLabel: "玩家",
    seatColor: "var(--seat-1)",
    occupantKind: "human",
    occupantLabel: "你",
    present: true,
    summary: "落魄刀客，为查明三年前寒江旧案而踏入风雪春风亭，衣袖下藏着半页残谱。",
    states: [
      { key: "体力", value: "24 / 28" },
      { key: "护甲", value: "15" },
      { key: "状态", value: "警觉" },
    ],
    body: [
      "白小楼生于江南，曾为名门护院，后因寒江剑冢一夜大火流落北境。",
      "随身佩一柄卷刃旧刀，对细微风声与足迹尤为敏锐。今夜入亭，意在试探燕十三袖中是否真藏着当年失窃的铭文。",
    ],
    clues: [
      { id: "c1", title: "窗台无雪", text: "后院西窗外的积雪平整却独缺一掌宽的痕，像是刚被人以袖风拂净。", isNew: true },
      { id: "c2", title: "旧刀缺口", text: "燕十三腰间剑鞘尾端沾有青苔，与寒江渡口石阶上的藓色完全一致。" },
    ],
  },
  {
    id: "liu",
    name: "柳残阳",
    initial: "柳",
    role: "player",
    roleLabel: "玩家",
    seatColor: "var(--seat-2)",
    occupantKind: "ai",
    occupantLabel: "AI 扮演",
    present: true,
    summary: "笑面游侠，善观气色与言辞破绽，表面为避雪投宿，实则受人之托寻一封密信。",
    states: [
      { key: "体力", value: "22 / 22" },
      { key: "护甲", value: "14" },
    ],
    body: [
      "柳残阳常年混迹酒肆茶寮，三言两语便能套出旁人心事。",
      "腰间折扇暗藏机括，非到万不得已绝不轻启。",
    ],
    clues: [
      { id: "c3", title: "酒壶余温", text: "掌柜递来的暖酒壶底仍烫，说明后灶不到一刻前刚添过炭。" },
    ],
  },
  {
    id: "su",
    name: "苏晚晴",
    initial: "苏",
    role: "player",
    roleLabel: "玩家",
    seatColor: "var(--seat-3)",
    occupantKind: "ai",
    occupantLabel: "AI 扮演",
    present: true,
    summary: "药庐传人，通晓奇毒与脉理，能从茶烟里辨出极微弱的草药异味。",
    states: [
      { key: "体力", value: "19 / 19" },
      { key: "护甲", value: "13" },
    ],
    body: [
      "苏晚晴随身携一只乌木小药匣，惯常低眉饮茶，却把席间每个人的神色尽收眼底。",
    ],
    clues: [
      { id: "c4", title: "残茶苦杏味", text: "炭炉旁那盏凉茶里掺了极少量的三日断魂散引子，尚不足以致命，却会令人手腕发沉。" },
    ],
  },
  {
    id: "yan",
    name: "燕十三",
    initial: "燕",
    role: "npc",
    roleLabel: "NPC",
    seatColor: "var(--seat-4)",
    occupantKind: "ai",
    occupantLabel: "AI 扮演",
    present: true,
    summary: "独坐亭角的冷面剑客，斗笠压得很低，自始至终未曾解下披风。",
    states: [
      { key: "戒备", value: "高" },
    ],
    body: [
      "今夜特意早来半个时辰，只为在雪停前确认来客究竟是谁派来的。",
    ],
    clues: [],
  },
  {
    id: "shuang",
    name: "霜夫人",
    initial: "霜",
    role: "npc",
    roleLabel: "NPC",
    seatColor: "var(--seat-6)",
    occupantKind: "ai",
    occupantLabel: "AI 扮演",
    present: false,
    summary: "尚未现身的幕后主事，此刻正立于亭外松林暗处观望。",
    states: [
      { key: "位置", value: "松林暗处" },
    ],
    body: [
      "若亭中动起兵刃，她会趁乱取走后院石井下的铁匣。",
    ],
    clues: [],
  },
];

export const MOCK_STORY_ITEMS: readonly MockStoryItem[] = [
  {
    id: "evt_scene_1",
    kind: "scene",
    text: "第一幕 · 春风亭外",
    meta: "大雪初落 · 亥时",
  },
  {
    id: "evt_n1",
    kind: "narration",
    text: "朔风卷着碎雪扑过檐角，亭中那盏**防风琉璃灯**被吹得微微摇晃。炭盆里松木噼啪一声炸开几点火星，照亮了石桌旁*四张神色各异的脸*。",
  },
  {
    id: "evt_s1",
    kind: "speech",
    seatId: "bai",
    speaker: "白小楼",
    text: "这雪下得太急，阁下斗笠上的霜却**早化了**——看来进亭已有一阵。",
  },
  {
    id: "evt_a1",
    kind: "action",
    seatId: "bai",
    speaker: "白小楼",
    text: "指腹无声抵住*刀镡*，目光却落向亭外未曾被踩乱的半尺雪地。",
  },
  {
    id: "evt_r1",
    kind: "roll",
    seatId: "bai",
    text: "",
    roll: {
      actor: "白小楼",
      reason: "听雪辨步",
      formula: "1d20+4",
      dice: [14],
      value: 18,
      target: 14,
      comparator: ">=",
      success: true,
      secret: false,
      outcome: "success",
      verdictLabel: "成功",
    },
  },
  {
    id: "evt_n2",
    kind: "narration",
    text: "风声间隙里，你清晰听见亭后石阶传来一声极轻的积雪坍落——那绝不是风吹的，后院墙根下还站着第五个人。",
  },
  {
    id: "evt_state_init",
    kind: "state",
    seatId: "bai",
    privateHint: "仅 白小楼 与 GM 可见",
    stateOwner: "白小楼",
    stateKey: "状态",
    stateFrom: null,
    stateTo: "警觉",
    text: "白小楼的状态 = 警觉",
  },
  {
    id: "evt_r2",
    kind: "roll",
    seatId: "liu",
    text: "",
    roll: {
      actor: "柳残阳",
      reason: "暗中察看燕十三腰间剑穗",
      formula: "1d20+2",
      dice: [7],
      value: 9,
      target: 13,
      comparator: ">=",
      success: false,
      secret: false,
      outcome: "fail",
      verdictLabel: "失败",
    },
  },
  {
    id: "evt_s2",
    kind: "speech",
    seatId: "yan",
    speaker: "燕十三",
    text: "柳兄若想看我这柄剑，大可走近两步，不必隔着炭火眯眼。",
  },
  {
    id: "evt_scene_2",
    kind: "scene",
    text: "第二幕 · 亭中对坐",
    meta: "子时三刻",
  },
  {
    id: "evt_r3",
    kind: "roll",
    seatId: "su",
    text: "",
    roll: {
      actor: "苏晚晴",
      reason: "闻茶辨毒",
      formula: "1d20+3",
      dice: [20],
      value: 23,
      target: 15,
      comparator: ">=",
      success: true,
      secret: false,
      outcome: "crit-success",
      verdictLabel: "大成功",
    },
  },
  {
    id: "evt_s3",
    kind: "speech",
    seatId: "su",
    speaker: "苏晚晴",
    text: "别动那壶凉茶。*苦杏气*藏在松烟底下，是**三日断魂散**的引子。",
  },
  {
    id: "evt_state_1",
    kind: "state",
    seatId: "bai",
    privateHint: "仅 白小楼 与 GM 可见",
    stateOwner: "白小楼",
    stateKey: "体力",
    stateFrom: 28,
    stateTo: 24,
    text: "白小楼的体力 28 → 24",
  },
  {
    id: "evt_state_up",
    kind: "state",
    stateKey: "亭内炭火",
    stateFrom: 1,
    stateTo: 2,
    text: "亭内炭火 1 → 2",
  },
  {
    id: "evt_state_clear",
    kind: "state",
    seatId: "bai",
    privateHint: "仅 白小楼 与 GM 可见",
    stateOwner: "白小楼",
    stateKey: "寒意",
    stateFrom: "刺骨",
    stateTo: null,
    text: "白小楼的寒意 刺骨 → 已清除",
  },
  {
    id: "evt_r4_damage",
    kind: "roll",
    seatId: "bai",
    text: "",
    roll: {
      actor: "白小楼",
      reason: "挥刀格开冷箭（伤害）",
      formula: "2d8+3",
      dice: [6, 5],
      value: 14,
      target: null,
      comparator: ">=",
      success: null,
      secret: false,
      outcome: "neutral",
      verdictLabel: null,
    },
  },
  {
    id: "evt_r4",
    kind: "roll",
    seatId: "yan",
    text: "",
    roll: {
      actor: "燕十三",
      reason: "压制旧伤",
      formula: "1d20+1",
      dice: [1],
      value: 2,
      target: 12,
      comparator: ">=",
      success: false,
      secret: false,
      outcome: "crit-fail",
      verdictLabel: "大失败",
    },
  },
  {
    id: "evt_calc_gm",
    kind: "calc",
    seatId: "gm",
    gmOnly: true,
    calcReason: "风雪夜潜行接近修正",
    calcCode: "base = 15\nsnow_cover = 5\n{'result': base + snow_cover}",
    calcResult: { result: 20 },
    text: "20",
  },
  {
    id: "evt_r5_secret",
    kind: "roll",
    seatId: "gm",
    gmOnly: true,
    text: "GM 在帷幕后掷了骰。",
    roll: {
      actor: "霜夫人",
      reason: "松林潜行逼近后院",
      formula: "1d20+5",
      dice: [15],
      value: 20,
      target: 16,
      comparator: ">=",
      success: true,
      secret: true,
      outcome: "success",
      verdictLabel: "成功",
    },
  },
];

export const MOCK_WHISPERS: readonly MockWhisper[] = [
  { id: "w1", seatId: "bai", fromGm: false, text: "我能趁燕十三低头拨炭时，先看一眼后院门闩是不是从里面插着的吗？" },
  { id: "w2", seatId: "bai", fromGm: true, revealTitle: "窗台无雪", text: "门闩确实从里面插着，但西窗台上的雪被一掌拂净了，有人从窗翻出过。" },
  { id: "w3", seatId: "su", fromGm: false, text: "药匣里还剩两枚解毒丸，我先不动声色扣在袖中。" },
  { id: "w4", seatId: "su", fromGm: true, text: "好，你扣妥了药丸，旁人并未察觉。" },
];

export const MOCK_OOC: readonly MockOoc[] = [
  { id: "o1", author: "白小楼", text: "刚那把苏大夫直接扔出大成功也太帅了！" },
  { id: "o2", author: "GM", text: "哈哈，正好把下毒伏笔提前揭开一层，接下来节奏会更快。" },
];

export const MOCK_BOOK_ENTRIES: readonly MockBookEntry[] = [
  {
    id: "b1",
    path: "场景 / 春风亭",
    docType: "场景",
    summary: "城外三里孤亭，雪夜各方人马汇合之处，西侧通往后院石井。",
    facts: [
      { key: "光照", value: "微弱灯火" },
      { key: "出口", value: "官道 / 后院月亮门" },
    ],
    body: "亭下炭火可取暖，西窗外积雪较浅。若角色察觉检定达到 14，可听见后院松林脚步声。",
  },
  {
    id: "b2",
    path: "人物 / 燕十三",
    docType: "人物",
    summary: "三年前寒江旧案唯一幸存的见证者，心怀戒备却并非真凶。",
    facts: [
      { key: "护甲等级", value: "16" },
      { key: "生命值", value: "38" },
      { key: "先攻", value: "+3" },
    ],
    body: "若白小楼主动亮出半页残谱，燕十三的态度会由戒备转为试探合作。",
  },
  {
    id: "b3",
    path: "物件 / 寒江剑谱",
    docType: "物件",
    summary: "失传已久的残卷，藏于后院石井暗格的铁匣之中。",
    facts: [
      { key: "所在", value: "后院石井第三块青砖下" },
    ],
    body: "铁匣覆有薄蜡防潮，开启需敏捷检定（门槛 13）或对应铜匙。",
  },
];

export const MOCK_DEMO_ROUNDS: readonly (readonly Omit<MockStoryItem, "id">[])[] = [
  [
    {
      kind: "narration",
      seatId: "gm",
      text: "松林深处忽然掠起几只寒鸦，扑棱棱撞落满枝积雪，亭外官道尽头隐约浮出一盏**晃动的灯笼**。\n\n> 亭檐下风声一顿，后院月亮门的门环像是被人*试探着*轻轻按住。",
    },
    {
      kind: "speech",
      seatId: "liu",
      speaker: "柳残阳",
      text: "诸位听见没？那可不是风吹的——有人正贴着**后院西墙**挪步呢。",
    },
    {
      kind: "action",
      seatId: "liu",
      speaker: "柳残阳",
      text: "合起折扇轻敲掌心，笑意未褪，眼神却已锁住西窗纸影。",
    },
    {
      kind: "speech",
      seatId: "su",
      speaker: "苏晚晴",
      text: "先别急着拔刀。若来人是冲着*枯井铁匣*去的，我们放他进院反而好拿人。",
    },
    {
      kind: "action",
      seatId: "su",
      speaker: "苏晚晴",
      text: "指尖从乌木药匣里拈出两枚银针，顺势藏入袖口。",
    },
  ],
  [
    {
      kind: "narration",
      seatId: "gm",
      text: "炭盆里的余烬轻轻一塌，火光映得石桌微红。燕十三终于抬起眼，从披风下缓缓推过一枚刻着`断剑`纹样的**青铜牌**。",
    },
    {
      kind: "speech",
      seatId: "yan",
      speaker: "燕十三",
      text: "三年前寒江剑冢失火那夜，我在渡口捡到的就是这东西——*白兄*，你袖里那半页残谱，敢不敢摆出来对一对？",
    },
    {
      kind: "action",
      seatId: "yan",
      speaker: "燕十三",
      text: "按住青铜牌向前推了半寸，斗笠阴影下目光如刃。",
    },
  ],
];

/** The backstage Director's brief: four fixed sections, written only by the Director. */
export const MOCK_DIRECTOR_BRIEF = "## Now\n残茶下毒，亭中互相猜疑。\n\n## Cast and knowledge\n霜夫人知道石井的暗道；燕十三见过三年前的火场。\n\n## Threads\n若玩家分头去后院，霜夫人趁乱潜向石井。\n\n## Cues\n雪停前让燕十三吐露真实的纵火者。";

export type PreviewRollFormula = "1d20+4" | "1d4+2" | "1d8+2" | "1d12+3" | "2d6+2" | "1d100" | "1d7+1" | "1d20+1d4";

export interface PreviewRollPreset {
  readonly value: PreviewRollFormula;
  readonly label: string;
  readonly shortLabel: string;
  readonly actor: string;
  readonly reason: string;
  readonly target: number | null;
  readonly comparator: RollComparator;
  readonly sample: () => MockRoll;
}

function sampleRollPreset(options: {
  readonly actor: string;
  readonly reason: string;
  readonly formula: PreviewRollFormula;
  readonly diceSides: readonly number[];
  readonly bonus: number;
  readonly target: number | null;
  readonly comparator: RollComparator;
}): MockRoll {
  const dice = options.diceSides.map((sides) => Math.floor(Math.random() * sides) + 1);
  const value = dice.reduce((sum, n) => sum + n, 0) + options.bonus;

  const success = options.target === null
    ? null
    : options.comparator === "<="
      ? value <= options.target
      : options.comparator === "<"
        ? value < options.target
        : options.comparator === ">"
          ? value > options.target
          : value >= options.target;

  const verdict = rollVerdictOf({ formula: options.formula, dice, success });

  return {
    actor: options.actor,
    reason: options.reason,
    formula: options.formula,
    dice,
    value,
    target: options.target,
    comparator: options.comparator,
    success,
    secret: false,
    outcome: verdict.outcome,
    verdictLabel: verdict.label,
  };
}

export const PREVIEW_ROLL_PRESETS: readonly PreviewRollPreset[] = [
  {
    value: "1d20+4",
    label: "1d20+4",
    shortLabel: "1d20+4",
    actor: "白小楼",
    reason: "察看后院门闩",
    target: 13,
    comparator: ">=",
    sample: () => sampleRollPreset({ actor: "白小楼", reason: "察看后院门闩", formula: "1d20+4", diceSides: [20], bonus: 4, target: 13, comparator: ">=" }),
  },
  {
    value: "1d4+2",
    label: "1d4+2",
    shortLabel: "1d4+2",
    actor: "白小楼",
    reason: "匕首点刺",
    target: null,
    comparator: ">=",
    sample: () => sampleRollPreset({ actor: "白小楼", reason: "匕首点刺", formula: "1d4+2", diceSides: [4], bonus: 2, target: null, comparator: ">=" }),
  },
  {
    value: "1d8+2",
    label: "1d8+2",
    shortLabel: "1d8+2",
    actor: "白小楼",
    reason: "横刀格挡",
    target: 7,
    comparator: ">=",
    sample: () => sampleRollPreset({ actor: "白小楼", reason: "横刀格挡", formula: "1d8+2", diceSides: [8], bonus: 2, target: 7, comparator: ">=" }),
  },
  {
    value: "1d12+3",
    label: "1d12+3",
    shortLabel: "1d12+3",
    actor: "燕十三",
    reason: "重器破门",
    target: 10,
    comparator: ">=",
    sample: () => sampleRollPreset({ actor: "燕十三", reason: "重器破门", formula: "1d12+3", diceSides: [12], bonus: 3, target: 10, comparator: ">=" }),
  },
  {
    value: "2d6+2",
    label: "2d6+2",
    shortLabel: "2d6+2",
    actor: "白小楼",
    reason: "连掷双骰",
    target: 10,
    comparator: ">=",
    sample: () => sampleRollPreset({ actor: "白小楼", reason: "连掷双骰", formula: "2d6+2", diceSides: [6, 6], bonus: 2, target: 10, comparator: ">=" }),
  },
  {
    value: "1d100",
    label: "1d100 百分骰",
    shortLabel: "1d100",
    actor: "苏晚晴",
    reason: "暗中察觉异响",
    target: 65,
    comparator: "<=",
    sample: () => sampleRollPreset({ actor: "苏晚晴", reason: "暗中察觉异响", formula: "1d100", diceSides: [100], bonus: 0, target: 65, comparator: "<=" }),
  },
  {
    value: "1d7+1",
    label: "1d7+1 非标筹码",
    shortLabel: "1d7+1 非标",
    actor: "白小楼",
    reason: "七星签卜吉凶",
    target: 5,
    comparator: ">=",
    sample: () => sampleRollPreset({ actor: "白小楼", reason: "七星签卜吉凶", formula: "1d7+1", diceSides: [7], bonus: 1, target: 5, comparator: ">=" }),
  },
  {
    value: "1d20+1d4",
    label: "1d20+1d4 混骰",
    shortLabel: "1d20+1d4",
    actor: "白小楼",
    reason: "祝福加持检定",
    target: 15,
    comparator: ">=",
    sample: () => sampleRollPreset({ actor: "白小楼", reason: "祝福加持检定", formula: "1d20+1d4", diceSides: [20, 4], bonus: 0, target: 15, comparator: ">=" }),
  },
];
