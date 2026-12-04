"""
FPGA RLE layer encoder for the atlas-fpga-demo engineering build.

Spec: DS-Online docs/FPGA通信协议.md §4 (engineering branch only). Ported from
the firmware team's reference tool DS-Online docs/img2fpga.py; the segment
and packet layout here must stay byte-identical to it.

Each run of identical 8-bit pixels becomes one 1–5 byte segment:
  byte0 bit7:6  00 = black (0), 11 = white (255), 01 = other grey (next byte)
  byte0 bit5:4  number of count bytes that follow (0–3)
  byte0 bit3:0  low 4 bits of the count
  count bytes are most-significant first.
Runs span rows (row-major, top row first). The stream is cut into 2047-byte
packets; a segment never straddles two packets and each packet is zero-padded
(0x00 decodes as "0 black pixels"), so `lcd_tool file` can send it as is.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np

PKT_SIZE = 2047                 # one SPI packet (protocol 0xf2_00)
MAX_RUN = (1 << 28) - 1         # longest run one segment can carry


def split_long_runs(values: np.ndarray, lengths: np.ndarray):
    """Split runs longer than MAX_RUN into several MAX_RUN-sized ones."""
    if lengths.size == 0 or lengths.max() <= MAX_RUN:
        return values, lengths
    reps = (lengths + MAX_RUN - 1) // MAX_RUN
    values = np.repeat(values, reps)
    new = np.full(int(reps.sum()), MAX_RUN, dtype=np.int64)
    last = np.cumsum(reps) - 1
    new[last] = lengths - (reps - 1) * MAX_RUN
    return values, new


def find_runs(flat: np.ndarray):
    """Flat pixels -> (value, length) runs; runs continue across rows."""
    starts = np.concatenate(([0], np.flatnonzero(flat[1:] != flat[:-1]) + 1))
    lengths = np.diff(np.append(starts, flat.size)).astype(np.int64)
    return split_long_runs(flat[starts], lengths)


def encode_segments(values: np.ndarray, lengths: np.ndarray):
    """Encode runs as left-aligned (nseg, 5) byte rows plus each row's length."""
    n = lengths.astype(np.uint32)
    kind = np.where(values == 0, 0, np.where(values == 255, 3, 1)).astype(np.uint8)
    k = ((n >= 16).astype(np.uint8) + (n >= (1 << 12)) + (n >= (1 << 20))).astype(np.uint8)
    has_grey = (kind == 1).astype(np.uint8)
    seg_len = 1 + has_grey + k

    seg = np.zeros((n.size, 5), dtype=np.uint8)
    seg[:, 0] = (kind << 6) | (k << 4) | (n & 0x0F)
    seg[has_grey == 1, 1] = values[has_grey == 1]
    # count bytes, most significant first: n>>(4+8*(k-1)) … n>>4
    for i in range(3):
        m = k > i
        shift = 4 + 8 * (k[m].astype(np.uint32) - 1 - i)
        col = 1 + has_grey[m] + i
        seg[np.flatnonzero(m), col] = (n[m] >> shift) & 0xFF
    return seg, seg_len.astype(np.int64)


def pack(seg: np.ndarray, seg_len: np.ndarray, align: bool = True) -> np.ndarray:
    """Lay segments out back to back; with align, in zero-padded 2047-byte packets."""
    ends = np.cumsum(seg_len)
    if align:
        pkt_of = np.empty(seg_len.size, dtype=np.int64)
        first = 0
        pkt = 0
        while first < seg_len.size:
            base = ends[first - 1] if first else 0
            last = np.searchsorted(ends, base + PKT_SIZE, side="right")
            pkt_of[first:last] = pkt
            first = last
            pkt += 1
        pkt_base = np.concatenate(([0], ends))[
            np.searchsorted(pkt_of, np.arange(pkt), side="left")]
        offset = pkt_of * PKT_SIZE + (ends - seg_len) - pkt_base[pkt_of]
        out = np.zeros(pkt * PKT_SIZE, dtype=np.uint8)
    else:
        offset = ends - seg_len
        out = np.zeros(int(ends[-1]), dtype=np.uint8)
    for b in range(5):
        m = seg_len > b
        out[offset[m] + b] = seg[m, b]
    return out


