"""The drill-hole keep-out: finding the wall, and dropping the heads on it.

Built on a synthetic guide rather than a patient model - a slab with a bore
through it, where the right answer is known rather than measured. The real
guides are what the numbers in guide_hole_keepout's own docstring came from, and
they are patient data that cannot live in a repository.
"""

import math

import numpy as np
import pytest

from agent.guide_hole_keepout import (
    drop_points_on_holes,
    keepout_from_mesh,
    move_points_off_holes,
    wall_faces,
)


def slab_with_bore(bore_radius=2.0, half_height=5.0, segments=48, half_width=20.0):
    """A square slab with a vertical bore through it, as triangles.

    Only the bore wall and the slab's two flat faces are built: the outer sides
    are not what any of this looks at, and leaving them off keeps the fixture
    readable. The wall's normals point INWARD, at the axis, which is what marks
    it as a bore rather than an outside surface.
    """
    verts = []
    faces = []

    # The bore wall: a ring of quads, each split into two triangles, wound so
    # the normals face the axis.
    for i in range(segments):
        a = 2 * math.pi * i / segments
        b = 2 * math.pi * (i + 1) / segments
        p0 = [bore_radius * math.cos(a), bore_radius * math.sin(a), -half_height]
        p1 = [bore_radius * math.cos(b), bore_radius * math.sin(b), -half_height]
        p2 = [bore_radius * math.cos(b), bore_radius * math.sin(b), half_height]
        p3 = [bore_radius * math.cos(a), bore_radius * math.sin(a), half_height]
        base = len(verts)
        verts += [p0, p1, p2, p3]
        faces += [[base + 0, base + 2, base + 1], [base + 0, base + 3, base + 2]]

    # The two flat faces, well outside the bore, as something for the measuring
    # to correctly ignore.
    for z, flip in ((half_height, False), (-half_height, True)):
        base = len(verts)
        verts += [
            [-half_width, -half_width, z], [half_width, -half_width, z],
            [half_width, half_width, z], [-half_width, half_width, z],
        ]
        tri = [[base + 0, base + 1, base + 2], [base + 0, base + 2, base + 3]]
        faces += [t[::-1] for t in tri] if flip else tri

    return np.asarray(verts, dtype=np.float32), np.asarray(faces, dtype=np.uint32)


def envelope(radius=6.0, length=40.0):
    """What auto_orient_surg_guide hands over: a loose search envelope.

    Its radius is the end face's OUTER radius and its length a fixed
    max(10r, 40) both ways, so it is deliberately much bigger than the bore -
    the point of the measuring is to find the bore inside it.
    """
    return [{"center": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0],
             "radius": radius, "length": length}]


class TestFindingTheWall:
    def test_takes_the_wall_and_leaves_the_flat_faces(self):
        verts, faces = slab_with_bore(segments=48)
        idx = wall_faces(verts, faces, envelope())
        # Two triangles per segment of wall, and not one of the four flat ones.
        assert len(idx) == 96
        assert set(idx) == set(range(96))

    def test_finds_nothing_in_a_solid_slab(self):
        # No inward-facing wall anywhere: there is no hole, so there is nothing
        # to keep off. Guessing one would carve supports out of a sound model.
        verts, faces = slab_with_bore()
        assert len(wall_faces(verts, faces[96:], envelope())) == 0

    def test_finds_nothing_without_an_envelope_to_look_in(self):
        verts, faces = slab_with_bore()
        assert len(wall_faces(verts, faces, [])) == 0

    def test_finds_nothing_for_an_envelope_with_no_axis(self):
        verts, faces = slab_with_bore()
        broken = [{"center": [0, 0, 0], "axis": [0, 0, 0], "radius": 6.0, "length": 40.0}]
        assert len(wall_faces(verts, faces, broken)) == 0

    def test_finds_a_tilted_wall_along_its_own_axis(self):
        verts, faces = slab_with_bore()
        angle = math.radians(30)
        rot = np.array([
            [1, 0, 0],
            [0, math.cos(angle), -math.sin(angle)],
            [0, math.sin(angle), math.cos(angle)],
        ])
        tilted = (rot @ verts.T).T.astype(np.float32)
        env = [{"center": [0.0, 0.0, 0.0],
                "axis": [float(x) for x in rot @ np.array([0.0, 0.0, 1.0])],
                "radius": 6.0, "length": 40.0}]
        assert len(wall_faces(tilted, faces, env)) == 96

    def test_a_wall_of_a_few_stray_facets_is_not_a_hole(self):
        # Eight faces is noise the envelope happened to catch, not a bore.
        verts, faces = slab_with_bore(segments=4)
        assert len(wall_faces(verts, faces, envelope())) == 0


