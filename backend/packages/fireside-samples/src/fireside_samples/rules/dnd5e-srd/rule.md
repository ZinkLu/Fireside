---
system: dnd5e_srd
title: D&D SRD 5.2.1
doc_types:
- key: character
  label: Character
  icon: user
  properties:
  - key: level
    kind: number
    group: Basics
  - key: hp
    kind: number
    group: Combat
    hint: Current Hit Points
  - key: max_hp
    kind: number
    group: Combat
  - key: ac
    kind: number
    group: Combat
  - key: proficiency
    kind: number
    group: Combat
  - key: speed
    kind: number
    group: Combat
  - key: str
    kind: number
    group: abilities
  - key: dex
    kind: number
    group: abilities
  - key: con
    kind: number
    group: abilities
  - key: int
    kind: number
    group: abilities
  - key: wis
    kind: number
    group: abilities
  - key: cha
    kind: number
    group: abilities
  - key: save_proficiencies
    kind: list
    group: Proficiencies
  - key: skill_proficiencies
    kind: list
    group: Proficiencies
  - key: expertise
    kind: list
    group: Proficiencies
  - key: tool_proficiencies
    kind: list
    group: Proficiencies
  - key: inventory
    kind: list
    group: Equipment
  - key: prepared_spells
    kind: list
    group: Spellcasting
  - key: skill_modifiers
    kind: object
    group: Proficiencies
    hint: Final check totals keyed by skill, including proficiency and expertise
  - key: save_modifiers
    kind: object
    group: Proficiencies
  - key: creature_type
    kind: text
    group: Basics
  - key: initiative
    kind: number
    group: Combat
  - key: heroic_inspiration
    kind: boolean
    group: Combat
  - key: features
    kind: text
    group: Combat
  - key: attacks
    kind: text
    group: Combat
  - key: skill_conditions
    kind: text
    group: Proficiencies
  - key: spell_save_dc
    kind: number
    group: Spellcasting
  - key: spell_attack_bonus
    kind: number
    group: Spellcasting
  - key: spell_slots
    kind: object
    group: Spellcasting
    hint: Spell level mapped to remaining and maximum slots
  - key: vulnerabilities
    kind: text
    group: Combat
- key: weapon
  label: Weapon
  icon: target
  properties:
  - key: weapon_category
    kind: text
    group: Combat
  - key: attack_ability
    kind: text
    group: Combat
  - key: attack_bonus
    kind: number
    group: Combat
    hint: Bonus granted by this weapon, applied to the wielder’s attack roll
  - key: damage_dice
    kind: text
    group: Combat
    hint: Base damage roll or fixed damage, before wielder modifiers
  - key: damage_type
    kind: text
    group: Combat
  - key: range
    kind: text
    group: Combat
    hint: Normal / long range in feet for ranged and thrown attacks
  - key: mastery
    kind: text
    group: Combat
  - key: properties
    kind: list
    group: Combat
  - key: weight
    kind: text
    group: Equipment
  - key: cost
    kind: text
    group: Equipment
- key: armor
  label: Armor
  icon: lock
  properties:
  - key: armor_category
    kind: text
    group: Combat
  - key: base_ac
    kind: number
    group: Combat
  - key: max_dex_bonus
    kind: number
    group: Combat
  - key: strength_requirement
    kind: number
    group: Combat
  - key: stealth_disadvantage
    kind: boolean
    group: Combat
  - key: armor_class
    kind: text
    group: Combat
    hint: AC formula printed in the armor table
  - key: ac_bonus
    kind: number
    group: Combat
    hint: Additive bonus from a shield
  - key: weight
    kind: text
    group: Equipment
  - key: cost
    kind: text
    group: Equipment
- key: spell
  label: Spell
  icon: spark
  properties:
  - key: spell_level
    kind: number
    group: Details
    hint: 0 for a cantrip, 1–9 for a leveled spell
  - key: casting_time
    kind: text
    group: Details
  - key: spell_range
    kind: text
    group: Details
  - key: duration
    kind: text
    group: Details
  - key: concentration
    kind: boolean
    group: Details
  - key: effect_dice
    kind: text
    group: Resolution
    hint: Base effect per hit or target as specified in the spell text
  - key: save_ability
    kind: text
    group: Resolution
  - key: school
    kind: text
    group: Details
  - key: classes
    kind: list
    group: Details
  - key: components
    kind: list
    group: Details
  - key: material
    kind: text
    group: Details
  - key: ritual
    kind: boolean
    group: Details
  - key: attack
    kind: text
    group: Resolution
  - key: projectiles
    kind: number
    group: Resolution
    hint: Number at the base spell level
  - key: target_kind
    kind: text
    group: Resolution
  - key: effect_modifier
    kind: text
    group: Resolution
  - key: effect
    kind: text
    group: Resolution
    hint: Base effect text with the conditions for applying its roll
  - key: damage_type
    kind: text
    group: Resolution
