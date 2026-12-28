"""Pictures, animation, video and sound on the worker's machine (ADR-0018).

Python tools (``kind: python``) that run two programs of the operator:

- **ffmpeg**: ``media_info`` says what a file holds, ``media_convert`` cuts, resizes and converts.
- **a graphics service**: a command that queues Blender jobs and answers in JSON.
  ``render_scene`` builds a scene from a description and ``render_blend`` renders a .blend file.
  ``check_picture`` measures a scene or a video and ``picture_views`` shows a scene from four sides,
  so that an agent finds its own faults. ``render_result`` waits for any of these jobs and fetches
  what it made.

An agent works in one folder, ``$AGENT_RT_MEDIA_ROOT``: it names files by a path inside it, new
files appear there, and no file is ever replaced. It cannot give either program an option or a
script of its own. A scene is data, checked here and built by our ``blender_scene.py``; Blender
opens .blend files with their own scripts switched off (the service's part).

Settings: ``$AGENT_RT_GRAPHICS`` is the service's command, ``$AGENT_RT_FFMPEG`` and
``$AGENT_RT_FFPROBE`` those programs if they are not on the path. A command is plain words or a JSON
list of words, for paths with spaces or backslashes.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_ai import RunContext, ToolFailed

__all__ = [
    "check_picture",
    "media_convert",
    "media_info",
    "picture_views",
    "render_blend",
    "render_result",
    "render_scene",
]

ROOT_ENV = "AGENT_RT_MEDIA_ROOT"
GRAPHICS_ENV = "AGENT_RT_GRAPHICS"
SCRIPT = Path(__file__).with_name("blender_scene.py")
ANSWER_SECONDS = 60  # for one answer of the service or of ffprobe
CONVERT_SECONDS = 600
MAX_WAIT = 1800  # for a job; every further question sends the agent's whole conversation again
MAX_SECONDS_OUT = 3600  # length of a converted file
VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".gif"}
CHECKED = {".mp4", ".mov", ".mkv", ".webm", ".avi"}  # videos the service can measure
SHORT = 16  # signs of a job id that name its folder: agents mix up long ones
MAX_OBJECTS = 80  # whose measurements an answer holds
SOUND = {".mp3", ".wav", ".flac", ".ogg", ".m4a"}
PICTURE = {".png", ".jpg", ".jpeg", ".webp"}
# What ffmpeg may take a file for. Playlists are not here: they can name other files and addresses.
FORMATS = (
    "mov,mp4,m4a,matroska,webm,avi,gif,mp3,wav,flac,ogg,png_pipe,jpeg_pipe,webp_pipe,image2"
)
_CODECS = {
    ".mp4": ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart"],
    ".webm": ["-c:v", "libvpx-vp9", "-c:a", "libopus"],
    ".gif": ["-an"],
    ".mp3": ["-vn", "-c:a", "libmp3lame", "-q:a", "2"],
    ".wav": ["-vn", "-c:a", "pcm_s16le"],
    ".png": ["-frames:v", "1", "-an"],
    ".jpg": ["-frames:v", "1", "-an", "-q:v", "2"],
}
_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_. -]*")
_JOB = re.compile(r"job_[0-9a-f]{8,64}")
_ARTIFACT = re.compile(r"art_[0-9a-f]{32}")

Triple = tuple[float, float, float]
# Names become arguments of the service: none can look like an option.
Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_ -]{0,39}$")]
Pattern = Annotated[str, Field(pattern=r"^[A-Za-z*][A-Za-z0-9_ .*-]{0,59}$")]
Names = Annotated[list[Pattern], Field(max_length=40)]
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$", description="For example #cc3300")]


class Thing(BaseModel):
    """One thing in a scene. Units are metres and degrees; z is up and the floor is at z = 0. The
    camera usually looks from the front, along +y. Text stands upright and faces the front; its
    letters keep their shape and are as large as fits into the width x and the height z."""

    model_config = ConfigDict(extra="forbid")

    name: Name = Field(description="What it is, such as red ball; used when you check the picture")
    shape: Literal["box", "sphere", "cylinder", "cone", "torus", "text"]
    at: Triple = Field(description="Its centre: x, y, z")
    size: Triple = Field(
        default=(1, 1, 1), description="Its extent along x, y and z, before it is turned"
    )
    turn: Triple = Field(default=(0, 0, 0), description="Rotation about x, y and z")
    color: Color = "#cccccc"
    finish: Literal["matte", "glossy", "metal", "glass", "glow"] = "matte"
    text: str = Field(default="", max_length=80, description="Only for shape text")


class Scene(BaseModel):
    """A scene to build and render."""

    model_config = ConfigDict(extra="forbid")

    things: list[Thing] = Field(min_length=1, max_length=300)
    camera_at: Triple = (6, -7, 4)
    camera_to: Triple = Field(default=(0, 0, 0.5), description="The point it looks at")
    light: Literal["studio", "sun", "evening"] = "studio"
    background: Color = "#d8dde3"
    floor: Color | None = Field(default="#b9bdc2", description="null for no floor")
    turntable_seconds: int = Field(
        default=0, ge=0, le=10,
        description="Let the camera circle once in this time; for an animation, render the .blend "
        "file of this job with preset animation",
    )


    @model_validator(mode="after")
    def _names_differ(self) -> Scene:
        names = [thing.name.lower() for thing in self.things]
        if len(set(names)) != len(names) or "floor" in names:
            raise ValueError("every thing needs a name of its own, and none may be called floor")
        return self


def _command(env: str, default: str | None = None) -> list[str]:
    value = os.environ.get(env) or default
    if not value:
        raise ToolFailed(f"${env} is not set on this machine, so this tool cannot run")
    try:
        words = json.loads(value) if value.lstrip().startswith("[") else shlex.split(value)
    except ValueError:
        words = []
    if not words or not all(isinstance(word, str) for word in words):
        raise ToolFailed(f"${env} is not a command")
    return words


def _root() -> Path:
    value = os.environ.get(ROOT_ENV)
    if not value or not Path(value).is_dir():
        raise ToolFailed(f"${ROOT_ENV} does not name a folder on this machine")
    return Path(value).resolve()


def _inside(path: str) -> Path:
    """A path in the media folder. Plain names only: they become arguments of other programs."""
    parts = path.replace("\\", "/").split("/")
    if not all(_PART.fullmatch(part) and part[-1] not in ". " for part in parts):
        raise ToolFailed(
            f"{path!r}: give a path inside the media folder, of letters, digits, _ - . and spaces"
        )
    root = _root()
    # Told to work "in the media folder", an agent writes media/still.png for still.png.
    if len(parts) > 1 and parts[0].lower() == "media" and not (root / parts[0]).exists():
        parts = parts[1:]
    # The folder of a job has a short name, but an agent may write the whole id it was given.
    if len(parts) > 2 and parts[0] == "renders" and _JOB.fullmatch(parts[1]):
        parts[1] = parts[1][:SHORT]
    full = root.joinpath(*parts).resolve()
    if not full.is_relative_to(root):
        raise ToolFailed(f"{path!r} is outside the media folder")
    return full


def _source(path: str, kinds: set[str]) -> Path:
    full = _inside(path)
    if not full.is_file():
        raise ToolFailed(f"there is no file {path!r} in the media folder")
    if full.suffix.lower() not in kinds:
        raise ToolFailed(f"{path!r} is not one of {', '.join(sorted(kinds))}")
    return full


def _run(argv: list[str], seconds: float) -> subprocess.CompletedProcess[str]:
    name = Path(argv[0]).name
    try:
        return subprocess.run(
            argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise ToolFailed(f"{name} did not finish within {seconds:.0f} seconds") from exc
    except OSError as exc:
        raise ToolFailed(f"{name} cannot be started ({type(exc).__name__})") from exc


def _hidden(text: str, *paths: Path) -> str:
    """A program's message without the machine's folders."""
    for path in (*paths, _root()):
        text = text.replace(str(path), path.name).replace(path.as_posix(), path.name)
    return text


# -- ffmpeg ------------------------------------------------------------------------------


def media_info(path: str) -> dict[str, Any]:
    """What a video, sound or picture file holds: length, size, and its streams.

    Args:
        path: The file, inside the media folder.
    """
    full = _source(path, VIDEO | SOUND | PICTURE)
    done = _run(
        [*_command("AGENT_RT_FFPROBE", "ffprobe"), "-v", "error", "-protocol_whitelist", "file",
         "-format_whitelist", FORMATS, "-show_format", "-show_streams", "-of", "json", str(full)],
        ANSWER_SECONDS,
    )
    if done.returncode:
        raise ToolFailed(f"cannot read {path!r}: {_hidden(done.stderr, full)[-500:]}")
    data = json.loads(done.stdout)
    keep = ("codec_type", "codec_name", "width", "height", "avg_frame_rate", "nb_frames",
            "sample_rate", "channels", "duration")
    return {
        "bytes": full.stat().st_size,
        "seconds": data.get("format", {}).get("duration"),
        "streams": [{k: s[k] for k in keep if k in s} for s in data.get("streams", [])],
    }


def media_convert(
    source: str,
    target: str,
    start: Annotated[float, Field(ge=0)] = 0,
    seconds: Annotated[float | None, Field(gt=0, le=MAX_SECONDS_OUT)] = None,
    width: Annotated[int | None, Field(ge=16, le=7680)] = None,
    fps: Annotated[float | None, Field(gt=0, le=120)] = None,
) -> dict[str, Any]:
    """Make a new file from a video, sound or picture file: cut, resize, change the format, take
    the sound out of a video, or one picture out of it. The source is not changed, and a file that
    exists is not replaced.

    Args:
        source: The file to read, inside the media folder.
        target: The new file, inside the media folder. Its ending decides what is made: .mp4,
            .webm, .gif, .mp3, .wav, .png or .jpg (a picture is the one at start).
        start: Where to begin, in seconds.
        seconds: How much to take; to the end if left out, one hour at most.
        width: New width in pixels; the height follows.
        fps: New number of pictures a second.
    """
    full, made = _source(source, VIDEO | SOUND | PICTURE), _inside(target)
    kind = made.suffix.lower()
    if kind not in _CODECS:
        raise ToolFailed(f"target must end in one of {', '.join(sorted(_CODECS))}")
    if made.exists():
        raise ToolFailed(f"{target!r} exists already; choose another name")
    if kind in SOUND and (width or fps):
        raise ToolFailed("width and fps make no sense for a sound file")
    argv = [*_command("AGENT_RT_FFMPEG", "ffmpeg"), "-nostdin", "-v", "error", "-n",
            "-protocol_whitelist", "file", "-format_whitelist", FORMATS]
    if start:
        argv += ["-ss", f"{start:g}"]
    argv += ["-i", str(full)]
    if kind not in PICTURE:
        argv += ["-t", f"{seconds or MAX_SECONDS_OUT:g}"]
    filters = [f"fps={fps:g}"] if fps else []
    if width:
        filters.append(f"scale={width - width % 2}:-2")
    elif kind == ".mp4":
        filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")  # its codec wants even sides
    if filters:
        argv += ["-vf", ",".join(filters)]
    made.parent.mkdir(parents=True, exist_ok=True)
    # The new file gets its name only when it is whole.
    with tempfile.TemporaryDirectory(dir=made.parent, prefix=".part-") as folder:
        part = Path(folder) / f"new{kind}"
        done = _run([*argv, *_CODECS[kind], str(part)], CONVERT_SECONDS)
        if done.returncode or not part.is_file() or not part.stat().st_size:
            raise ToolFailed(f"no file was made: {_hidden(done.stderr, full, part)[-500:]}")
        _put(part, made, target)
    return {"path": made.relative_to(_root()).as_posix(), "bytes": made.stat().st_size}


def _put(part: Path, made: Path, name: str) -> None:
    """Give a finished file its name, unless something has that name."""
    try:
        with open(made, "xb") as out, open(part, "rb") as data:
            shutil.copyfileobj(data, out)
    except FileExistsError as exc:
        raise ToolFailed(f"{name!r} exists already; choose another name") from exc


# -- Blender -----------------------------------------------------------------------------


def _service(*args: str, env: str = GRAPHICS_ENV, name: str = "graphics") -> dict[str, Any]:
    """One answer of a job service: Blender's, or the one of ``tools/fem.py``, built alike."""
    done = _run([*_command(env), *args], ANSWER_SECONDS)
    try:
        answer = json.loads(done.stdout)
    except ValueError as exc:
        raise ToolFailed(f"the {name} service gave no answer that can be read") from exc
    if not answer.get("ok"):
        fault = answer.get("error") or {}
        raise ToolFailed(f"{name} service: {fault.get('code')}: {_hidden(fault['message'])}"
                         if fault.get("message") else f"the {name} service refused")
    return answer


