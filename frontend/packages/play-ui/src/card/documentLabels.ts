// Localized document field labels keyed by attribute or property name.
const labels = new Map(Object.entries({
  Basics: "基本信息", Combat: "战斗", abilities: "六项属性", Proficiencies: "熟练项", Equipment: "装备", Spellcasting: "施法", "Table UI": "角色卡外观",
  Creature: "生物", Feat: "专长", Species: "种族", Class: "职业", inventory: "随身装备", prepared_spells: "已准备法术",
  Text: "正文", Character: "人物", Item: "物件", Weapon: "武器", Armor: "护甲", Spell: "法术",
  skill_modifiers: "技能调整值", expertise: "专精", tool_proficiencies: "工具熟练项", skill_conditions: "技能适用条件",
  spell_level: "法术环阶", casting_time: "施法时间", concentration: "专注", duration: "持续时间",
  effect: "效果", effect_dice: "效果骰", spell_range: "施法距离", uses: "使用次数", save_ability: "豁免属性",
  hp: "生命", level: "等级", ac: "护甲等级", proficiency: "熟练加值", speed: "速度",
  str: "力量", dex: "敏捷", con: "体质", int: "智力", wis: "感知", cha: "魅力",
  damage_dice: "伤害骰", range: "射程", quantity: "数量", mastery: "武器精通",
  damage_type: "伤害类型", attack_ability: "攻击属性", attack_bonus: "攻击加值",
  weapon_category: "武器类别", properties: "武器特性", armor_category: "护甲类别",
  base_ac: "基础护甲等级", max_dex_bonus: "敏捷加值上限", strength_requirement: "力量需求",
  stealth_disadvantage: "隐匿劣势", save_proficiencies: "豁免熟练项", skill_proficiencies: "技能熟练项",
  Background: "背景", Hazard: "危害", max_hp: "生命值上限", hp_dice: "生命骰式", save_modifiers: "豁免调整值",
  creature_type: "生物类别", size: "体型", alignment: "阵营", challenge_rating: "挑战等级", initiative: "先攻",
  senses: "感官", languages: "语言", resistances: "抗性", immunities: "免疫", vulnerabilities: "易伤", gear: "装备",
  movement_speeds: "其他移动速度", movement_options: "条件移动速度", hover: "悬浮", passive_perception: "被动察觉",
  school: "法术学派", classes: "职业列表", components: "施法成分", material: "材料成分", ritual: "仪式",
  athletics: "运动", acrobatics: "体操", sleight_of_hand: "巧手", stealth: "隐匿", arcana: "奥秘", history: "历史",
  investigation: "调查", nature: "自然", religion: "宗教", animal_handling: "驯兽", insight: "洞悉", medicine: "医药",
  perception: "察觉", survival: "求生", deception: "欺瞒", intimidation: "威吓", performance: "表演", persuasion: "游说",
  attack: "攻击方式", projectiles: "基础投射物数量", target_kind: "目标类型", effect_modifier: "效果调整值",
  spell_save_dc: "法术豁免 DC", spell_attack_bonus: "法术攻击加值", spell_slots: "法术位", heroic_inspiration: "英雄激励",
  attacks: "攻击", features: "特性", armor_class: "护甲等级公式", ac_bonus: "护甲等级加值",
  weight: "重量", cost: "价格", ability: "使用属性", utilize: "使用方式", craft: "可制作物品", variants: "变体",
  poison_type: "毒素类型", magic_item_category: "魔法物品类别", rarity: "稀有度",
  requires_attunement: "需要同调", attunement_requirement: "同调条件", feat_category: "专长类别",
  prerequisite: "先决条件", repeatable: "可重复选择", primary_ability: "主要属性", hit_die: "生命骰",
  ability_scores: "可提升属性", feat: "专长", hazard_type: "危害类别与等级", trigger: "触发条件",
} satisfies Record<string, string>));

export function documentLabel(value: string) {
  return labels.get(value) ?? value;
}