- key: item
  label: Item
  icon: box
  properties:
  - key: quantity
    kind: number
    group: Resolution
    hint: Number carried in this instance
  - key: uses
    kind: number
    group: Resolution
    hint: Uses remaining in this instance
  - key: effect
    kind: text
    group: Resolution
  - key: cost
    kind: text
    group: Details
  - key: weight
    kind: text
    group: Details
  - key: ability
    kind: text
    group: Details
  - key: utilize
    kind: text
    group: Details
  - key: craft
    kind: text
    group: Details
  - key: variants
    kind: text
    group: Details
  - key: poison_type
    kind: text
    group: Details
  - key: magic_item_category
    kind: text
    group: Magic
  - key: rarity
    kind: text
    group: Magic
  - key: requires_attunement
    kind: boolean
    group: Magic
  - key: attunement_requirement
    kind: text
    group: Magic
  - key: damage_type
    kind: text
    group: Resolution
  - key: effect_dice
    kind: text
    group: Resolution
  - key: save_ability
    kind: text
    group: Resolution
- key: creature
  label: Creature
  properties:
  - key: str
    kind: number
    group: abilities
  - key: dex
    kind: number
    group: abilities
  - key: con
    kind: number
    group: abilities
  - key: int
    kind: number
    group: abilities
  - key: wis
    kind: number
    group: abilities
  - key: cha
    kind: number
    group: abilities
  - key: skill_modifiers
    kind: object
    group: Proficiencies
  - key: save_modifiers
    kind: object
    group: Proficiencies
  - key: size
    kind: text
    group: Details
  - key: creature_type
    kind: text
    group: Details
  - key: alignment
    kind: text
    group: Details
  - key: challenge_rating
    kind: text
    group: Details
  - key: proficiency
    kind: number
    group: Details
  - key: senses
    kind: text
    group: Details
  - key: languages
    kind: text
    group: Details
  - key: gear
    kind: text
    group: Details
  - key: ac
    kind: number
    group: Combat
  - key: hp
    kind: number
    group: Combat
    hint: Listed average Hit Points
  - key: hp_dice
    kind: text
    group: Combat
  - key: speed
    kind: number
    group: Combat
    hint: Walking speed in feet
  - key: movement_speeds
    kind: object
    group: Combat
    hint: Additional movement modes and their speeds in feet
  - key: movement_options
    kind: list
    group: Combat
    hint: Movement choices and form-dependent speeds
  - key: hover
    kind: boolean
    group: Combat
  - key: passive_perception
    kind: number
    group: Details
  - key: initiative
    kind: number
    group: Combat
  - key: resistances
    kind: text
    group: Combat
  - key: immunities
    kind: text
    group: Combat
  - key: vulnerabilities
    kind: text
    group: Combat
- key: feat
  label: Feat
  properties:
  - key: feat_category
    kind: text
    group: Details
  - key: prerequisite
    kind: text
    group: Details
  - key: repeatable
    kind: boolean
    group: Details
- key: species
  label: Species
  properties:
  - key: creature_type
    kind: text
    group: Details
  - key: size
    kind: text
    group: Details
  - key: speed
    kind: number
    group: Details
- key: class
  label: Class
  properties:
  - key: primary_ability
    kind: text
    group: Basics
  - key: hit_die
    kind: text
    group: Basics
  - key: save_proficiencies
    kind: list
    group: Basics
- key: background
  label: Background
  properties:
  - key: ability_scores
    kind: list
    group: Details
  - key: feat
    kind: text
    group: Details
  - key: skill_proficiencies
    kind: list
    group: Details
  - key: tool_proficiencies
    kind: list
    group: Details
- key: hazard
  label: Hazard
  properties:
  - key: hazard_type
    kind: text
    group: Resolution
  - key: trigger
    kind: text
    group: Resolution
  - key: duration
    kind: text
    group: Resolution
---
