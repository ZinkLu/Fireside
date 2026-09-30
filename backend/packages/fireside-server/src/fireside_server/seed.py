"""示例世界：开源项目最大的流失点是"我不知道该往里填什么"（PRD §13.2，P0）。

启动时若库为空则自动创建，让人 clone 下来就能推第一幕。同一个世界开两部：
编剧模式一部、TRPG 模式一部——模式是配置，不是两套代码（§8.6）。
"""

from fireside_channel import Channel, Mode, Seat
from fireside_world import CharacterProfile, Fact, Origin, World

from fireside_server.container import Container


def seed_if_empty(c: Container) -> None:
    if c.worlds.list_worlds():
        return

    world = World(
        name="雾川镇",
        description="南方边陲的渡口小镇，常年起雾。三年前一场大火烧掉了半条街，官府结案为意外，镇上人心照不宣地不再提起。",
    )
    c.worlds.save_world(world)

    zhang = CharacterProfile(
        world_id=world.id,
        name="张铁生",
        persona=(
            "铁匠，四十岁，寡言，手艺是镇上最好的。三年前的大火烧死了他的妻子，"
            "他一直怀疑不是意外，但从不说出口。信条：欠债要还，恩仇都算。"
            "说话短，能不说就不说，动手比动嘴快。"
        ),
    )
    liu = CharacterProfile(
        world_id=world.id,
        name="柳先生",
        persona=(
            "说书人，年纪不详，三个月前来到镇上。见多识广，嘴上没一句实话，"
            "但记性好得可怕——谁说过什么他都记得。目的不明，对三年前的大火表现出超出寻常的兴趣。"
            "说话绕，喜欢用故事回答问题。"
        ),
    )
    qin = CharacterProfile(
        world_id=world.id,
        name="秦捕头",
        persona=(
            "镇上唯一的捕头，三十出头，是当年结案'意外失火'的经手人。"
            "表面按规矩办事，实际当年受了上头的压，案卷里有他亲手改过的地方。"
            "怕事情翻出来，但良心未泯。说话官腔，紧张时会下意识摸刀柄。"
        ),
    )
    for profile in (zhang, liu, qin):
        c.worlds.save_character(profile)

    for statement, secret in (
        ("三年前雾川镇一场大火烧掉了半条街，官府结案为意外", False),
        ("张铁生的妻子死于三年前的大火", False),
        ("秦捕头是当年结案的经手人", False),
        ("当年的案卷被秦捕头亲手改过", True),
        ("柳先生三个月前来到镇上，来历不明", False),
        ("渡口每逢初一封渡，外人进不来也出不去", False),
    ):
        c.wikipedia.add_fact(Fact(statement=statement, world_id=world.id, origin=Origin.WORLD_IMPORT, secret=secret))

    drama = Channel(world_id=world.id, name="第一卷 · 雾夜来客", member_character_ids=[zhang.id, liu.id, qin.id])
    c.channels.save_channel(drama)
    for profile in (zhang, liu, qin):
        c.channels.save_seat(Seat(channel_id=drama.id, character_id=profile.id))
    c.timeline.create_branch(drama.id, from_act_id=None, name="主线")

    table = Channel(
        world_id=world.id, name="试玩 · 渡口夜探", mode=Mode.TRPG, member_character_ids=[zhang.id, liu.id, qin.id]
    )
    c.channels.save_channel(table)
    for profile, persona in ((zhang, "fighter"), (liu, "detail"), (qin, "breaker")):
        c.channels.save_seat(Seat(channel_id=table.id, character_id=profile.id, player_persona=persona))
    c.timeline.create_branch(table.id, from_act_id=None, name="第一桌")
