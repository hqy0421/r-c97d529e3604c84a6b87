"""Exact output-to-source address resolution for frames and repeated fields."""

from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction
from itertools import accumulate

from .project import cycle_units, step


@dataclass(frozen=True)
class Field:
    frame: int
    unit: int
    occurrence: int
    parity: str
    synthetic: bool = False


@dataclass(frozen=True)
class Sample:
    output: int
    seconds: Fraction
    shot_id: str
    local: int
    reel_id: str
    cursor: Fraction
    frame: int
    fields: tuple[Field, ...]


def _opposite(parity):
    return "bottom" if parity == "top" else "top"


def parity_at(reel, unit):
    """Physical field parity for a global capture-field ordinal.

    Parity alternates along the whole strip from the reel's first field, so
    it never restarts at a seam's new rhythm head.
    """
    parity = reel.first
    if unit % 2:
        parity = _opposite(parity)
    return parity


def reel_regions(reel):
    """Ordered cadence regions as ``(frame_start, frame_count, cadence, unit_start)``.

    Without a seam the reel is one region. With a seam anchored at native
    frame ``at``, frames before ``at`` use the reel's original cycle and
    frames from ``at`` use the seam's cycle restarted at its head item.
    ``unit_start`` is a global field ordinal, keeping the field chain (and
    its parity) continuous across the splice.
    """
    if reel.seam is None:
        return ((0, reel.frames, reel.cadence, 0),)
    anchor = reel.seam.at
    return (
        (0, anchor, reel.cadence, 0),
        (anchor, reel.frames - anchor, reel.seam.cadence,
         cycle_units(anchor, reel.cadence)),
    )


def _resolve_cycle(cadence, frame_start, unit_start, unit, parity):
    """Resolve one global unit inside a repeating-count region."""
    prefix = (0, *accumulate(cadence))
    cycle_total = prefix[-1]
    cycle, remainder = divmod(unit - unit_start, cycle_total)
    cell = bisect_right(prefix, remainder) - 1
    frame = frame_start + cycle * len(cadence) + cell
    occurrence = remainder - prefix[cell] + 1
    return Field(frame, unit, occurrence, parity)


def field_at(reel, unit):
    """Resolve the ordered capture field. Frame and unit numbers are zero-based."""
    if reel.seam is None and not reel.cadence:
        raise ValueError("Field index outside the source reel.")
    if not 0 <= unit < reel.units:
        raise ValueError("Field index outside the source reel.")
    parity = parity_at(reel, unit)
    for frame_start, frame_count, cadence, unit_start in reel_regions(reel):
        region_units = cycle_units(frame_count, cadence)
        if unit_start <= unit < unit_start + region_units:
            if cadence:
                return _resolve_cycle(cadence, frame_start, unit_start, unit, parity)
            # A progressive region has one capture tick per native frame.
            return Field(frame_start + (unit - unit_start), unit, 1, parity)
    raise ValueError("Field index outside the source reel.")


def reel_is_fielded(reel):
    """Whether the conform mixes adjacent capture fields for this reel."""
    return bool(reel.cadence) or (reel.seam is not None and bool(reel.seam.cadence))


class Timeline:
    def __init__(self, project):
        self.project = project
        self.boundaries = (0, *accumulate(shot.length for shot in project.shots))
        self.by_shot = dict(zip((shot.id for shot in project.shots), self.boundaries))
        self.cuts = self.boundaries[1:-1]

    def sample(self, number):
        if not 0 <= number < self.boundaries[-1]:
            raise ValueError("Program frame outside the cut list.")
        index = bisect_right(self.boundaries, number) - 1
        shot = self.project.shots[index]
        reel = self.project.reel(shot.reel_id)
        local = number - self.boundaries[index]
        cursor = shot.start + local * step(self.project, shot)
        unit = int(cursor)
        if reel_is_fielded(reel):
            first = field_at(reel, unit)
            if unit + 1 < reel.units:
                second = field_at(reel, unit + 1)
            else:
                opposite = _opposite(first.parity)
                second = Field(first.frame, first.unit, first.occurrence, opposite, synthetic=True)
            frame, fields = first.frame, (first, second)
        else:
            frame, fields = unit, ()
        return Sample(number, number / self.project.fps, shot.id, local, reel.id,
                      cursor, frame, fields)
