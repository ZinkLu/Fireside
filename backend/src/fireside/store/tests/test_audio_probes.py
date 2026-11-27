"""MP3 metadata uses complete frame boundaries, without a decoder or external fixture."""

from __future__ import annotations

import pytest

from fireside.store.files.probes import SimpleAudioProbe


def frame(header: str = "fff384c4", size: int = 192) -> bytes:
    # Zero side information/main data gives self-contained silent frame fixtures.
    return bytes.fromhex(header) + bytes(size - 4)


def info_frame(marker: bytes = b"Xing", *, header="fff384c4", size=192, offset=13, declared=1) -> bytes:
    data = bytearray(frame(header, size))
    data[offset : offset + 16] = marker + (3).to_bytes(4, "big") + declared.to_bytes(4, "big") + size.to_bytes(4, "big")
    return bytes(data)


def id3(payload: bytes = b"", *, version=4, footer=False) -> bytes:
    flags = 16 if footer else 0
    size = bytes((len(payload) >> shift) & 127 for shift in (21, 14, 7, 0))
    header = b"ID3" + bytes((version, 0, flags)) + size
    return header + payload + (b"3DI" + header[3:] if footer else b"")


def duration(data: bytes) -> int | None:
    mime, ms = SimpleAudioProbe().probe(data)
    assert mime == "audio/mpeg"
    return ms


@pytest.mark.parametrize(
    "header,size,expected",
    [
        ("fffb9000", 417, 2612),  # MPEG-1, 128 kbps, 44.1 kHz, stereo
        ("fffb94c0", 384, 2400),  # MPEG-1, 48 kHz, mono
        ("fffb9840", 576, 3600),  # MPEG-1, 32 kHz, joint stereo
        ("fff390c0", 261, 2612),  # MPEG-2, 80 kbps, 22.05 kHz
        ("fff39400", 240, 2400),  # MPEG-2, 24 kHz
        ("fff39840", 360, 3600),  # MPEG-2, 16 kHz
        ("ffe390c0", 522, 5224),  # MPEG-2.5, 80 kbps, 11.025 kHz
        ("ffe39400", 480, 4800),  # MPEG-2.5, 12 kHz
        ("ffe39840", 720, 7200),  # MPEG-2.5, 8 kHz
    ],
)
def test_cbr_all_layer_iii_versions_and_sample_rates(header, size, expected):
    assert duration(frame(header, size) * 100) == expected


def test_vbr_counts_samples_instead_of_first_frame_bitrate():
    audio = frame("fff314c4", 24) + frame("fff354c4", 120) + frame()
    assert duration(audio * 100) == 7200


def test_crc_and_frame_padding_do_not_change_sample_count():
    # MPEG-1/44.1 kHz: a padding byte and a two-byte CRC are frame layout, not extra audio.
    assert duration((frame("fffa9000", 417) + frame("fffa9200", 418)) * 50) == 2612


@pytest.mark.parametrize("marker", [b"Xing", b"Info"])
@pytest.mark.parametrize(
    "header,size,offset,expected",
    [
        ("fffb94c0", 384, 21, 240),  # MPEG-1 mono
        ("fffb9400", 384, 36, 240),  # MPEG-1 stereo
        ("fff384c4", 192, 13, 240),  # MPEG-2 mono
        ("fff39400", 240, 21, 240),  # MPEG-2 stereo
        ("ffe390c0", 522, 13, 522),  # MPEG-2.5 mono
        ("ffe39400", 480, 21, 480),  # MPEG-2.5 stereo
    ],
)
def test_xing_and_info_are_not_audio_or_trusted_global_frame_counts(marker, header, size, offset, expected):
    audio = frame(header, size) * 10
    assert duration(info_frame(marker, header=header, size=size, offset=offset, declared=9999) + audio) == expected


def test_concatenated_streams_scan_every_segment():
    # The first tag describes only the first segment, as in chunked speech responses.
    first = info_frame(declared=109) + frame("fff354c4", 120) * 109
    second = info_frame(declared=158) + frame("fff314c4", 24) * 158
    assert duration(first + second) == 6408
    assert duration(id3() + first + id3(b"second segment") + second + b"TAG" + bytes(125)) == 6408


def test_concatenated_sample_rates_preserve_fractional_milliseconds():
    assert duration(frame("fffb9000", 417) * 100 + frame() * 100) == 5012


def test_vbri_information_frame_is_excluded():
    metadata = bytearray(frame("fffb9400", 384))
    metadata[36:62] = (
        b"VBRI"
        + b"\x00\x01"
        + bytes(4)
        + (384).to_bytes(4, "big")
        + (9999).to_bytes(4, "big")
        + b"\x00\x01\x00\x01\x00\x02\x00\x01"
    )
    assert duration(bytes(metadata) + frame("fffb9400", 384) * 10) == 240


def test_marker_in_main_data_is_not_an_information_frame():
    audio = bytearray(frame())
    audio[100:104] = b"Xing"
    assert duration(bytes(audio) * 10) == 240


@pytest.mark.parametrize("version,footer", [(2, False), (3, False), (4, False), (4, True)])
def test_id3_headers_and_footer_do_not_add_time(version, footer):
    # The payload contains a false MPEG header and exercises synchsafe sizes >127.
    tag = id3(frame() * 2, version=version, footer=footer)
    assert duration(tag + id3() + frame() * 100 + b"TAG" + bytes(125)) == 2400


@pytest.mark.parametrize(
    "data",
    [
        b"ID3",  # incomplete tag header
        id3(),  # metadata alone
        id3(b"payload")[:-1],  # truncated tag payload
        b"ID3\x04\x00\x00\x00\x00\x00\x80" + frame() * 2,  # nonsynchsafe tag size
        b"ID3\x05\x00\x00\x00\x00\x00\x00" + frame() * 2,  # unknown ID3 version
        id3(footer=True)[:-1] + b"x" + frame() * 2,  # corrupt footer
        frame(),  # too little evidence to report a duration
        frame() * 2 + frame()[:-1],  # incomplete final frame
        frame() * 2 + b"\xff\xf3",  # incomplete final MPEG header
        frame() * 2 + b"garbage" + frame() * 2,  # never resync past damage
        frame() * 2 + b"TAG" + bytes(100),  # incomplete ID3v1
        frame() * 2 + bytes(10),  # unexplained trailing bytes
        b"\xff\xf3\x00\xc4" + bytes(188),  # free-format bitrate
        b"\xff\xf3\xf4\xc4" + bytes(188),  # reserved bitrate
        b"\xff\xf3\x8c\xc4" + bytes(188),  # reserved sample rate
        b"\xff\xeb\x84\xc4" + bytes(188),  # reserved MPEG version
        b"\xff\xf5\x84\xc4" + bytes(188),  # Layer II unsupported
        info_frame(),  # information frames alone are not playable duration
        info_frame() * 3,
    ],
)
def test_unreliable_or_incomplete_stream_returns_unknown(data):
    assert duration(data) is None


def test_truncated_xing_fields_return_unknown():
    metadata = bytearray(frame(header="fff314c4", size=24))
    # All four fields (including 100-byte TOC) cannot fit into this frame.
    metadata[13:21] = b"Xing" + (15).to_bytes(4, "big")
    assert duration(bytes(metadata) + frame() * 2) is None


def test_truncated_vbri_table_returns_unknown():
    metadata = bytearray(frame("fffb9400", 384))
    metadata[36:42] = b"VBRI\x00\x01"
    metadata[54:56] = (1000).to_bytes(2, "big")
    metadata[58:60] = (2).to_bytes(2, "big")
    assert duration(bytes(metadata) + frame() * 2) is None
