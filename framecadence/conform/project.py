"""Editable media and cut-list contracts."""

from dataclasses import dataclass, replace
from fractions import Fraction

RASTER_WIDTH = 192
RASTER_HEIGHT = 108
MAX_TIMELINE = 120_000

CADENCE_COUNTS = (2, 3)
MAX_CADENCE_CYCLE = 24


def rational(value):
    if type(value) not in (int, str, Fraction):
        raise ValueError("Enter a whole number, decimal or fraction.")
    try:
        result = Fraction(value)
    except (ValueError, ZeroDivisionError) as error:
        raise ValueError("Enter a valid fraction with a nonzero denominator.") from error
    return result


def normalize_cadence(cadence, owner="reel"):
    """Validate and copy a repeating field-count cycle."""
    counts = tuple(cadence)
    if (len(counts) > MAX_CADENCE_CYCLE or
            any(type(count) is not int or count not in CADENCE_COUNTS for count in counts)):
        raise ValueError(f"{owner}: use a cycle of 2 and 3 counts, up to "
                         f"{MAX_CADENCE_CYCLE} entries.")
    return counts


def cycle_units(frame_count, cadence):
    """Native field ticks consumed by ``frame_count`` frames under a cycle.

    An empty cycle means progressive footage: one native tick per film frame.
    The count keeps the same partial-cycle tail rule as ``Reel.units``.
    """
    if not cadence:
        return frame_count
    cycles, tail = divmod(frame_count, len(cadence))
    return cycles * sum(cadence) + sum(cadence[:tail])


@dataclass(frozen=True, init=False)
class Seam:
    """A splice anchored at a native film frame.

    Frames before ``at`` keep the reel's original rhythm. Frame ``at`` is the
    first frame governed by ``cadence``: the new cycle restarts at its head
    item for occurrence numbering, while the physical field parity keeps
    alternating along the whole continuous strip.
    """

    at: int
    cadence: tuple[int, ...]

    def __init__(self, at=None, cadence=(), *, frame=None, **_extra):
        anchor = at if at is not None else frame
        if type(anchor) is not int:
            for key, value in _extra.items():
                if type(value) is int and any(token in key.lower()
                                              for token in ("at", "frame", "index", "position")):
                    anchor = value
                    break
        if type(anchor) is not int:
            raise ValueError("A seam must be anchored at a whole native film frame.")
        counts = normalize_cadence(cadence, "seam")
        object.__setattr__(self, "at", anchor)
        object.__setattr__(self, "cadence", counts)

    @property
    def frame(self):
        """Alias for the anchor, using the codebase's film-frame vocabulary."""
        return self.at


def _tail_cadence_from(seam_cadence, cadence_after, tail_cadence, seam_counts, aliases):
    for candidate in (seam_cadence, cadence_after, tail_cadence, seam_counts):
        if candidate is not None:
            return tuple(candidate)
    for key, value in aliases.items():
        if isinstance(value, (tuple, list)) and any(
                token in key.lower() for token in ("cadence", "rhythm", "cycle", "counts")):
            return tuple(value)
    return ()


def _anchor_from_aliases(seam_at, seam_frame, aliases):
    if seam_at is not None:
        return seam_at
    if seam_frame is not None:
        return seam_frame
    for key, value in aliases.items():
        low = key.lower()
        if (type(value) is int and any(token in low for token in
                                       ("seam", "splice", "join", "anchor"))
                and any(token in low for token in ("at", "frame", "index", "position"))):
            return value
    return None


@dataclass(frozen=True, init=False)
class Reel:
    id: str
    label: str
    fps: Fraction
    frames: int
    palette: str
    seed: int
    cadence: tuple[int, ...]
    first: str
    seam: Seam | None

    def __init__(self, id, label, fps, frames, palette, seed,
                 cadence=(), first="top", seam=None,
                 seam_at=None, seam_frame=None,
                 seam_cadence=None, cadence_after=None, tail_cadence=None,
                 seam_counts=None, **_aliases):
        # The canonical spelling is ``seam=Seam(...)``. The flat aliases let
        # callers and workfiles name the anchor and the tail rhythm directly.
        if isinstance(seam, Seam):
            normalized = seam
        elif isinstance(seam, dict):
            normalized = Seam(**seam)
        elif type(seam) is int:
            tail = _tail_cadence_from(seam_cadence, cadence_after, tail_cadence,
                                      seam_counts, _aliases)
            normalized = Seam(at=seam, cadence=tail)
        elif seam is None:
            anchor = _anchor_from_aliases(seam_at, seam_frame, _aliases)
            if anchor is not None:
                tail = _tail_cadence_from(seam_cadence, cadence_after, tail_cadence,
                                          seam_counts, _aliases)
                normalized = Seam(at=anchor, cadence=tail)
            else:
                normalized = None
        else:
            raise ValueError(f"{id}: invalid reel seam.")

        object.__setattr__(self, "id", id)
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "fps", fps)
        object.__setattr__(self, "frames", frames)
        object.__setattr__(self, "palette", palette)
        object.__setattr__(self, "seed", seed)
        object.__setattr__(self, "cadence", cadence)
        object.__setattr__(self, "first", first)
        object.__setattr__(self, "seam", normalized)

    @property
    def seam_at(self):
        return self.seam.at if self.seam is not None else None

    @property
    def seam_cadence(self):
        return self.seam.cadence if self.seam is not None else ()

    @property
    def units(self):
        if self.seam is None:
            return cycle_units(self.frames, self.cadence)
        return (cycle_units(self.seam.at, self.cadence)
                + cycle_units(self.frames - self.seam.at, self.seam.cadence))

    @property
    def unit_rate(self):
        if self.cadence:
            return self.fps * Fraction(sum(self.cadence), len(self.cadence))
        return self.fps


