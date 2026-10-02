从下面这一场戏中抽取结构。只输出符合给定 JSON 结构的内容。

必须遵守：
1. present：本场在场的人物名字（只用原文中出现的名字）。
2. is_private：只有当这场是部分人物背着其他人私下说话时才为 true。
3. lines：按原文顺序；台词 kind=speech 并给出 speaker；动作 kind=action 并给出 speaker；旁白 kind=narration。
4. claims：某人**声称**的事（可能为假），写成"说话人以为……"之外的原句陈述。
5. narrated_facts：叙述本身确立的事实。
6. reveals：本场揭示给某些人的信息；as_new 表示接收者表现为第一次得知。
7. 不得虚构原文没有的内容。已经认识的名字：{known_entities}