class TestWhatCountsAsOnAHole:
    @pytest.fixture
    def keepout(self):
        verts, faces = slab_with_bore(bore_radius=2.0, half_height=5.0)
        return keepout_from_mesh(verts, faces, envelope(), margin=0.5)

    def test_there_is_no_keep_out_without_a_hole(self):
        verts, faces = slab_with_bore()
        assert keepout_from_mesh(verts, faces[96:], envelope(), margin=0.5) is None

    def test_reports_what_it_was_built_from(self, keepout):
        assert keepout.face_count == 96
        assert keepout.margin == pytest.approx(0.5)

    def test_a_point_on_the_wall_is_on_a_hole(self, keepout):
        assert keepout.are_on_a_hole([[2.0, 0.0, 0.0]])[0]

    def test_a_point_on_the_rim_circle_is_on_a_hole(self, keepout):
        # The rim is where the wall meets the outside - the patch's own
        # boundary, so it needs no separate description.
        assert keepout.are_on_a_hole([[2.0, 0.0, 5.0]])[0]

    def test_a_point_within_the_margin_of_the_wall_is_on_a_hole(self, keepout):
        assert keepout.are_on_a_hole([[2.4, 0.0, 0.0]])[0]
        assert not keepout.are_on_a_hole([[2.6, 0.0, 0.0]])[0]

    def test_a_point_just_past_the_rim_is_on_a_hole(self, keepout):
        # Just outside the opening, which is where the head the report came
        # from was sitting - 0.2mm off a wall.
        assert keepout.are_on_a_hole([[2.0, 0.0, 5.4]])[0]
        assert not keepout.are_on_a_hole([[2.0, 0.0, 5.6]])[0]

    def test_a_point_out_in_the_slab_is_not(self, keepout):
        assert not keepout.are_on_a_hole([[10.0, 0.0, 0.0]])[0]

    def test_a_point_well_above_the_slab_is_not(self, keepout):
        assert not keepout.are_on_a_hole([[0.0, 0.0, 20.0]])[0]

    def test_takes_a_whole_list_at_once(self, keepout):
        mask = keepout.are_on_a_hole([[2.0, 0, 0], [10.0, 0, 0], [2.0, 0, 5.0]])
        assert list(mask) == [True, False, True]

    def test_has_nothing_to_say_about_an_empty_list(self, keepout):
        assert len(keepout.are_on_a_hole([])) == 0


