"""intraoral-scan-confirm-perf, spec auto-process-performance:
"STL 讀檔的 numpy 路徑不得改變 mesh" (design D1).

load_trimesh() reads a binary STL with numpy and welds it with
stl_io.merge_triangle_vertices. The result must equal what
trimesh.load(path) (process=True) gives: vertices, faces and face_normals
element-for-element, order included. Anything the binary reader turns down
(ASCII, length mismatch, zero faces) still goes to trimesh.load.
"""

import numpy as np
import pytest
import trimesh

from agent import sla_operations, stl_io


def _reference(path) -> trimesh.Trimesh:
    """What load_trimesh() returned before the numpy path: trimesh.load as is."""
    mesh = trimesh.load(str(path))
    if isinstance(mesh, trimesh.Scene):
        mesh = trimesh.util.concatenate(mesh.dump())
    return mesh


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


@pytest.fixture
def trimesh_load_calls(monkeypatch):
    """Counts trimesh.load calls made by load_trimesh."""
    calls = []
    real = trimesh.load

    def spy(*args, **kwargs):
        calls.append(args[0] if args else kwargs.get("file_obj"))
        return real(*args, **kwargs)

    monkeypatch.setattr(trimesh, "load", spy)
    return calls


def _binary_cases(tmp_path):
    sphere = _soup(trimesh.creation.icosphere(3))
    messy = np.concatenate([sphere, sphere[:10], sphere[:5][:, [0, 0, 1]]])
    messy[3, 1, 2] = np.nan
    messy[7, 0, 0] = np.inf
    np.random.default_rng(0).shuffle(messy)
    yield "closed", _write_soup(tmp_path / "closed.stl", sphere)
    yield "open", _write_soup(tmp_path / "open.stl", sphere[40:])
    yield "nan_duplicate_degenerate", _write_soup(tmp_path / "messy.stl", messy)

    # Wrong normals in the file: trimesh keeps or recomputes them by its own
    # rule, and the numpy path must hand them over so the same rule applies.
    path = _write_soup(tmp_path / "normals.stl", _soup(trimesh.creation.box()))
    data = bytearray(path.read_bytes())
    for i in range(int.from_bytes(data[80:84], "little")):
        off = 84 + i * 50
        data[off:off + 12] = np.array([0.0, 0.0, 1.0], dtype="<f4").tobytes()
    path.write_bytes(bytes(data))
    yield "wrong_file_normals", path


class TestBinaryStl:
    def test_binary_stl_does_not_go_through_trimesh_load(self, tmp_path, trimesh_load_calls):
        path = _write_soup(tmp_path / "a.stl", _soup(trimesh.creation.icosphere(3)))
        sla_operations.load_trimesh(path)
        assert trimesh_load_calls == []

    def test_mesh_equals_trimesh_load(self, tmp_path):
        for name, path in _binary_cases(tmp_path):
            got = sla_operations.load_trimesh(path)
            _assert_same_mesh(got, _reference(path))


class TestOtherFilesStillUseTrimeshLoad:
    def test_ascii_stl(self, tmp_path, trimesh_load_calls):
        path = tmp_path / "a.stl"
        trimesh.creation.box().export(str(path), file_type="stl_ascii")
        got = sla_operations.load_trimesh(path)
        assert len(trimesh_load_calls) == 1
        _assert_same_mesh(got, _reference(path))

    def test_binary_with_trailing_bytes(self, tmp_path, trimesh_load_calls):
        path = _write_soup(tmp_path / "a.stl", _soup(trimesh.creation.box()))
        path.write_bytes(path.read_bytes() + b"\x00" * 37)
        try:  # trimesh rejects the length mismatch; that is trimesh's call
            sla_operations.load_trimesh(path)
        except Exception:
            pass
        assert len(trimesh_load_calls) == 1

    def test_zero_faces(self, tmp_path, trimesh_load_calls):
        path = tmp_path / "a.stl"
        path.write_bytes(b"\x00" * 84)
        try:
            got = sla_operations.load_trimesh(path)
        except Exception:
            got = None
        assert len(trimesh_load_calls) == 1
        if got is not None:
            assert len(got.faces) == 0
