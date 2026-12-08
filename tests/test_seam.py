"""Tests for native-frame reel seams with a second repeating rhythm."""

import json
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from framecadence.exchange import decode_project, encode_project, load_project
from framecadence.mapping import Timeline, field_at, parity_at
from framecadence.pixels import render
from framecadence.session import Session
from framecadence.conform.project import (Project, Reel, Seam, Shot, validate,
                                          remove_reel_seam, set_reel_seam)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def expanded_oracle(reel):
    """Independent reading of the seam spec.

    Frame numbers stay contiguous. Before the anchor the original cycle runs;
    from the anchor frame the new cycle restarts at its head count. Physical
    parity alternates over the global field chain for the whole strip.
    """
    fields = []
    for frame in range(reel.frames):
        if reel.seam is not None and frame >= reel.seam.at:
            cycle = reel.seam.cadence
            count = cycle[(frame - reel.seam.at) % len(cycle)] if cycle else 1
        else:
            cycle = reel.cadence
            count = cycle[frame % len(cycle)] if cycle else 1
        for occurrence in range(1, count + 1):
            unit = len(fields)
            top = (unit % 2 == 0) == (reel.first == "top")
            fields.append((frame, unit, occurrence, "top" if top else "bottom"))
    return fields


class SeamResolutionTests(unittest.TestCase):
    def setUp(self):
        self.reel = Reel("R", "Joined", F(24), 12, "amber", 1,
                         cadence=(2, 3), first="top",
                         seam=Seam(at=6, cadence=(3, 2)))

    def test_piecewise_unit_count_and_continuous_frame_numbers(self):
        self.assertEqual(self.reel.units, 30)
        expected = expanded_oracle(self.reel)
        self.assertEqual(len(expected), 30)
        # Native film cell numbers run 0..11 without restarting at the seam.
        self.assertEqual(sorted({row[0] for row in expected}), list(range(12)))

    def test_field_at_matches_piecewise_oracle(self):
        for frame, unit, occurrence, parity in expanded_oracle(self.reel):
            got = field_at(self.reel, unit)
            self.assertEqual((got.frame, got.unit, got.occurrence, got.parity),
                             (frame, unit, occurrence, parity))

    def test_ticks_before_seam_are_unchanged(self):
        head = Reel("H", "Head", F(24), 6, "amber", 1, cadence=(2, 3), first="top")
        self.assertEqual(head.units, 15)
        for unit in range(15):
            old = field_at(head, unit)
            new = field_at(self.reel, unit)
            self.assertEqual((new.frame, new.occurrence, new.parity),
                             (old.frame, old.occurrence, old.parity))

    def test_after_seam_counts_from_new_rhythm_head(self):
        first_tail = field_at(self.reel, 15)
        self.assertEqual((first_tail.frame, first_tail.occurrence), (6, 1))
        self.assertEqual([field_at(self.reel, u).occurrence for u in range(15, 18)],
                         [1, 2, 3])
        self.assertEqual([field_at(self.reel, u).frame for u in range(15, 20)],
                         [6, 6, 6, 7, 7])

    def test_physical_field_parity_is_continuous_across_seam(self):
        for unit in range(self.reel.units):
            self.assertEqual(field_at(self.reel, unit).parity, parity_at(self.reel, unit))
        # Unit 14 is the last head field (even -> top); unit 15 is the first
        # new-rhythm field and must inherit the next alternating parity.
        self.assertEqual([field_at(self.reel, u).parity for u in (14, 15, 16)],
                         ["top", "bottom", "top"])
        bottom_first = replace(self.reel, first="bottom")
        self.assertEqual([field_at(bottom_first, u).parity for u in (0, 1, 14, 15)],
                         ["bottom", "top", "bottom", "top"])

    def test_partial_cycle_tail_rules_apply_per_region(self):
        reel = replace(self.reel, seam=Seam(at=7, cadence=(2, 3)))
        # Head: 7 frames of [2,3] -> 3 full cycles (15) + first count (2) = 17.
        # Tail: 5 frames of [2,3] -> 2 full cycles (10) + first count (2) = 12.
        self.assertEqual(reel.units, 29)
        expected = expanded_oracle(reel)
        self.assertEqual(len(expected), reel.units)
        for frame, unit, occurrence, parity in expected:
            got = field_at(reel, unit)
            self.assertEqual((got.frame, got.occurrence, got.parity),
                             (frame, occurrence, parity))

    def test_blank_new_cycle_is_progressive_tail(self):
        reel = replace(self.reel, seam=Seam(at=10, cadence=()))
        # Head 10 frames of [2,3] = 5 cycles = 25 units; two progressive frames.
        self.assertEqual(reel.units, 27)
        self.assertEqual((field_at(reel, 25).frame, field_at(reel, 25).occurrence), (10, 1))
        self.assertEqual((field_at(reel, 26).frame, field_at(reel, 26).occurrence), (11, 1))
        self.assertEqual(field_at(reel, 25).parity, "bottom")  # global ordinal odd
        self.assertEqual(field_at(reel, 26).parity, "top")

    def test_construction_spellings_and_aliases(self):
        flat = Reel("R", "Flat", F(24), 12, "amber", 1, cadence=(2, 3),
                    seam_frame=6, seam_cadence=(3, 2))
        self.assertEqual(flat.seam, Seam(at=6, cadence=(3, 2)))
        dict_style = Reel("R", "Dict", F(24), 12, "amber", 1, cadence=(2, 3),
                          seam={"at": 6, "cadence": [3, 2]})
        self.assertEqual(dict_style.seam, flat.seam)
        self.assertEqual(Seam(frame=6, cadence=(3, 2)), Seam(at=6, cadence=(3, 2)))
        bare_anchor = Reel("R", "Bare", F(24), 12, "amber", 1, cadence=(2, 3),
                           seam=6, seam_cadence=(3, 2))
        self.assertEqual(bare_anchor.seam, flat.seam)

    def test_json_roundtrip_and_legacy_workfile_shape(self):
        project = Project("seam", F(25), (self.reel,),
                          (Shot("s", "R", F(0), 4, F(1)),))
        validate(project)
        encoded = encode_project(project)
        data = json.loads(encoded)
        self.assertEqual(data["reels"][0]["seam"], {"at": 6, "cadence": [3, 2]})
        self.assertEqual(decode_project(encoded), project)

        legacy = load_project(EXAMPLES / "station.json")
        legacy_encoded = encode_project(legacy)
        self.assertNotIn("seam", json.loads(legacy_encoded)["reels"][0])
        self.assertEqual(decode_project(legacy_encoded), legacy)

    def test_example_seam_project_crosses_the_splice(self):
        project = load_project(EXAMPLES / "seam.json")
        reel = project.reel("S")
        self.assertEqual((reel.seam.at, reel.seam.cadence), (8, (3, 2)))
        timeline = Timeline(project)
        self.assertEqual(timeline.cuts, (6, 12))

        join_start = timeline.sample(6)
        self.assertEqual(join_start.shot_id, "join")
        self.assertEqual([(f.frame, f.parity) for f in join_start.fields],
                         [(7, "top"), (7, "bottom")])

        crossing = timeline.sample(7)
        self.assertEqual([(f.frame, f.parity, f.occurrence) for f in crossing.fields],
                         [(8, "top", 1), (8, "bottom", 2)])

        tail_end = timeline.sample(16)
        self.assertEqual(tail_end.shot_id, "tail")
        self.assertEqual((tail_end.fields[0].frame, tail_end.fields[0].unit), (15, 39))
        self.assertTrue(tail_end.fields[1].synthetic)


