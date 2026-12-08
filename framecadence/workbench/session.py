"""Working edit, inspection cursor and file-operation transactions."""

from ..media.exchange import export_reference, load_project, save_project
from ..conform.mapping import Timeline
from ..conform.project import (Reel, put_shot, remove_reel_seam, roll_cut,
                               set_reel_seam, update_reel, validate)


class Session:
    def __init__(self, project):
        self.project = validate(project)
        self.timeline = Timeline(project)
        self.cursor = 0
        self.source_frame = self.sample.frame
        self.dirty = False

    @property
    def sample(self):
        return self.timeline.sample(self.cursor)

    def seek(self, frame):
        self.cursor = min(max(0, frame), self.project.length - 1)
        self.source_frame = self.sample.frame

    def step_source(self, delta):
        reel = self.project.reel(self.sample.reel_id)
        self.source_frame = min(max(0, self.source_frame + delta), reel.frames - 1)

    def seek_cut(self, direction):
        if direction > 0:
            destination = next((cut for cut in self.timeline.cuts if cut > self.cursor),
                               self.project.length - 1)
        else:
            destination = next((cut for cut in reversed(self.timeline.cuts) if cut < self.cursor), 0)
        self.seek(destination)

    def _commit(self, project, cursor):
        timeline = Timeline(project)
        self.project, self.timeline = project, timeline
        self.seek(cursor)
        self.dirty = True

    def write_shot(self, shot):
        candidate = put_shot(self.project, shot)
        start = Timeline(candidate).by_shot[shot.id]
        self._commit(candidate, start)

    def write_reel(self, reel):
        candidate = update_reel(self.project, reel)
        self._commit(candidate, self.cursor)

    def set_seam(self, reel_id, at, cadence=()):
        """Add or move a reel seam through the validated reel transaction.

        If the adjustment makes an existing shot exceed the available source,
        validation raises before the session is replaced, so the previous
        interpretation and every existing picture stay in effect.
        """
        candidate = set_reel_seam(self.project, reel_id, at, cadence)
        self._commit(candidate, self.cursor)
        return candidate

    def write_seam(self, reel_or_id=None, at=None, cadence=(), *, reel=None, reel_id=None):
        """Commit a seam edit in either calling style.

        Accepts a prepared seam-bearing ``Reel`` (like :meth:`write_reel`) or
        coordinates ``(reel_id, seam_frame, tail_cadence)``.
        """
        if isinstance(reel_or_id, Reel) or reel is not None:
            target = reel if reel is not None else reel_or_id
            candidate = update_reel(self.project, target)
        else:
            target_id = reel_id if reel_id is not None else reel_or_id
            candidate = set_reel_seam(self.project, target_id, at, cadence)
        self._commit(candidate, self.cursor)
        return candidate

    def add_seam(self, reel_id, at, cadence=()):
        return self.set_seam(reel_id, at, cadence)

    def adjust_seam(self, reel_id, at, cadence=()):
        return self.set_seam(reel_id, at, cadence)

    def clear_seam(self, reel_id):
        candidate = remove_reel_seam(self.project, reel_id)
        self._commit(candidate, self.cursor)
        return candidate

    def roll(self, left_id, delta):
        candidate = roll_cut(self.project, left_id, delta)
        start = self.timeline.by_shot[left_id]
        self._commit(candidate, start + candidate.shot(left_id).length)

    def open(self, path):
        candidate = load_project(path)
        self._commit(candidate, 0)
        self.dirty = False

    def save(self, path):
        save_project(path, self.project)
        self.dirty = False

    def export(self, path):
        export_reference(path, self.project, self.sample)
