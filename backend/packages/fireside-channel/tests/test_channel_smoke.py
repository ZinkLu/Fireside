from fireside_channel import Channel, Mode, PermissionMatrix


def test_mode_is_a_permission_preset():
    """模式 = 权限矩阵预设：TRPG 关闭导演指令（架构层禁止 railroad），编剧关闭裁定。"""
    screenwriter = PermissionMatrix.preset(Mode.SCREENWRITER)
    trpg = PermissionMatrix.preset(Mode.TRPG)
    assert screenwriter.director_channel and not screenwriter.adjudication
    assert trpg.adjudication and not trpg.director_channel


def test_channel_defaults_to_mode_preset():
    channel = Channel(world_id="w1", name="第一卷")
    assert channel.effective_permissions() == PermissionMatrix.preset(Mode.SCREENWRITER)