class SeamTransactionTests(unittest.TestCase):
    def setUp(self):
        # Head rhythm [2,3] at 24 fps gives a 60 tick/s native rate; a 60 fps
        # program with speed 1 advances exactly one global unit per frame.
        self.reel = Reel("R", "Joined", F(24), 12, "amber", 1,
                         cadence=(2, 3), first="top",
                         seam=Seam(at=6, cadence=(3, 2)))
        # This tail shot ends on unit 26 once the seam moves to frame 4 with a
        # uniform count-2 rhythm (reel units shrink from 30 to 26).
        self.project = Project("seam-edit", F(60), (self.reel,),
                               (Shot("tail", "R", F(25), 2, F(1)),))
        validate(self.project)
        self.session = Session(self.project)

    def test_valid_adjustment_commits_new_interpretation(self):
        candidate = self.session.set_seam("R", 5, (2, 3))
        reel = self.session.project.reel("R")
        self.assertEqual(reel.seam, Seam(at=5, cadence=(2, 3)))
        # Head 5 frames: 12 units; tail 7 frames: 17 units.
        self.assertEqual(reel.units, 29)
        self.assertIs(candidate, self.session.project)
        self.assertIsNot(self.session.project, self.project)

    def test_overflow_adjustment_keeps_original_explanation_and_frames(self):
        timeline = self.session.timeline
        before_samples = [timeline.sample(k) for k in range(self.project.length)]
        before_raster = [render(self.project, sample) for sample in before_samples]

        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.session.adjust_seam("R", 4, (2,))

        # The failed transaction never replaced project or timeline.
        self.assertIs(self.session.project, self.project)
        self.assertIs(self.session.timeline, timeline)
        self.assertEqual(self.session.project.reel("R").seam,
                         Seam(at=6, cadence=(3, 2)))
        self.assertEqual(self.session.cursor, 0)

        after_samples = [self.session.timeline.sample(k)
                         for k in range(self.project.length)]
        self.assertEqual(after_samples, before_samples)
        after_raster = [render(self.session.project, sample) for sample in after_samples]
        self.assertEqual(after_raster, before_raster)

    def test_reel_edit_path_and_clear_seam(self):
        self.session.write_reel(replace(self.reel, seam=Seam(at=7, cadence=(2,))))
        self.assertEqual(self.session.project.reel("R").seam.at, 7)
        self.session.clear_seam("R")
        reel = self.session.project.reel("R")
        self.assertIsNone(reel.seam)
        self.assertEqual(reel.units, 30)  # 12 frames of [2,3] = six cycles

    def test_project_level_helpers(self):
        candidate = set_reel_seam(self.project, "R", 5, (3, 2))
        self.assertEqual(candidate.reel("R").seam, Seam(at=5, cadence=(3, 2)))
        cleared = remove_reel_seam(candidate, "R")
        self.assertIsNone(cleared.reel("R").seam)
        # The original project passed in is unchanged (frozen records).
        self.assertEqual(self.project.reel("R").seam, Seam(at=6, cadence=(3, 2)))

    def test_session_save_and_reopen_roundtrip(self):
        self.session.set_seam("R", 6, (3, 2))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "seam.json"
            self.session.save(path)
            clone = Session(load_project(path))
            self.assertEqual(clone.project, self.session.project)
            self.assertEqual(Timeline(clone.project).sample(0), self.session.timeline.sample(0))


class SeamValidationTests(unittest.TestCase):
    def test_seam_anchor_must_land_inside_reel(self):
        reel = Reel("R", "Bad", F(24), 4, "amber", 1, cadence=(2, 3),
                    seam=Seam(at=4, cadence=(2, 3)))
        project = Project("t", F(25), (reel,), (Shot("s", "R", F(0), 1, F(1)),))
        with self.assertRaisesRegex(ValueError, "seam"):
            validate(project)

    def test_seam_cycle_uses_same_count_rules(self):
        with self.assertRaisesRegex(ValueError, "cycle"):
            Seam(at=2, cadence=(4,))
        with self.assertRaisesRegex(ValueError, "frame"):
            Seam(at="2", cadence=(2,))


if __name__ == "__main__":
    unittest.main()