class TestDroppingPoints:
    @pytest.fixture
    def keepout(self):
        verts, faces = slab_with_bore(bore_radius=2.0, half_height=5.0)
        return keepout_from_mesh(verts, faces, envelope(), margin=0.5)

    def document(self, *positions):
        return {
            "model_fingerprint": {"face_count": 104, "vertex_checksum": "abc"},
            "points": [{"pos": list(p), "type": "island"} for p in positions],
        }

    def test_drops_the_heads_on_the_hole_and_keeps_the_rest(self, keepout):
        doc = self.document((2, 0, 0), (10, 0, 0), (2, 0, 5), (-10, 4, 2))
        out, dropped = drop_points_on_holes(doc, keepout)

        assert dropped == 2
        assert [p["pos"] for p in out["points"]] == [[10, 0, 0], [-10, 4, 2]]

    def test_keeps_the_fingerprint_so_the_engine_still_takes_the_list(self, keepout):
        # The engine refuses a point list that does not belong to the model it
        # was given. A filtered list still belongs to it.
        doc = self.document((2, 0, 0), (10, 0, 0))
        out, _ = drop_points_on_holes(doc, keepout)
        assert out["model_fingerprint"] == doc["model_fingerprint"]

    def test_leaves_the_document_alone_when_nothing_is_on_a_hole(self, keepout):
        doc = self.document((10, 0, 0), (-10, 4, 2))
        out, dropped = drop_points_on_holes(doc, keepout)

        assert dropped == 0
        assert out is doc

    def test_leaves_the_document_alone_when_there_is_no_keep_out(self):
        doc = self.document((2, 0, 0))
        out, dropped = drop_points_on_holes(doc, None)

        assert dropped == 0
        assert out is doc

    def test_has_nothing_to_do_for_an_empty_list(self, keepout):
        out, dropped = drop_points_on_holes({"points": []}, keepout)
        assert dropped == 0
        assert out["points"] == []


class TestMovingPointsOffHoles:
    """A head on a hole is slid clear, not deleted.

    Deleting worked and cost too much: head counts fell one for one (48 to 42 on
    one guide) because the filtered list is handed to the engine as final, and a
    hole's opening is a thin edge to leave unsupported.
    """

    @pytest.fixture
    def keepout(self):
        verts, faces = slab_with_bore(bore_radius=2.0, half_height=5.0, half_width=20.0)
        return keepout_from_mesh(verts, faces, envelope(), margin=0.5)

    def document(self, *positions):
        return {
            "model_fingerprint": {"face_count": 104, "vertex_checksum": "abc"},
            "points": [{"pos": list(p), "type": "island"} for p in positions],
        }

    def test_keeps_every_head_and_moves_the_ones_on_a_hole(self, keepout):
        # On the slab's underside, just outside the bore: the shape the measured
        # guides had, where every point found on a hole sat on a face pointing
        # straight down.
        doc = self.document((2.2, 0, -5), (10, 0, -5), (-2.2, 0, -5))
        out, moved, dropped = move_points_off_holes(doc, keepout)

        assert (moved, dropped) == (2, 0)
        assert len(out["points"]) == 3

    def test_leaves_the_moved_head_clear_of_the_hole(self, keepout):
        doc = self.document((2.2, 0, -5))
        out, moved, _ = move_points_off_holes(doc, keepout)

        assert moved == 1
        assert not keepout.are_on_a_hole([out["points"][0]["pos"]])[0]

    def test_moves_it_no_further_than_it_has_to(self, keepout):
        doc = self.document((2.2, 0, -5))
        out, _, _ = move_points_off_holes(doc, keepout)

        before = np.array([2.2, 0, -5]); after = np.array(out["points"][0]["pos"])
        # Just clear of the margin, not flung across the model.
        assert np.linalg.norm(after - before) < 1.5

    def test_keeps_everything_else_about_the_head(self, keepout):
        doc = self.document((2.2, 0, -5))
        doc["points"][0]["head_front_radius"] = 0.33
        out, _, _ = move_points_off_holes(doc, keepout)

        assert out["points"][0]["head_front_radius"] == 0.33
        assert out["points"][0]["type"] == "island"

    def test_keeps_the_fingerprint(self, keepout):
        doc = self.document((2.2, 0, -5))
        out, _, _ = move_points_off_holes(doc, keepout)
        assert out["model_fingerprint"] == doc["model_fingerprint"]

    def test_leaves_the_document_alone_when_nothing_is_on_a_hole(self, keepout):
        doc = self.document((10, 0, -5), (-10, 4, -5))
        out, moved, dropped = move_points_off_holes(doc, keepout)

        assert (moved, dropped) == (0, 0)
        assert out is doc

    def test_leaves_the_document_alone_without_a_keep_out(self):
        doc = self.document((2.2, 0, -5))
        out, moved, dropped = move_points_off_holes(doc, None)

        assert (moved, dropped) == (0, 0)
        assert out is doc

    def test_drops_a_head_with_nowhere_to_go(self, keepout):
        # Halfway up the bore wall: every direction across THAT surface is still
        # the wall, and the openings are further off than the search reaches.
        # Dropping it is the old behaviour, kept for exactly this case.
        doc = self.document((2.0, 0.0, 0.0))
        out, moved, dropped = move_points_off_holes(doc, keepout)

        assert (moved, dropped) == (0, 1)
        assert out["points"] == []

    def test_a_point_in_mid_air_down_the_bore_is_not_its_business(self, keepout):
        # The test is a distance to the hole's SURFACE, and the middle of a 2mm
        # bore is 2mm from it. That is not an oversight: a support point sits on
        # the model surface by construction, so there is no interior case - and
        # pretending otherwise is what every attempt at a fitted cylinder was
        # really failing at.
        doc = self.document((0.0, 0.0, 0.0))
        out, moved, dropped = move_points_off_holes(doc, keepout)

        assert (moved, dropped) == (0, 0)
        assert out is doc