def encode_layer(gray: np.ndarray, align: bool = True) -> bytes:
    """8-bit greyscale layer (any shape, row-major) -> FPGA RLE bytes."""
    flat = np.ascontiguousarray(gray, dtype=np.uint8).ravel()
    seg, seg_len = encode_segments(*find_runs(flat))
    return pack(seg, seg_len, align=align).tobytes()


def decode(data: bytes):
    """Parse FPGA RLE -> (values, lengths, segments straddling a packet).

    Zero-length segments (packet padding) are dropped. Test/diagnostic use.
    """
    values, lengths = [], []
    i, size = 0, len(data)
    straddle = 0
    while i < size:
        b0 = data[i]
        kind, k = b0 >> 6, (b0 >> 4) & 3
        if kind == 2:
            raise ValueError(f"offset {i}: byte0=0x{b0:02X} uses reserved kind 10")
        seglen = 1 + (kind == 1) + k
        if i + seglen > size:
            raise ValueError(f"offset {i}: truncated segment")
        if i // PKT_SIZE != (i + seglen - 1) // PKT_SIZE:
            straddle += 1
        p = i + 1
        if kind == 1:
            v = data[p]
            p += 1
        else:
            v = 0 if kind == 0 else 255
        n = 0
        for _ in range(k):
            n = (n << 8) | data[p]
            p += 1
        n = (n << 4) | (b0 & 0x0F)
        if n:
            values.append(v)
            lengths.append(n)
        i += seglen
    return np.array(values, dtype=np.uint8), np.array(lengths, dtype=np.int64), straddle


def _convert_layer(raw: bytes, is_rle: bool, width: int, height: int) -> tuple[bytes, bytes]:
    """One .sl1 layer file -> (PNG bytes, FPGA RLE bytes). Runs in a worker thread."""
    from PIL import Image

    from .prz_decoder import _rle_decode_layer

    if is_rle:
        gray = _rle_decode_layer(raw, width, height)
    else:
        with Image.open(io.BytesIO(raw)) as im:
            gray = np.asarray(im.convert("L"))
    png = io.BytesIO()
    Image.fromarray(gray).save(png, format="PNG", compress_level=6)
    return png.getvalue(), encode_layer(gray)


def sl1_to_fpga_zip(sl1_path: Path, out_path: Path, workers: int | None = None) -> int:
    """Write every .sl1 layer as png/NNNNN.png + rle/NNNNN.rle into out_path.

    Layers are converted in a thread pool (zlib and numpy release the GIL);
    at most 2×workers full-size bitmaps are in flight. Returns the layer
    count. Raises ValueError when the .sl1 carries no display resolution.
    """
    import os
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor

    from .prz_decoder import sl1_display_resolution
    from .prz_encoder import sl1_layer_names

    workers = workers or min(8, os.cpu_count() or 1)
    with zipfile.ZipFile(sl1_path) as zf:
        res = sl1_display_resolution(zf)
        if res is None:
            raise ValueError("cannot determine layer resolution from prusaslicer.ini")
        width, height = res
        names = sl1_layer_names(zf.namelist())

        tmp_path = Path(str(out_path) + ".part")
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_STORED) as oz, \
                ThreadPoolExecutor(max_workers=workers) as pool:
            pending: deque = deque()

            def write_oldest():
                i, fut = pending.popleft()
                png, rle = fut.result()
                oz.writestr(f"png/{i:05d}.png", png)
                oz.writestr(f"rle/{i:05d}.rle", rle)

            for i, name in enumerate(names):
                raw = zf.read(name)
                pending.append((i, pool.submit(
                    _convert_layer, raw, name.endswith(".rle"), width, height)))
                if len(pending) >= 2 * workers:
                    write_oldest()
            while pending:
                write_oldest()
            oz.writestr("manifest.json", json.dumps({
                "width": width,
                "height": height,
                "layers": len(names),
                "packet_size": PKT_SIZE,
                "format": "FPGA RLE (FPGA通信协议 §4), 8-bit grey, row-major",
            }, ensure_ascii=False, indent=2))
        tmp_path.replace(out_path)
    return len(names)
