"""Models for the error cases of clarify-model-error-causes, built in code.

Never load a file from test-models/ here: those are patient data.
"""
import struct

import numpy as np
import trimesh


def _stl(mesh) -> bytes:
    return mesh.export(file_type="stl")


def _box(x, y, z, bottom=0.0):
    mesh = trimesh.creation.box(extents=[x, y, z])
    mesh.apply_translation([0, 0, z / 2 + bottom])
    return mesh


def _fine(mesh):
    return mesh.subdivide().subdivide().subdivide()


def _open_box(x, y, z):
    """A box without its bottom, like a scan with an open base."""
    mesh = _fine(_box(x, y, z))
    mesh.update_faces(mesh.face_normals[:, 2] > -0.5)
    mesh.remove_unreferenced_vertices()
    return mesh


def _cracked_box():
    """One vertex split by 0.00003 mm: open as read, closed once vertices merge."""
    mesh = _box(20, 20, 20)
    vertices, faces = mesh.vertices.copy(), mesh.faces.copy()
    vertices = np.vstack([vertices, vertices[faces[0, 0]] + [3e-5, 0, 0]])
    faces[0, 0] = len(vertices) - 1
    return trimesh.Trimesh(vertices, faces, process=False)


def _three_faces_on_one_edge():
    return trimesh.Trimesh(
        [[0, 0, 0], [5, 0, 0], [0, 5, 0], [0, 0, 5], [0, -5, 0]],
        [[0, 1, 2], [0, 1, 3], [0, 1, 4]],
        process=False,
    )


def _sphere():
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=8)
    mesh.apply_translation([0, 0, 20])
    return mesh


SHAPES = {
    "sphere": lambda: _stl(_sphere()),
    "empty": lambda: b"\0" * 80 + struct.pack("<I", 0),
    "truncated": lambda: _stl(_sphere())[:-120],
    "not_stl": lambda: b"hello world",
    "closed_box": lambda: _stl(_fine(_box(20, 20, 20))),
    "open_box": lambda: _stl(_open_box(20, 20, 20)),
    "cracked_box": lambda: _stl(_cracked_box()),
    "box_3mm": lambda: _stl(_box(3, 3, 3)),
    "box_10mm": lambda: _stl(_box(10, 10, 10)),
    "box_2mm_inside": lambda: _stl(_box(2, 2, 2, 3)),
    "box_30mm_around": lambda: _stl(_box(30, 30, 30, -5)),
    "box_130mm": lambda: _stl(_box(130, 20, 5)),
    "sheet_0.01mm": lambda: _stl(_box(10, 10, 0.01)),
    "zero_area": lambda: _stl(
        trimesh.Trimesh([[0, 0, 0], [1, 0, 0], [2, 0, 0]], [[0, 1, 2]], process=False)
    ),
    "three_faces_one_edge": lambda: _stl(_three_faces_on_one_edge()),
    "base": lambda: _stl(_box(60, 50, 25)),
    "base_narrow": lambda: _stl(_box(60, 20, 20)),
    "base_open": lambda: _stl(_open_box(60, 50, 25)),
}


def shape(name: str) -> bytes:
    return SHAPES[name]()