def _key(ctx: RunContext[Any]) -> str:
    """The same for a repeated call, so that a recovered task does not render twice."""
    return hashlib.sha256(f"{ctx.run_id}/{ctx.tool_call_id}".encode()).hexdigest()[:32]


def _backwards(scene: Scene) -> list[str]:
    """The texts whose back is turned to the camera, which shows them mirrored."""
    names = []
    for thing in scene.things:
        if thing.shape != "text":
            continue
        a, b, c = (math.radians(angle) for angle in thing.turn)
        # Where its front, (0, -1, 0), points after the turns about x, y and z, in this order.
        x, y, z = -math.sin(a) * math.sin(b), -math.cos(a), -math.sin(a) * math.cos(b)
        x, y = x * math.cos(c) - y * math.sin(c), x * math.sin(c) + y * math.cos(c)
        way = [eye - at for eye, at in zip(scene.camera_at, thing.at, strict=True)]
        if x * way[0] + y * way[1] + z * way[2] < 0:
            names.append(thing.name)
    return names


def render_scene(
    ctx: RunContext[Any],
    scene: Scene,
    width: Annotated[int, Field(ge=64, le=1920, multiple_of=2)] = 960,
    height: Annotated[int, Field(ge=64, le=1920, multiple_of=2)] = 540,
    samples: Annotated[int, Field(ge=1, le=256)] = 64,
) -> dict[str, Any]:
    """Build a 3D scene and render a picture of it, with Blender. Returns a job id at once; get the
    files with render_result: scene.png, the picture, and scene.blend, which check_picture can
    measure and render_blend can render again in another size or as an animation. A warning names
    text that the camera sees from behind, which no check of the picture finds.

    Args:
        scene: What is in the scene, and how it is lit and seen.
        width: Of the picture, in pixels.
        height: Of the picture, in pixels.
        samples: More samples give less noise and take longer; 16 is a quick look.
    """
    with tempfile.TemporaryDirectory(prefix="agent-rt-scene-") as folder:
        data = Path(folder) / "scene.json"
        text = {**scene.model_dump(), "width": width, "height": height, "samples": samples}
        data.write_text(json.dumps(text), encoding="utf-8")
        answer = _service("run-script", "--file", str(SCRIPT), "--input", str(data),
                          "--key", _key(ctx))
    out = {"job_id": answer["job_id"], "state": answer["state"]}
    if names := _backwards(scene):
        out["warning"] = (
            f"the camera sees this text from behind, so it reads backwards: {', '.join(names)}. "
            "Turn it by 180 degrees about z or put the camera on its other side."
        )
    return out