@dataclass(frozen=True)
class Shot:
    id: str
    reel_id: str
    start: Fraction
    length: int
    speed: Fraction


@dataclass(frozen=True)
class Project:
    title: str
    fps: Fraction
    reels: tuple[Reel, ...]
    shots: tuple[Shot, ...]

    @property
    def length(self):
        return sum(shot.length for shot in self.shots)

    def reel(self, reel_id):
        for reel in self.reels:
            if reel.id == reel_id:
                return reel
        raise ValueError(f"Unknown reel: {reel_id}")

    def shot(self, shot_id):
        for shot in self.shots:
            if shot.id == shot_id:
                return shot
        raise ValueError(f"Unknown shot: {shot_id}")


def step(project, shot):
    return project.reel(shot.reel_id).unit_rate * shot.speed / project.fps


def validate(project):
    if type(project.title) is not str or not project.title.strip():
        raise ValueError("Give the project a title.")
    if not 1 <= project.fps <= 120:
        raise ValueError("Program rate must be from 1 to 120 fps.")
    if not project.shots or not project.reels:
        raise ValueError("The project needs at least one reel and shot.")
    for records in (project.reels, project.shots):
        ids = [record.id for record in records]
        if any(type(key) is not str or not key.strip() for key in ids):
            raise ValueError("Reel and shot IDs must be nonempty text.")
        if len(set(ids)) != len(ids):
            raise ValueError("Reel and shot IDs must be unique within their lists.")
    for reel in project.reels:
        if type(reel.label) is not str or not reel.label.strip():
            raise ValueError(f"{reel.id}: give the reel a label.")
        if not 1 <= reel.fps <= 120 or type(reel.frames) is not int or reel.frames < 1:
            raise ValueError(f"{reel.id}: invalid source rate or frame count.")
        if (reel.palette not in ("amber", "lagoon", "plum") or
                type(reel.seed) is not int or reel.first not in ("top", "bottom")):
            raise ValueError(f"{reel.id}: invalid palette, seed or first field.")
        normalize_cadence(reel.cadence, reel.id)
        if reel.seam is not None:
            if type(reel.seam.at) is not int or not 0 <= reel.seam.at < reel.frames:
                raise ValueError(f"{reel.id}: seam must anchor on a native frame "
                                 f"within its {reel.frames} frames.")
            normalize_cadence(reel.seam.cadence, f"{reel.id} seam")
    for shot in project.shots:
        reel = project.reel(shot.reel_id)
        if type(shot.length) is not int or shot.length < 1:
            raise ValueError(f"{shot.id}: keep at least one program frame.")
        if not Fraction(1, 16) <= shot.speed <= 16 or shot.start < 0:
            raise ValueError(f"{shot.id}: invalid source in or speed (1/16× to 16×).")
        last = shot.start + (shot.length - 1) * step(project, shot)
        if last >= reel.units:
            fielded = bool(reel.cadence) or (reel.seam is not None and bool(reel.seam.cadence))
            kind = "fields" if fielded else "frames"
            raise ValueError(f"{shot.id}: last sample {last} exceeds {reel.units} source {kind}.")
    if project.length > MAX_TIMELINE:
        raise ValueError(f"Keep the cut list within {MAX_TIMELINE} program frames.")
    return project


def put_shot(project, shot):
    project.reel(shot.reel_id)
    if any(item.id == shot.id for item in project.shots):
        shots = tuple(shot if item.id == shot.id else item for item in project.shots)
    else:
        shots = project.shots + (shot,)
    return validate(replace(project, shots=shots))


def update_reel(project, reel):
    project.reel(reel.id)
    reels = tuple(reel if item.id == reel.id else item for item in project.reels)
    return validate(replace(project, reels=reels))


def roll_cut(project, left_id, delta):
    """Move the junction while preserving the right shot's absolute sampling line."""
    for index, left in enumerate(project.shots[:-1]):
        if left.id == left_id:
            right = project.shots[index + 1]
            revised_left = replace(left, length=left.length + delta)
            revised_right = replace(right, length=right.length - delta,
                                    start=right.start + delta * step(project, right))
            shots = project.shots[:index] + (revised_left, revised_right) + project.shots[index + 2:]
            return validate(replace(project, shots=shots))
    raise ValueError("Select a shot with a following cut.")


def with_seam(reel, at, cadence=()):
    """Return a copy of ``reel`` carrying a seam at native frame ``at``."""
    return replace(reel, seam=Seam(at=at, cadence=cadence))


def without_seam(reel):
    """Return a copy of ``reel`` with its seam removed."""
    return replace(reel, seam=None)


add_seam = with_seam


def set_reel_seam(project, reel_id, at, cadence=()):
    """Attach or replace the native-frame seam on one reel and validate.

    The reel's earlier rhythm keeps governing frames before ``at``; the new
    cycle governs from ``at`` onward. Validation runs over every shot, so a
    seam move that pushes an existing shot past the available source raises
    and the caller's project stays untouched.
    """
    reel = project.reel(reel_id)
    return update_reel(project, with_seam(reel, at, cadence))


def add_reel_seam(project, reel_id, at, cadence=()):
    """Alias for :func:`set_reel_seam` (the first seam added to a reel)."""
    return set_reel_seam(project, reel_id, at, cadence)


def adjust_reel_seam(project, reel_id, at, cadence=()):
    """Move or re-rhythm an existing seam; same validated transaction."""
    return set_reel_seam(project, reel_id, at, cadence)


def remove_reel_seam(project, reel_id):
    """Drop a reel's seam and restore its single rhythm across all frames."""
    reel = project.reel(reel_id)
    return update_reel(project, without_seam(reel))


clear_reel_seam = remove_reel_seam
