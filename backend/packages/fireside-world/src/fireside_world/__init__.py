"""世界域：可 fork 的长期资产。

包含 World / 角色档案 / Fact / Wikipedia（设定库）。
不变式：归属看出处，不看语义（layer_for）。
"""

from fireside_world.fact import Fact, FactTermination, Layer, Origin, layer_for
from fireside_world.ids import new_id
from fireside_world.wikipedia import Wikipedia, WorldRepository
from fireside_world.world import CharacterProfile, World

__all__ = [
    "CharacterProfile",
    "Fact",
    "FactTermination",
    "Layer",
    "Origin",
    "Wikipedia",
    "World",
    "WorldRepository",
    "layer_for",
    "new_id",
]
