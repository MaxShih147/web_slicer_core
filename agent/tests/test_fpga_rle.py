"""
Tests for the atlas-fpga-demo FPGA RLE encoder (engineering branch only).

Spec: DS-Online docs/FPGA通信协议.md §4, reference implementation
DS-Online docs/img2fpga.py. Golden bytes below come from that script's
docstring and from the firmware's hard-coded black frame.
"""

import io
import zipfile

import numpy as np
import pytest
from PIL import Image

from agent import fpga_rle
from agent.prz_encoder import _rle_encode_layer


def _encode(flat, align=True):
    return fpga_rle.encode_layer(np.asarray(flat, dtype=np.uint8), align=align)


class TestSegmentBytes:
    @pytest.mark.parametrize("value, expected", [
        (0, "1c 12"),          # 300 black
        (128, "5c 80 12"),     # 300 x grey 128
        (255, "dc 12"),        # 300 white
    ])
    def test_reference_examples(self, value, expected):
        assert _encode(np.full(300, value), align=False).hex(" ") == expected

    def test_full_black_frame_matches_firmware(self):
        # exposure_lcd_control(0) sends 30 5f 37 (+ trailing 00) as black.
        black = np.zeros(13312 * 7500, dtype=np.uint8)
        assert _encode(black, align=False).hex(" ") == "30 5f 37 00"

    @pytest.mark.parametrize("n, count_bytes", [
        (15, 0), (16, 1), (4095, 1), (4096, 2), ((1 << 20) - 1, 2), (1 << 20, 3),
    ])
    def test_minimal_count_width(self, n, count_bytes):
        out = _encode(np.full(n, 0), align=False)
        assert len(out) == 1 + count_bytes
        assert (out[0] >> 4) & 3 == count_bytes

    def test_runs_longer_than_max_are_split(self):
        values, lengths = fpga_rle.split_long_runs(
            np.array([0, 7], dtype=np.uint8),
            np.array([fpga_rle.MAX_RUN * 2 + 5, 3], dtype=np.int64),
        )
        assert values.tolist() == [0, 0, 0, 7]
        assert lengths.tolist() == [fpga_rle.MAX_RUN, fpga_rle.MAX_RUN, 5, 3]


class TestPacketsAndRoundTrip:
    def test_round_trip_across_many_packets(self):
        rng = np.random.default_rng(0)
        lengths = rng.integers(1, 40000, size=50000)
        values = rng.integers(0, 256, size=50000).astype(np.uint8)
        flat = np.repeat(values, lengths)

        out = _encode(flat)
        assert len(out) % fpga_rle.PKT_SIZE == 0
        assert len(out) // fpga_rle.PKT_SIZE > 1

        dv, dl, straddle = fpga_rle.decode(out)
        assert straddle == 0
        assert np.array_equal(np.repeat(dv, dl), flat)

    def test_rows_merge_into_one_run(self):
        img = np.zeros((4, 8), dtype=np.uint8)
        out = fpga_rle.encode_layer(img, align=False)
        assert out.hex(" ") == "10 02"     # 32 black = 0x20 -> one segment


def _run(coro):
    """asyncio.run() leaves no current loop behind, which trips the autouse
    fixture's teardown on Python 3.9. Manage the loop explicitly instead."""
    import asyncio

    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(coro)
    finally:
        loop.close()
        asyncio.set_event_loop(asyncio.new_event_loop())


def _make_rle_sl1(layers, width, height):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "prusaslicer.ini",
            f"display_pixels_x = {width}\ndisplay_pixels_y = {height}\n",
        )
        for i, img in enumerate(layers):
            zf.writestr(f"model{i:05d}.rle", _rle_encode_layer(img))
        zf.writestr("thumbnail/thumbnail200x200.png", b"not a layer")
    return buf


class TestSl1ToFpgaZip:
    def test_every_layer_has_png_and_rle_of_same_bitmap(self, tmp_path):
        w, h = 64, 24
        layer0 = np.zeros((h, w), dtype=np.uint8)
        layer0[5:15, 10:40] = 255
        layer0[16, :] = 128
        layer1 = np.full((h, w), 255, dtype=np.uint8)
        sl1 = tmp_path / "model.sl1"
        sl1.write_bytes(_make_rle_sl1([layer0, layer1], w, h).getvalue())
        out = tmp_path / "fpga.zip"

        fpga_rle.sl1_to_fpga_zip(sl1, out)

        with zipfile.ZipFile(out) as zf:
            names = sorted(zf.namelist())
            assert names == [
                "manifest.json",
                "png/00000.png", "png/00001.png",
                "rle/00000.rle", "rle/00001.rle",
            ]
            for i, expected in enumerate([layer0, layer1]):
                png = np.asarray(Image.open(io.BytesIO(zf.read(f"png/{i:05d}.png"))))
                assert np.array_equal(png, expected)
                dv, dl, _ = fpga_rle.decode(zf.read(f"rle/{i:05d}.rle"))
                assert np.array_equal(np.repeat(dv, dl), expected.ravel())
            import json
            manifest = json.loads(zf.read("manifest.json"))
            assert manifest["width"] == w and manifest["height"] == h
            assert manifest["layers"] == 2
            assert manifest["packet_size"] == fpga_rle.PKT_SIZE

    def test_missing_resolution_raises(self, tmp_path):
        sl1 = tmp_path / "model.sl1"
        with zipfile.ZipFile(sl1, "w") as zf:
            zf.writestr("model00000.rle", _rle_encode_layer(np.zeros((2, 2), np.uint8)))
        with pytest.raises(ValueError):
            fpga_rle.sl1_to_fpga_zip(sl1, tmp_path / "out.zip")


class TestFpgaZipEndpoint:
    """Calls the handler directly: this venv lacks httpx, so TestClient is unusable."""

    @pytest.fixture(autouse=True)
    def jobs_dir(self, tmp_path, monkeypatch):
        from agent import jobs

        monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)

    def _completed_job(self, layers, w, h, job_id="job-fpga"):
        from agent import jobs
        from agent.models import JobStatus

        job_dir = jobs.create_job(job_id)
        (job_dir / "output" / "model.sl1").write_bytes(_make_rle_sl1(layers, w, h).getvalue())
        jobs.write_job_status(job_id, JobStatus.COMPLETED, layer_count=len(layers))
        return job_id, job_dir

    def test_returns_zip_and_caches_it(self):
        from agent.api_v2 import get_fpga_zip_v2

        layer = np.zeros((8, 16), dtype=np.uint8)
        layer[2:5, 3:9] = 255
        job_id, job_dir = self._completed_job([layer], 16, 8)

        resp = _run(get_fpga_zip_v2(job_id))
        assert resp.media_type == "application/zip"
        cached = job_dir / "output" / "model_fpga.zip"
        assert str(resp.path) == str(cached)
        with zipfile.ZipFile(cached) as zf:
            dv, dl, _ = fpga_rle.decode(zf.read("rle/00000.rle"))
        assert np.array_equal(np.repeat(dv, dl), layer.ravel())

    def test_unknown_job_is_not_found(self):
        from agent.api_v2 import get_fpga_zip_v2
        from agent.errors import APIError

        with pytest.raises(APIError) as exc:
            _run(get_fpga_zip_v2("nope"))
        assert exc.value.to_response().status_code == 404