class TestTheSettingReachesTheOperation:
    """The two settings have to survive the trip and stay out of the INI.

    Both halves have bitten before in other hands: a field the config intake
    drops never reaches the code that reads it, and a field that DOES reach the
    INI fails the whole run - the CLI refuses an option it does not know.
    """

    def test_the_config_intake_carries_both(self):
        from agent.api_v2 import _convert_v2_config_to_sla

        config = _convert_v2_config_to_sla({
            "layer_height": 0.05,
            "support_avoid_guide_holes": False,
            "support_guide_hole_margin": 0.9,
        })
        assert config.support_avoid_guide_holes is False
        assert config.support_guide_hole_margin == pytest.approx(0.9)

    def test_the_keep_out_is_off_unless_it_is_asked_for(self):
        # One-click processing asks for it, for a surgical guide. A caller
        # growing supports on their own gets what they asked for and nothing
        # taken away, so the default cannot be "on".
        from agent.api_v2 import _convert_v2_config_to_sla

        config = _convert_v2_config_to_sla({"layer_height": 0.05})
        assert config.support_avoid_guide_holes is False
        assert config.support_guide_hole_margin == pytest.approx(0.5)

    def test_neither_is_written_into_the_engine_config(self, tmp_path):
        from agent.models import SLAConfig
        from agent.sla_operations import generate_config_ini

        ini = tmp_path / "config.ini"
        generate_config_ini(SLAConfig(), ini)
        text = ini.read_text()

        assert "support_avoid_guide_holes" not in text
        assert "support_guide_hole_margin" not in text
        # And the rest of the config is still there, so the exclusion is not
        # quietly dropping everything.
        assert "support_head_front_diameter" in text
        assert "printer_technology = SLA" in text


class TestNothingHappensWhenItShouldNot:
    """The setting off, or no holes found, must cost nothing at all.

    Run with asyncio.run rather than pytest-asyncio: one coroutine is not worth
    a test dependency this project does not already have.
    """

    def _run(self, tmp_path, **config_kwargs):
        import asyncio

        from agent.models import SLAConfig
        from agent.sla_operations import keep_supports_out_of_guide_holes

        (tmp_path / "input").mkdir(exist_ok=True)
        # A loop of its own, closed again: asyncio.run reaches for the thread's
        # current loop policy, which something else in this suite has already
        # had its way with.
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(keep_supports_out_of_guide_holes(
                tmp_path, SLAConfig(**config_kwargs), tmp_path / "input" / "model.stl"
            ))
        finally:
            loop.close()

    def test_the_setting_off_skips_everything(self, tmp_path):
        # Not even the mesh is read: the input file named below does not exist,
        # and the call still returns rather than raising. That is the proof that
        # a model which is not a guide pays nothing for this feature.
        assert self._run(tmp_path, support_avoid_guide_holes=False) == {"applied": False}


