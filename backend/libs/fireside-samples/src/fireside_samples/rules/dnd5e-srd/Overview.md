---
name: Core Rules
attributes:
  core: true
---

## Resolve an action

1. Identify the actor, intent, target and stakes. Apply the most specific feature, item or spell ([[Playing the Game]]). If the outcome is certain, narrate it. If the outcome is uncertain and failure matters, use [[D20 Tests]].
2. Identify who rolls and where the target number comes from. For a check, the actor rolls against the task DC. For a save, the affected creature rolls against the effect's DC. For an attack, the attacker rolls against the target's AC.
3. Use the live participant's recorded modifier for this roll. If it is absent, take the ability modifier (score minus 10, divided by 2, rounded down) and apply [[Proficiency]]. A recorded total already includes training. Advantage keeps the higher of two d20s, Disadvantage the lower. Any of each cancels both. A total equal to the target succeeds.
4. Apply the entry's consequences, including its success clause. Record HP, conditions, expended uses, slots and durations on the participants they belong to.

## What to read at the table

| When this happens | Open the rule and check |
| --- | --- |
| A fight starts or someone interrupts a turn | [[Combat]] for position, Initiative, surprise, movement and opportunity attacks. [[Actions]] for the action, Bonus Action and Reaction available. |
| Someone attacks with a weapon | Read the weapon and the wielder. Use [[Weapons]] for properties and mastery, [[Armor]] for AC and [[Combat]] for reach, range and cover. A natural 1 misses and a natural 20 critically hits on an attack roll. |
| Damage, healing or a drop to 0 HP | [[Damage and Healing]] for critical dice, Resistance, Vulnerability, temporary HP, death saves and stabilization. |
| Someone casts a spell or takes damage while concentrating | Read the named spell for targets, timing, components and effects. Use [[Spells]] for slots and spell attacks or saves, and Concentration in [[Rules Glossary A–C]] for interruption. |
| Someone hides, searches a room or travels | [[Exploration]] for light, concealment, objects and marching order. [[Travel Pace]], [[Traps]] and [[Environmental Effects]] cover terrain, triggers and exposure. |
| Poison, a curse or fear takes effect | [[Poison]], [[Curses and Magical Contagions]] and [[Fear and Mental Stress]] give the procedures. Read the named hazard for its save and duration. |
| Someone buys, crafts or identifies an item | [[Equipment]] routes to tools, prices and crafting. [[Magic Items]] covers identification and attunement. |
| Someone wants an NPC to do something | [[Social Interaction]] for willingness and attitude, then Influence in [[Rules Glossary G–I]] if the outcome needs a check. |
| A named condition, action or rest changes a turn | Open [[Glossary Conventions]] for the alphabetical lookup. Apply the entry's timing, effects and end conditions. |
| A monster or magic item uses a special ability | Read its stat block or item entry. Use [[Monsters]] for stat block conventions and [[Activating a Magic Item]] for activation, charges and spells. |
| A character is created or gains a level | Follow [[Character Creation]], [[Level Advancement]] and, if applicable, [[Multiclassing]]. Read the specific class, background, species and feat entries. |

Pass the title inside a rule link to `read_rule`. For a named creature, spell or item, read the module document first. Use `search_world` and `read_world` for additional entries in the adventure's bound worlds. The entry's text supplies choices, triggers and exceptions to its structured values.

Attribution and edition details are in [[SRD sources and license]].
