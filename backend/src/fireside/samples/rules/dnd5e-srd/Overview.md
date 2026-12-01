---
name: Core Rules
attributes:
  core: true
---

## Resolve an action

1. **Actor and action.** Identify who acts, what they intend, the target and what is at stake. Read the most specific feature, spell, item or stat block involved; specific text overrides general rules ([[Playing the Game]]).
2. **Roll or not.** If the outcome is certain or failure would not matter, narrate it. Otherwise choose the test from [[D20 Tests]]: an ability check against a DC the GM sets, a saving throw against the effect's DC, or an attack roll against the target's AC.
3. **Modifier.** A recorded roll modifier (`skill_modifiers`, `save_modifiers`, `initiative`, `spell_attack_bonus`, a listed attack bonus) already contains the ability modifier and any Proficiency or Expertise; don't add those again, but still add current effects it doesn't show, such as a spell's bonus die. Apply each situational effect to the value its source names: cover raises the target's AC or Dexterity saving throw ([[Combat]]), not the attacker's bonus. Without one, use the ability modifier ((score − 10) ÷ 2, rounded down) plus the Proficiency Bonus if proficient, doubled for Expertise ([[Proficiency]]). A spell save DC is 8 + spellcasting ability modifier + Proficiency Bonus unless `spell_save_dc` records it ([[Spells]]).
4. **Roll.** Advantage rolls two d20s and keeps the higher, Disadvantage the lower; having both cancels out. Meeting the DC or AC succeeds. When the GM decides whether someone notices something without a roll, compare the DC with Passive Perception: start from a recorded `passive_perception` score, or 10 + Wisdom (Perception) check modifier if none is recorded, then apply current effects the score doesn't already reflect, such as +5 for Advantage or −5 for Disadvantage. Never add the 10, the ability or Proficiency part, or the same adjustment twice ([[Rules Glossary P–R]]).
5. **Consequences.** Apply the entry's success and failure clauses. Record HP, conditions, expended uses, spell slots and durations on the creature they belong to.

## Where to look

| When this happens | Read |
| --- | --- |
| A fight starts or someone acts out of turn | [[Combat]] for Initiative, surprise, movement, cover and opportunity attacks; [[Actions]] for actions, Bonus Actions and Reactions. |
| Someone attacks with a weapon | The weapon entry, [[Weapons]] for properties and mastery, [[Armor]] for AC. On an attack roll a natural 20 is a critical hit and a natural 1 misses. |
| Damage, healing or a drop to 0 HP | [[Damage and Healing]] for critical dice, Resistance, Vulnerability, Temporary Hit Points and death saves. |
| Someone casts a spell or keeps Concentration | The spell entry, [[Spells]] for slots, components and spell attacks or saves, Concentration in [[Rules Glossary A–C]]. |
| Someone hides, searches or travels | [[Exploration]], [[Travel Pace]], [[Traps]] and [[Environmental Effects]]. |
| Poison, a curse or fear takes hold | [[Poison]], [[Curses and Magical Contagions]] or [[Fear and Mental Stress]], then the named hazard entry. |
| Someone buys, hires, crafts or identifies something | [[Equipment]] for prices, services and crafting; [[Magic Items]] for identification and attunement. |
| Someone tries to sway an NPC | [[Social Interaction]], then Influence in [[Rules Glossary G–I]] if a check is needed. |
| A condition, action or rest term comes up | [[Glossary Conventions]] for the alphabetical glossary. |
| A monster or magic item uses an ability | Its stat block or entry; [[Monsters]] for stat block conventions, [[Activating a Magic Item]] for charges and spells. |
| A character gains a level or needs a creation rule checked | [[Level Advancement]], [[Multiclassing]] or [[Character Creation]], then the class, species, background or feat entry. |

## Rules and entries

Rule links name chapters of this rulebook. Concrete creatures, spells, items, classes, backgrounds, hazards and price tables are entries in the adventure and its bound worlds; look them up by name there. An adventure's own version of an entry takes precedence over the public one. An entry's text supplies the choices, triggers and exceptions behind its structured values.

Attribution and edition details are in [[SRD sources and license]].