class TestFindingEveryHole:
    """drill_cylinders_for_keepout finds the holes the orientation path drops.

    The orientation path wants the ONE end face that settles the drill
    direction, so it also demands connection edges onto perpendicular walls -
    a test a hole opening onto a slot can fail. On 王月境 I15,I16 stent.stl that
    left the second of two holes undetected and support heads sitting 0.2mm off
    its rim.

    The evidence for the fix is a sweep of real guides, which cannot live here:
    oriented as supports are grown, across 16 of them it found more holes on 3,
    the same number on 13, and fewer on none. What is testable without patient
    data are the guards - a synthetic slab is too coarsely tessellated to grow
    the flat patches the real detector needs, so a bore fixture would assert
    nothing about the detection itself.
    """

    def test_finds_nothing_in_an_empty_mesh(self):
        from agent.auto_orient_surg_guide import drill_cylinders_for_keepout

        empty = np.zeros((0, 3), dtype=np.float32)
        assert drill_cylinders_for_keepout(empty, np.zeros((0, 3), dtype=np.uint32)) == []

    def test_finds_nothing_in_a_solid_slab(self):
        from agent.auto_orient_surg_guide import drill_cylinders_for_keepout

        # No hole anywhere: the scanline stage has nothing to report, so no
        # amount of flat patch is a drill hole.
        verts, faces = slab_with_bore()
        assert drill_cylinders_for_keepout(verts, faces[96:]) == []

    def test_rejects_an_end_face_that_does_not_point_along_the_axis(self):
        # The slab's flat faces are two triangles each, too few to be a
        # candidate, so there is no drill direction either and nothing may be
        # found. What a sideways opening does beside a real hole is in
        # TestATiltedGuide.
        from agent.auto_orient_surg_guide import drill_cylinders_for_keepout

        verts, faces = slab_with_bore()
        on_its_side = verts[:, [2, 1, 0]].astype(np.float32)
        assert drill_cylinders_for_keepout(on_its_side, faces) == []


def sleeve(bore=3.0, outer=5.0, tilt=0.0, at=(0.0, 0.0, 0.0)):
    """A drill sleeve, its axis tilted from Z about X. The real detector finds
    both its end faces."""
    import trimesh

    tube = trimesh.creation.cylinder(radius=outer, height=6.0, sections=96).difference(
        trimesh.creation.cylinder(radius=bore, height=8.0, sections=96)
    )
    tube.apply_transform(trimesh.transformations.rotation_matrix(math.radians(tilt), [1, 0, 0]))
    tube.apply_translation(at)
    return tube


def arrays(*meshes):
    import trimesh

    whole = trimesh.util.concatenate(list(meshes))
    return np.asarray(whole.vertices, np.float32), np.asarray(whole.faces, np.uint32)


def tilts(cylinders):
    """Each cylinder's angle from Z, in whole degrees."""
    return sorted(round(math.degrees(math.acos(min(1.0, abs(c["axis"][2]))))) for c in cylinders)


