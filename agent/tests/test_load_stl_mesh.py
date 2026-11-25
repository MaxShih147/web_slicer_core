"""intraoral-scan-confirm-perf, spec auto-process-performance:
"confirm-model-type 的 numpy 讀檔不得改變 mesh" (design D1).

load_stl_mesh() must give the same mesh as load_trimesh() (trimesh.load,
process=True): vertices, faces and face_normals element-for-element, order
included. Inputs the numpy reader cannot take go to load_trimesh unchanged.
"""

import numpy as np
import trimesh

from agent import sla_operations, stl_io


def _soup(mesh: trimesh.Trimesh) -> np.ndarray:
    return mesh.vertices[mesh.faces].astype(np.float32)


def _write_soup(path, tris):
    tris = np.asarray(tris, dtype=np.float32)
    stl_io.write_binary_stl(path, tris.reshape(-1, 3), np.arange(len(tris) * 3).reshape(-1, 3))
    return path


def _assert_same_mesh(got: trimesh.Trimesh, ref: trimesh.Trimesh):
    assert np.array_equal(got.vertices, ref.vertices)
    assert np.array_equal(got.faces, ref.faces)
    assert np.array_equal(got.face_normals, ref.face_normals)


class TestBinaryMatchesLoadTrimesh:
    def test_closed_mesh(self, tmp_path):
        path = _write_soup(tmp_path / "a.stl", _soup(trimesh.creation.icosphere(3)))
        _assert_same_mesh(stl_io.load_stl_mesh(path), sla_operations.load_trimesh(path))

    def test_open_mesh(self, tmp_path):
        tris = _soup(trimesh.creation.icosphere(3))[40:]  # a hole: open boundary
        path = _write_soup(tmp_path / "a.stl", tris)
        _assert_same_mesh(stl_io.load_stl_mesh(path), sla_operations.load_trimesh(path))

    def test_nan_duplicate_and_degenerate_faces(self, tmp_path):
        tris = _soup(trimesh.creation.icosphere(3))
        tris = np.concatenate([tris, tris[:10], tris[:5][:, [0, 0, 1]]])
        tris[3, 1, 2] = np.nan
        tris[7, 0, 0] = np.inf
        np.random.default_rng(0).shuffle(tris)
        path = _write_soup(tmp_path / "a.stl", tris)
        _assert_same_mesh(stl_io.load_stl_mesh(path), sla_operations.load_trimesh(path))

    def test_file_normals_are_ignored_like_trimesh(self, tmp_path):
        """Normals written in the file are wrong on purpose: trimesh recomputes
        them from the vertices, and so must the numpy path."""
        path = _write_soup(tmp_path / "a.stl", _soup(trimesh.creation.box()))
        data = bytearray(path.read_bytes())
        n = int.from_bytes(data[80:84], "little")
        for i in range(n):
            off = 84 + i * 50
            data[off:off + 12] = np.array([0.0, 0.0, 1.0], dtype="<f4").tobytes()
        path.write_bytes(bytes(data))
        _assert_same_mesh(stl_io.load_stl_mesh(path), sla_operations.load_trimesh(path))


class TestFallsBackToLoadTrimesh:
    """What the binary reader turns down is load_trimesh's to handle, as before."""

    def _spy(self, monkeypatch):
        calls = []
        real = sla_operations.load_trimesh

        def spy(path):
            calls.append(path)
            return real(path)

        monkeypatch.setattr(sla_operations, "load_trimesh", spy)
        return calls

    def test_ascii_stl(self, tmp_path, monkeypatch):
        path = tmp_path / "a.stl"
        trimesh.creation.box().export(str(path), file_type="stl_ascii")
        calls = self._spy(monkeypatch)
        got = stl_io.load_stl_mesh(path)
        assert calls == [path]
        _assert_same_mesh(got, sla_operations.load_trimesh(path))

    def test_binary_with_trailing_bytes(self, tmp_path, monkeypatch):
        path = _write_soup(tmp_path / "a.stl", _soup(trimesh.creation.box()))
        path.write_bytes(path.read_bytes() + b"\x00" * 37)
        calls = self._spy(monkeypatch)
        try:  # trimesh rejects the length mismatch; that is load_trimesh's call
            stl_io.load_stl_mesh(path)
        except Exception:
            pass
        assert calls == [path]

    def test_zero_faces_raises_like_load_trimesh(self, tmp_path, monkeypatch):
        """84-byte header with n=0: load_trimesh decides, error or empty mesh."""
        path = tmp_path / "a.stl"
        path.write_bytes(b"\x00" * 84)
        calls = self._spy(monkeypatch)
        try:
            got = stl_io.load_stl_mesh(path)
        except Exception:
            got = None
        assert calls == [path]
        if got is not None:
            assert len(got.faces) == 0