def render_blend(
    ctx: RunContext[Any],
    blend: str,
    preset: Literal["preview", "still", "animation"] = "preview",
    width: Annotated[int | None, Field(ge=64, le=3840, multiple_of=2)] = None,
    height: Annotated[int | None, Field(ge=64, le=3840, multiple_of=2)] = None,
    samples: Annotated[int | None, Field(ge=1, le=512)] = None,
    first_frame: Annotated[int | None, Field(ge=0, le=100_000)] = None,
    last_frame: Annotated[int | None, Field(ge=0, le=100_000)] = None,
) -> dict[str, Any]:
    """Render a Blender file as a picture or, with preset animation, as a video. Returns a job id at
    once; get the files with render_result.

    Args:
        blend: A .blend file inside the media folder.
        preset: preview is quick, still is a good picture, animation is a video.
        width: Of the picture; give both sides or none.
        height: Of the picture.
        samples: More samples give less noise and take longer.
        first_frame: Of an animation, or the frame of a picture.
        last_frame: Of an animation, 600 frames at most.
    """
    argv = ["render", "--blend", str(_source(blend, {".blend"})), "--preset", preset]
    if (width is None) != (height is None):
        raise ToolFailed("give both width and height, or none")
    if width and height:
        argv += ["--resolution", f"{width}x{height}"]
    if samples:
        argv += ["--samples", str(samples)]
    if last_frame is not None and first_frame is None:
        raise ToolFailed("last_frame needs first_frame")
    if first_frame is not None:
        last = first_frame if last_frame is None else last_frame
        if not first_frame <= last < first_frame + 600:
            raise ToolFailed("render 1 to 600 frames at a time")
        argv += ["--frames", f"{first_frame}:{last}"]
    answer = _service(*argv, "--key", _key(ctx))
    return {"job_id": answer["job_id"], "state": answer["state"]}


