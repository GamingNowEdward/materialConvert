import struct
import zlib

import pytest

from material_convert.core.scene import texture_stats as stats


def png(path, pixels, kind=0, depth=8, extra=b""):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data)))
    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, depth, kind, 0, 0, 0))
                     + extra + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def test_linear_mean_and_binary_padding(tmp_path):
    path = tmp_path / "mask.png"
    png(path, b"\x01\x80\x7f", depth=8)
    expected = (((128 / 255 + .055) / 1.055) ** 2.4 + 1) / 2
    assert stats._png_mean(path, True)[0] == pytest.approx((expected,) * 3)
    png(path, b"\x00\xbf", depth=1)
    assert stats._png_mean(path, False) == ((.5,) * 3, 1)
    png(path, b"\x00" + b"\xff" * 8, kind=6)
    with pytest.raises(ValueError, match="Unsupported PNG"):
        stats._png_mean(path, False)


@pytest.mark.parametrize("method,encoded", [
    (0, [11, 32]), (1, [11, 21]), (2, [1, 12]), (3, [6, 17]), (4, [1, 12])])
def test_filters(method, encoded):
    row = bytearray(encoded)
    stats._unfilter(row, [10, 20], 1, method)
    assert list(row) == [11, 32]


def test_batch_cache_and_inverse_guard(monkeypatch, tmp_path):
    path = tmp_path / "m.png"
    png(path, b"\x00\x00\xff")
    values = dict(colorSpace="Raw", fileTextureName=str(path), alphaGain=1,
                  colorGain=[(1, 1, 1)], colorOffset=[(0, 0, 0)])
    monkeypatch.setattr(stats.cmds, "getAttr", lambda plug: values.get(plug.split(".")[1], 0))
    monkeypatch.setattr(stats.cmds, "nodeType", lambda node: "file")
    monkeypatch.setattr(stats.cmds, "listConnections", lambda *args, **kwargs: [])

    @stats.texture_stats_scope
    def batch():
        assert stats.read_texture_stats("a.outColorR")["inverse"] == "a.outTransparencyR"
        path.unlink()
        assert stats.read_texture_stats("b.outColorR")["inverse"] == "b.outTransparencyR"
        assert stats.read_texture_stats("b.outColorG")["inverse"] is None
        values["invert"] = True
        with pytest.raises(ValueError, match="adjustment"):
            stats.read_texture_stats("b.outColorR")
        values["invert"] = False

    batch()
    with pytest.raises(ValueError, match="inspect"):
        stats.read_texture_stats("b.outColorR")