class TestATiltedGuide:
    """The user can turn a guide by hand after it was oriented. Judged by Z
    alone, every hole past about 26 degrees was missed and supports grew in it.
    """

    @pytest.mark.parametrize("tilt", [0, 10, 27, 45, 80])
    def test_both_ends_of_a_hole_are_found_at_any_tilt(self, tilt):
        from agent.auto_orient_surg_guide import find_drill_cylinders_for_keepout

        cylinders, source = find_drill_cylinders_for_keepout(*arrays(sleeve(tilt=tilt)))
        assert tilts(cylinders) == [tilt, tilt]
        assert source == "edges"
        # The two ends face opposite ways: only the line of the axis counts.
        assert np.dot(cylinders[0]["axis"], cylinders[1]["axis"]) == pytest.approx(-1.0, abs=1e-3)

    @pytest.mark.parametrize("tilt", [0, 40])
    def test_an_opening_across_the_drill_direction_is_not_a_hole(self, tilt):
        from agent.auto_orient_surg_guide import drill_cylinders_for_keepout

        # Two holes side by side, and an opening square to them. At 40 degrees
        # that opening stands 50 degrees off Z.
        guide = arrays(sleeve(tilt=tilt), sleeve(tilt=tilt, at=(20, 0, 0)),
                       sleeve(tilt=tilt - 90, at=(40, 0, 0)))
        assert tilts(drill_cylinders_for_keepout(*guide)) == [tilt] * 4

    def test_a_hole_along_z_is_kept_whatever_the_drill_direction(self):
        from agent.auto_orient_surg_guide import drill_cylinders_for_keepout

        # Two holes settle the drill direction 60 degrees off Z. The third is
        # upright, so it was found before the direction was looked at.
        guide = arrays(sleeve(tilt=60), sleeve(tilt=60, at=(20, 0, 0)), sleeve(at=(40, 0, 0)))
        assert tilts(drill_cylinders_for_keepout(*guide)) == [0, 0, 60, 60, 60, 60]

    def test_the_larger_end_faces_settle_it_when_no_face_passes_the_edge_test(self, monkeypatch):
        import agent.auto_orient_surg_guide as sg

        monkeypatch.setattr(sg, "_is_drill_patch_by_edges", lambda *a, **k: False)
        # The smaller opening comes first, so taking the first candidate fails.
        guide = arrays(sleeve(bore=2.5, outer=3.5, tilt=-50, at=(20, 0, 0)), sleeve(tilt=40))
        cylinders, source = sg.find_drill_cylinders_for_keepout(*guide)
        assert tilts(cylinders) == [40, 40]
        assert source == "area_vote"

    def test_no_candidate_means_no_hole_and_no_direction(self):
        from agent.auto_orient_surg_guide import find_drill_cylinders_for_keepout

        assert find_drill_cylinders_for_keepout(*slab_with_bore()) == ([], "none")

    def test_the_mesh_is_prepared_once_and_each_patch_scanned_once(self, monkeypatch):
        import agent.auto_orient_surg_guide as sg

        calls = {"_weld_and_build": 0, "_grow_patches": 0}
        scanned = []

        def counted(name):
            real = getattr(sg, name)

            def run(*args):
                calls[name] += 1
                return real(*args)

            return run

        real_scan = sg._patch_has_hole_by_scanlines
        for name in calls:
            monkeypatch.setattr(sg, name, counted(name))
        monkeypatch.setattr(
            sg, "_patch_has_hole_by_scanlines",
            lambda mesh, P, ex, ey: scanned.append(P.id) or real_scan(mesh, P, ex, ey),
        )
        assert len(sg.drill_cylinders_for_keepout(*arrays(sleeve(tilt=30)))) == 2
        assert calls == {"_weld_and_build": 1, "_grow_patches": 1}
        assert len(scanned) == len(set(scanned)) >= 2

    @pytest.mark.parametrize("source", ["edges", "area_vote", "none"])
    def test_the_job_record_says_where_the_direction_came_from(self, tmp_path, monkeypatch, source):
        import asyncio
        from types import SimpleNamespace

        import trimesh

        import agent.auto_orient_surg_guide as sg
        from agent import sla_operations
        from agent.models import SLAConfig

        (tmp_path / "input").mkdir()
        model = trimesh.creation.box((20, 20, 5)) if source == "none" else sleeve(tilt=30)
        model.export(tmp_path / "input" / "model.stl")
        if source == "area_vote":
            monkeypatch.setattr(sg, "_is_drill_patch_by_edges", lambda *a, **k: False)

        async def no_engine(*args, **kwargs):
            return SimpleNamespace(success=False)

        monkeypatch.setattr(sla_operations, "export_support_points", no_engine)
        loop = asyncio.new_event_loop()
        try:
            report = loop.run_until_complete(sla_operations.keep_supports_out_of_guide_holes(
                tmp_path, SLAConfig(support_avoid_guide_holes=True), tmp_path / "input" / "model.stl"
            ))
        finally:
            loop.close()
        assert report["drill_axis_source"] == source
        assert report["holes"] == (0 if source == "none" else 2)
