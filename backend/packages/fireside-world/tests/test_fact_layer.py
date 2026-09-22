from fireside_world import Fact, Layer, Origin


def test_layer_follows_origin():
    """归属看出处：驱动席写下的进世界层，角色行动产生的留在 channel 层。"""
    driver_fact = Fact(statement="李四对酒精过敏", origin=Origin.DRIVER)
    actor_fact = Fact(statement="守卫自称打过第三次战争", origin=Origin.ACTOR, channel_id="c1")
    assert driver_fact.layer is Layer.WORLD
    assert actor_fact.layer is Layer.CHANNEL
