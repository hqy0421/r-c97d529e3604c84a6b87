"""Project persistence and portable frame-reference evidence."""

from dataclasses import asdict
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from .pixels import HEADER, ppm, render
from ..conform.project import (Project, Reel, Seam, Shot, RASTER_HEIGHT, RASTER_WIDTH,
                               rational, validate)

PROJECT_SCHEMA = "framecadence.project/1"
REFERENCE_SCHEMA = "framecadence.reference/1"


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _reel_record(reel):
    record = dict(asdict(reel), fps=str(reel.fps))
    # Projects without a seam keep the original eight-key workfile shape.
    if reel.seam is None:
        record.pop("seam", None)
    return record


def encode_project(project):
    return json_bytes({
        "schema": PROJECT_SCHEMA,
        "title": project.title,
        "fps": str(project.fps),
        "reels": [_reel_record(reel) for reel in project.reels],
        "shots": [dict(asdict(shot), start=str(shot.start), speed=str(shot.speed))
                  for shot in project.shots],
    })


def _decode_seam(item):
    seam_data = item.get("seam")
    if isinstance(seam_data, dict):
        payload = dict(seam_data)
        payload["cadence"] = tuple(payload.get("cadence", ()))
        return Seam(**payload)
    if type(seam_data) is int:
        return Seam(at=seam_data, cadence=tuple(item.get("seam_cadence", ())))
    anchor = item.get("seam_at", item.get("seam_frame"))
    if anchor is not None:
        tail = item.get("seam_cadence", item.get("cadence_after", ()))
        return Seam(at=anchor, cadence=tuple(tail))
    return None


def decode_project(data):
    try:
        row = json.loads(data)
        if row["schema"] != PROJECT_SCHEMA:
            raise ValueError("Unrecognized project schema.")
        reels = []
        for item in row["reels"]:
            record = dict(item)
            record["fps"] = rational(item["fps"])
            record["cadence"] = tuple(item.get("cadence", ()))
            seam = _decode_seam(item)
            if seam is not None:
                record["seam"] = seam
            reels.append(Reel(**record))
        shots = tuple(Shot(**dict(item, start=rational(item["start"]),
                                  speed=rational(item["speed"]))) for item in row["shots"])
        project = Project(row["title"], rational(row["fps"]), tuple(reels), shots)
    except (KeyError, TypeError, UnicodeError) as error:
        raise ValueError("Incomplete or malformed FrameCadence project.") from error
    return validate(project)


def _replace_bytes(path, data):
    path = Path(path)
    temp_path = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".framecadence-", delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(data)
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def load_project(path):
    return decode_project(Path(path).read_bytes())


def save_project(path, project):
    _replace_bytes(path, encode_project(validate(project)))


def make_reference(project, sample):
    image = ppm(render(project, sample))
    record = {
        "schema": REFERENCE_SCHEMA,
        "project": project.title,
        "project_sha256": sha256(encode_project(project)).hexdigest(),
        "program_fps": str(project.fps),
        "program_frame": sample.output,
        "program_seconds": str(sample.seconds),
        "shot": sample.shot_id,
        "shot_frame": sample.local,
        "reel": sample.reel_id,
        "source_cursor": str(sample.cursor),
        "source_frame": sample.frame,
        "fields": [asdict(field) for field in sample.fields],
        "image_sha256": sha256(image).hexdigest(),
    }
    return record, image


def export_reference(path, project, sample):
    record, image = make_reference(project, sample)
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("reference.ppm", image)
        archive.writestr("reference.json", json_bytes(record))
    _replace_bytes(path, buffer.getvalue())


def read_reference(path):
    try:
        with ZipFile(path) as archive:
            if sorted(archive.namelist()) != ["reference.json", "reference.ppm"]:
                raise ValueError("Expected a single image and frame record.")
            max_image = len(HEADER) + RASTER_WIDTH * RASTER_HEIGHT * 3
            if (archive.getinfo("reference.ppm").file_size != max_image or
                    archive.getinfo("reference.json").file_size > 65536):
                raise ValueError("Unexpected reference image or record size.")
            image = archive.read("reference.ppm")
            record = json.loads(archive.read("reference.json"))
        if (not isinstance(record, dict) or record.get("schema") != REFERENCE_SCHEMA or
                not image.startswith(HEADER) or record.get("image_sha256") != sha256(image).hexdigest()):
            raise ValueError("Reference image, record or digest is invalid.")
        if (type(record.get("program_frame")) is not int or type(record.get("source_frame")) is not int or
                not isinstance(record.get("reel"), str) or not isinstance(record.get("shot"), str)):
            raise ValueError("Reference record is missing its frame identity.")
        return record, image
    except (BadZipFile, RuntimeError, NotImplementedError, UnicodeError) as error:
        raise ValueError("Unreadable FrameCadence reference.") from error