def check_picture(
    ctx: RunContext[Any],
    path: str,
    whole: Names = [],  # noqa: B006
    visible: Names = [],  # noqa: B006
    first_frame: Annotated[int | None, Field(ge=0, le=100_000)] = None,
    last_frame: Annotated[int | None, Field(ge=0, le=100_000)] = None,
) -> dict[str, Any]:
    """Measure what a scene looks like through its camera, or how a video runs, to find faults you
    cannot see. For a scene: how much of each object is in the picture, hidden behind others and how
    much of the picture it fills, and whether the light is too dark, too bright or flat. For a
    video: black, frozen and jumping frames. Returns a job id at once; render_result gives the
    findings.

    Args:
        path: A .blend file or a video, inside the media folder.
        whole: Names of the objects that must be entirely in the picture; * stands for any text.
            Objects you do not name are measured but give no warning.
        visible: Names of the objects that must be seen, if only in part.
        first_frame: To check a stretch of an animation in a .blend file, at five frames of it.
        last_frame: The end of that stretch.
    """
    full = _source(path, CHECKED | {".blend"})
    scene = full.suffix.lower() == ".blend"
    argv = ["check", "--blend" if scene else "--video", str(full)]
    if not scene and (whole or visible or first_frame is not None or last_frame is not None):
        raise ToolFailed("whole, visible and frames are for a .blend file")
    for option, names in (("--whole", whole), ("--visible", visible)):
        for name in names:
            argv += [option, name]
    if (first_frame is None) != (last_frame is None):
        raise ToolFailed("give both first_frame and last_frame, or none")
    if first_frame is not None and last_frame is not None:
        if last_frame < first_frame:
            raise ToolFailed("last_frame comes before first_frame")
        argv += ["--frames", f"{first_frame}:{last_frame}"]
    answer = _service(*argv, "--key", _key(ctx))
    return {"job_id": answer["job_id"], "state": answer["state"]}


