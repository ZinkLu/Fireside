"""Audio inspection for WAV, FLAC and Ogg, best-effort durations and refused formats (MP3: test_audio_probes)."""

from __future__ import annotations

import io
import struct
import wave

import pytest
from fireside_kernel.errors import DomainError, ErrorCode

from fireside_files.probes import SimpleAudioProbe


def wav(seconds: float, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(2 * int(seconds * rate)))
    return buf.getvalue()


def flac(rate: int, samples: int) -> bytes:
    # The marker, a last-block STREAMINFO header, then STREAMINFO: block and frame sizes, and 64 bits packing the
    # sample rate (20), channels - 1 (3), bits per sample - 1 (5) and total samples (36), followed by the MD5.
    packed = (rate << 44) | (1 << 41) | (15 << 36) | samples
    return b"fLaC" + b"\x80\x00\x00\x22" + bytes(10) + packed.to_bytes(8, "big") + bytes(16)


def ogg_page(granule: int, payload: bytes = b"") -> bytes:
    return b"OggS" + b"\x00\x00" + struct.pack("<q", granule) + bytes(13) + payload


VORBIS_44K = b"\x01vorbis" + bytes(5) + struct.pack("<I", 44100)


@pytest.mark.parametrize(
    "data,mime,ms",
    [
        (wav(0.5), "audio/wav", 500),
        (wav(1.25, rate=44100), "audio/wav", 1250),
        (flac(44100, 88200), "audio/flac", 2000),
        (flac(48000, 0), "audio/flac", None),  # An unknown sample count stays unknown.
        (ogg_page(0, VORBIS_44K) + ogg_page(88200), "audio/ogg", 2000),
        (ogg_page(0, b"OpusHead") + ogg_page(96000), "audio/ogg", 2000),
        (ogg_page(0, VORBIS_44K), "audio/ogg", None),  # No audio page has set a granule position yet.
        (b"RIFF\x00\x00\x00\x00WAVEjunk", "audio/wav", None),  # Unreadable metadata leaves the duration unknown.
    ],
)
def test_probe_reports_mime_and_duration(data, mime, ms):
    assert SimpleAudioProbe().probe(data) == (mime, ms)


@pytest.mark.parametrize("data", [b"", b"GIF89a", b"RIFF\x24\x00\x00\x00WEBPVP8 ", b"\x89PNG\r\n\x1a\n"])
def test_probe_refuses_data_without_audio_magic(data):
    with pytest.raises(DomainError) as exc:
        SimpleAudioProbe().probe(data)
    assert exc.value.code == ErrorCode.E_MEDIA_UNSUPPORTED
    assert (exc.value.message, exc.value.details) == ("Unsupported audio format", {"reason": "magic"})