def picture_views(
    ctx: RunContext[Any],
    blend: str,
    focus: Names = [],  # noqa: B006
    frame: Annotated[int | None, Field(ge=0, le=100_000)] = None,
) -> dict[str, Any]:
    """Make one picture that shows a scene from the front, the side, the top and at an angle, for a
    person or a model that can see. Returns a job id at once; get views.png with render_result.

    Args:
        blend: A .blend file inside the media folder.
        focus: Names of the objects to look at; everything if left out. Leave the floor out of it.
        frame: The frame of an animation to show.
    """
    argv = ["views", "--blend", str(_source(blend, {".blend"}))]
    for name in focus:
        argv += ["--focus", name]
    if frame is not None:
        argv += ["--frame", str(frame)]
    answer = _service(*argv, "--key", _key(ctx))
    return {"job_id": answer["job_id"], "state": answer["state"]}


def _measured(report: Path) -> dict[str, Any]:
    """Each object's figures from a check's report: of its first frame, the largest first."""
    frames = json.loads(report.read_text(encoding="utf-8")).get("objects") or {}
    if not frames:
        return {}
    frame, rows = next(iter(frames.items()))
    order = sorted(rows, key=lambda name: -(rows[name].get("picture_share") or 0))
    keep = ("in_frame", "hidden", "picture_share", "box")
    out: dict[str, Any] = {
        "objects_in_frame": frame,
        "objects": {n: {k: rows[n].get(k) for k in keep} for n in order[:MAX_OBJECTS]},
    }
    if len(order) > MAX_OBJECTS:
        out["objects_left_out"] = len(order) - MAX_OBJECTS
    return out


def _explained(findings: dict[str, Any], report: Path) -> None:
    """Say with a low contrast what it measures: the whole picture, not the things in it."""
    low = [w for w in findings.get("warnings") or [] if w.get("code") == "low_contrast"]
    frames = json.loads(report.read_text(encoding="utf-8")).get("objects") or {}
    if not low or not frames:
        return
    rows = next(iter(frames.values()))
    share = sum(row.get("picture_share") or 0 for name, row in rows.items() if name != "floor")
    for warning in low:
        warning["note"] = (
            f"This is of the whole picture, of which the objects without the floor fill about "
            f"{min(share, 1):.0%}. Small objects before a plain background give a low value "
            "however well they are lit: let them fill more of the picture, or say that it is "
            "harmless."
        )


def render_result(
    job_id: str, wait_seconds: Annotated[int, Field(ge=0, le=MAX_WAIT)] = 600
) -> dict[str, Any]:
    """The state of a render, check or views job and, once it is completed, its files, which are
    put into the media folder, in a folder of their own; use the paths under files. Jobs run one
    after another, so a queued one may wait for those before it: give a long wait_seconds rather
    than ask often. A blocked or failed job never goes on; its error says why. A check also gives
    its findings: passed, the warnings, the light and each object's in_frame, hidden and
    picture_share as shares from 0 to 1 and its box in the picture as left, top, right, bottom from
    0 to 1.

    Args:
        job_id: As the tool that started the job gave it.
        wait_seconds: How long to wait for the job to finish, 1800 at most.
    """
    job, out = _waited(job_id, wait_seconds)
    if job["state"] == "completed":
        answer = _service("job", "result", "--id", job_id)
        out["files"] = _fetched(job_id, answer["artifacts"], "renders")
        if job.get("kind") == "check":
            out["findings"] = dict((answer.get("result") or {}).get("details") or {})
            for path in out["files"]:
                if path.endswith("/report.json"):
                    out["findings"] |= _measured(_root() / path)
                    _explained(out["findings"], _root() / path)
    return out


def _waited(
    job_id: str, wait_seconds: int, **service: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A job once it is over or the time is, and what to tell the agent of its state."""
    if not _JOB.fullmatch(job_id):
        raise ToolFailed(f"{job_id!r} is not a job id")
    until, pause = time.monotonic() + wait_seconds, 1.0
    while True:
        job = _service("job", "status", "--id", job_id, **service)["job"]
        if job["state"] not in ("queued", "running") or time.monotonic() >= until:
            break
        time.sleep(min(pause, max(until - time.monotonic(), 0)))
        pause = min(pause * 1.5, 10)
    out: dict[str, Any] = {"state": job["state"]}
    if job.get("progress"):
        out["progress"] = job["progress"]
    if fault := job.get("error"):  # such as a full disk, which stops a job before it writes a log
        out["error"] = f"{fault.get('code')}: {_hidden(str(fault.get('message', '')))}"
    if job["state"] in ("failed", "blocked"):
        lines = _service("job", "logs", "--id", job_id, "--lines", "15", **service)["lines"]
        out["log"] = _hidden("\n".join(lines))[-2000:]
    return job, out


def _fetched(job_id: str, artifacts: list[dict[str, Any]], under: str) -> list[str]:
    """Put a job's files into the media folder and return their paths in it."""
    short = job_id[:SHORT]
    folder = _root() / under / short
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for made in artifacts:
        name = Path(made["name"]).name if made.get("name") else Path(made["file"]).name
        if not (folder / name).exists():
            part = folder / f".{name}.part"
            shutil.copyfile(made["file"], part)
            part.replace(folder / name)
        files.append(f"{under}/{short}/{name}")
    return sorted(files)
