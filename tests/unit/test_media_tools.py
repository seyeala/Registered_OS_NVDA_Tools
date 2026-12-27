"""ADR-0018: the media tools, against a stand-in for the graphics service, and ``only`` of an MCP
entry."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent, ToolFailed
from pydantic_ai.models.test import TestModel

from agent_runtime import tools
from agent_runtime.contracts import AgentDef, ConfigError, RuntimeConfig, ToolEntry
from agent_runtime.tools import blender_scene, media

BOX = {"name": "crate", "shape": "box", "at": [0, 0, 0.5]}
CTX: Any = SimpleNamespace(run_id="run-1", tool_call_id="call-1")

# Answers as the real service does, and writes down what it was asked.
SERVICE = """
import json, pathlib, sys
home = pathlib.Path(__file__).parent
args = sys.argv[1:]
seen = {"args": args}
if "--input" in args:
    seen["scene"] = json.loads(pathlib.Path(args[args.index("--input") + 1]).read_text())
with open(home / "asked.jsonl", "a") as f:
    f.write(json.dumps(seen) + "\\n")
fault = home / "fault"
state = (home / "state").read_text() if (home / "state").exists() else "completed"
kind = "check" if (home / "check").exists() else "render"
job = {"id": "job_" + "a" * 32, "state": state, "kind": kind, "error": None}
if fault.exists():
    job["error"] = {"code": "low_disk", "message": fault.read_text()}
if args[:2] == ["job", "status"]:
    out = {"job": job}
elif args[:2] == ["job", "logs"]:
    out = {"lines": ["it broke in " + str(home / "media" / "x.blend")]}
elif args[:2] == ["job", "result"] and kind == "check":
    report = home / "store" / "report.json"
    out = {"artifacts": [{"file": str(report)}],
           "result": {"details": {"passed": False, "warnings": [{"code": "cropped"}]}}}
elif args[:2] == ["job", "result"]:
    out = {"artifacts": [{"file": str(home / "store" / "scene.png")}]}
elif state == "refused":
    out = {"ok": False, "error": {"code": "low_disk", "message": "no room"}}
else:
    out = {"job_id": job["id"], "state": "queued", "created": True}
print(json.dumps({"ok": True, **out}))
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "media").mkdir()
    (tmp_path / "store").mkdir()
    (tmp_path / "store/scene.png").write_bytes(b"picture")
    (tmp_path / "service.py").write_text(SERVICE)
    monkeypatch.setenv("AGENT_RT_MEDIA_ROOT", str(tmp_path / "media"))
    command = json.dumps([sys.executable, str(tmp_path / "service.py")])
    monkeypatch.setenv("AGENT_RT_GRAPHICS", command)
    return tmp_path


def asked(home: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (home / "asked.jsonl").read_text().splitlines()]


def test_a_scene_becomes_a_job_and_its_files(home: Path) -> None:
    scene = media.Scene.model_validate({"things": [{**BOX, "color": "#ff0000"}]})
    made = media.render_scene(CTX, scene, 320, 180, 16)
    assert media.render_scene(CTX, scene, 320, 180, 16) == made
    first, again = asked(home)
    assert first["args"][:3] == ["run-script", "--file", str(media.SCRIPT)]
    assert first["args"][-2:] == again["args"][-2:] and first["args"][-2] == "--key"
    assert first["scene"]["things"][0]["color"] == "#ff0000" and first["scene"]["width"] == 320
    done = media.render_result(made["job_id"], 0)
    assert done == {"state": "completed", "files": ["renders/job_aaaaaaaaaaaa/scene.png"]}
    assert (home / "media" / done["files"][0]).read_bytes() == b"picture"
    assert media.render_result(made["job_id"], 0) == done


def test_a_job_that_is_not_done(home: Path) -> None:
    job = "job_" + "a" * 32
    (home / "state").write_text("running")
    assert media.render_result(job, 0) == {"state": "running"}
    (home / "state").write_text("failed")
    failed = media.render_result(job, 0)
    assert failed["state"] == "failed" and "it broke" in failed["log"]
    assert str(home) not in failed["log"]
    (home / "state").write_text("refused")
    with pytest.raises(ToolFailed, match="low_disk: no room"):
        media.render_scene(CTX, media.Scene.model_validate({"things": [BOX]}))
    with pytest.raises(ToolFailed, match="not a job id"):
        media.render_result("job_1 --id x", 0)


def test_a_blocked_job_says_why(home: Path) -> None:
    (home / "state").write_text("blocked")
    (home / "fault").write_text(f"no room beside {home / 'media'}")
    blocked = media.render_result("job_" + "a" * 32, 1800)
    assert blocked["state"] == "blocked"
    assert blocked["error"] == "low_disk: no room beside media"


@pytest.mark.parametrize("size", [(1, 1, 0.3), (0.3, 0.3, 0.3), (0.95, 0.12, 0.05), (8, 0.1, 8)])
def test_letters_keep_their_shape(size: tuple[float, float, float]) -> None:
    made = (3.0, 0.1, 0.7)
    x, y, z = blender_scene.letter_size(size, made)
    assert x / z == pytest.approx(made[0] / made[2])
    assert x <= size[0] + 1e-9 and y <= size[1] and z <= size[2] + 1e-9
    assert y <= z / 5 + 1e-9
    assert x == pytest.approx(size[0]) or z == pytest.approx(size[2])


@pytest.mark.parametrize(
    ("turn", "camera", "backwards"),
    [((0, 0, 0), (2, -7, 4), False), ((0, 0, 0), (2, 7, 4), True), ((0, 0, 180), (2, 7, 4), False),
     ((0, 0, 90), (7, 0, 1), False), ((0, 0, -90), (7, 0, 1), True),
     ((-90, 0, 0), (0, -1, 9), False), ((90, 0, 0), (0, -1, 9), True)],
)
def test_text_seen_from_behind_is_named(
    home: Path, turn: tuple[float, ...], camera: tuple[float, ...], backwards: bool
) -> None:
    sign = {"name": "sign", "shape": "text", "text": "Hi", "at": [0, 0, 1], "turn": turn}
    scene = media.Scene.model_validate({"things": [BOX, sign], "camera_at": camera})
    made = media.render_scene(CTX, scene)
    assert ("sign" in made.get("warning", "")) is backwards
    assert "crate" not in made.get("warning", "")


def test_the_whole_id_of_a_job_finds_its_folder(home: Path) -> None:
    job = "job_" + "0123456789abcdef" * 2
    folder = home / "media/renders" / job[: media.SHORT]
    folder.mkdir(parents=True)
    (folder / "scene.blend").write_bytes(b"x")
    for name in (job, job[: media.SHORT]):
        assert media._inside(f"renders/{name}/scene.blend") == (folder / "scene.blend").resolve()


def test_a_low_contrast_says_what_it_measures(home: Path) -> None:
    rows = {"floor": {"picture_share": 0.7}, "cup": {"picture_share": 0.06}}
    report = home / "report.json"
    report.write_text(json.dumps({"objects": {"1": rows}}))
    findings: dict[str, Any] = {"warnings": [{"code": "cropped"}, {"code": "low_contrast"}]}
    media._explained(findings, report)
    assert "fill about 6%" in findings["warnings"][1]["note"]
    assert findings["warnings"][0] == {"code": "cropped"}


def test_render_blend_passes_only_what_it_checked(home: Path) -> None:
    (home / "media/a.blend").write_bytes(b"x")
    media.render_blend(CTX, "a.blend", "animation", 640, 360, 8, 1, 24)
    args = asked(home)[0]["args"]
    assert args[:9] == ["render", "--blend", str(home / "media/a.blend"), "--preset", "animation",
                        "--resolution", "640x360", "--samples", "8"]
    assert args[9:11] == ["--frames", "1:24"]
    for wrong in ({"width": 640}, {"last_frame": 3}, {"first_frame": 5, "last_frame": 4},
                  {"first_frame": 1, "last_frame": 601}):
        with pytest.raises(ToolFailed):
            media.render_blend(CTX, "a.blend", **wrong)


def test_a_check_says_what_it_measured(home: Path) -> None:
    for name in ("a.blend", "a.mp4"):
        (home / "media" / name).write_bytes(b"x")
    made = media.check_picture(CTX, "a.blend", ["red ball", "leg*"], ["sign"], 1, 48)
    media.check_picture(CTX, "a.mp4")
    media.picture_views(CTX, "a.blend", ["red ball"], 3)
    scene, video, views = (row["args"][:-2] for row in asked(home))
    assert scene == ["check", "--blend", str(home / "media/a.blend"), "--whole", "red ball",
                     "--whole", "leg*", "--visible", "sign", "--frames", "1:48"]
    assert video == ["check", "--video", str(home / "media/a.mp4")]
    assert views == ["views", "--blend", str(home / "media/a.blend"), "--focus", "red ball",
                     "--frame", "3"]
    small, big = (
        {"in_frame": 0.5, "hidden": 0.1, "picture_share": share, "box": [0, 0, 1, 1], "x": 1}
        for share in (0.1, 0.4)
    )
    report = {"objects": {"1": {"cup": small, "red ball": big}, "24": {"cup": big}}}
    (home / "store/report.json").write_text(json.dumps(report))
    (home / "check").touch()
    done = media.render_result(made["job_id"], 0)
    found = done["findings"]
    assert found["passed"] is False and found["warnings"] == [{"code": "cropped"}]
    assert list(found["objects"]) == ["red ball", "cup"] and found["objects_in_frame"] == "1"
    assert set(found["objects"]["cup"]) == {"in_frame", "hidden", "picture_share", "box"}
    for path, wrong in (("a.mp4", {"whole": ["x"]}), ("a.blend", {"first_frame": 1}),
                        ("a.blend", {"first_frame": 5, "last_frame": 1})):
        with pytest.raises(ToolFailed):
            media.check_picture(CTX, path, **wrong)


async def test_a_name_is_never_an_option(home: Path) -> None:
    (home / "media/a.blend").write_bytes(b"x")
    schema = Agent(TestModel(), tools=[media.check_picture, media.picture_views])
    for name in ("--project", "-x", "a&b", "a%PATH%", 'a"b', "a|b"):
        for tool, field in (("check_picture", "whole"), ("picture_views", "focus")):
            args = {"path": "a.blend", "blend": "a.blend", field: [name]}
            checked = schema._function_toolset.tools[tool].function_schema.validator
            with pytest.raises(ValidationError):
                checked.validate_python(args)


@pytest.mark.parametrize(
    "path",
    ["../service.py", "/etc/passwd", "C:/x.mp4", "a/../../b.mp4", "-y.mp4", "a%d.png", "",
     "a//b.mp4", "concat:a.mp4|b.mp4", "link/x.mp4", "a.mp4.", ".aci/x.mp4"],
)
def test_only_plain_names_inside_the_folder(home: Path, path: str) -> None:
    (home / "outside").mkdir()
    (home / "outside/x.mp4").write_bytes(b"x")
    (home / "media/link").symlink_to(home / "outside")
    (home / "media/in.mp4").write_bytes(b"x")
    with pytest.raises(ToolFailed):
        media.media_info(path)
    with pytest.raises(ToolFailed):
        media.media_convert("in.mp4", path)


def test_the_folders_own_name_may_stand_in_front(home: Path) -> None:
    (home / "media/still.blend").write_bytes(b"x")
    assert media._source("media/still.blend", {".blend"}) == home / "media/still.blend"
    assert media._inside("media/new.mp4") == home / "media/new.mp4"
    with pytest.raises(ToolFailed):
        media._inside("media/../../service.py")
    # A real folder of that name inside comes first.
    (home / "media/media").mkdir()
    assert media._inside("media/new.mp4") == home / "media/media/new.mp4"


@pytest.mark.parametrize(
    "wrong",
    [
        {"things": []},
        {"things": [{**BOX, "shape": "monkey"}]},
        {"things": [{**BOX, "color": "red"}]},
        {"things": [{**BOX, "script": "import os"}]},
        {"things": [BOX], "turntable_seconds": 60},
        {"things": [BOX, {**BOX, "name": "Crate"}]},
        {"things": [{**BOX, "name": "floor"}]},
        {"things": [{**BOX, "name": "--input"}]},
    ],
)
def test_a_scene_is_checked(wrong: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        media.Scene.model_validate(wrong)


def test_what_is_not_set_up_is_said(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scene = media.Scene.model_validate({"things": [BOX]})
    for value in ("", "[1]", "[broken"):
        monkeypatch.setenv("AGENT_RT_GRAPHICS", value)
        with pytest.raises(ToolFailed, match="AGENT_RT_GRAPHICS"):
            media.render_scene(CTX, scene)
    monkeypatch.delenv("AGENT_RT_MEDIA_ROOT")
    with pytest.raises(ToolFailed, match="AGENT_RT_MEDIA_ROOT"):
        media.media_info("a.mp4")


def test_ffmpeg_is_told_what_it_may_open(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (home / "media/in.mp4").write_bytes(b"x")
    (home / "media/list.m3u8").write_text("#EXTM3U")
    seen: list[list[str]] = []

    def run(argv: list[str], seconds: float) -> Any:
        seen.append(argv)
        Path(argv[-1]).write_bytes(b"new")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(media, "_run", run)
    assert media.media_convert("in.mp4", "out/a.gif", 1.5, 2, 321, 10) == {
        "path": "out/a.gif", "bytes": 3,
    }
    argv = " ".join(seen[0])
    assert "-protocol_whitelist file -format_whitelist mov," in argv and "hls" not in argv
    assert "-ss 1.5 -i" in argv and "-t 2 -vf fps=10,scale=320:-2" in argv
    for source, target in (("list.m3u8", "b.mp4"), ("in.mp4", "out/a.gif"), ("in.mp4", "b.exe")):
        with pytest.raises(ToolFailed):
            media.media_convert(source, target)
    assert len(seen) == 1 and [p.name for p in (home / "media/out").iterdir()] == ["a.gif"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not on this machine")
def test_with_the_real_ffmpeg(home: Path) -> None:
    folder = home / "media"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=321x241:rate=10:duration=2",
         "-f", "lavfi", "-i", "sine=duration=2", "-c:v", "ffv1", str(folder / "in.mkv")],
        check=True,
    )
    media.media_convert("in.mkv", "out.mp4", seconds=1)
    info = media.media_info("out.mp4")
    assert 0.9 < float(info["seconds"]) < 1.2
    assert {(s["codec_type"], s.get("width")) for s in info["streams"]} == {
        ("video", 320), ("audio", None),
    }
    media.media_convert("in.mkv", "still.png", start=0.5, width=160)
    assert media.media_info("still.png")["streams"][0]["width"] == 160
    media.media_convert("in.mkv", "sound.mp3")
    # A playlist under another name is not followed.
    (folder / "trick.mp4").write_text(f"#EXTM3U\n#EXTINF:1,\nfile://{folder}/in.mkv\n")
    with pytest.raises(ToolFailed, match="cannot read"):
        media.media_info("trick.mp4")
    with pytest.raises(ToolFailed, match="no file was made") as caught:
        media.media_convert("trick.mp4", "b.mp4")
    assert str(home) not in str(caught.value) and not (folder / "b.mp4").exists()


def workbench(only: list[str]) -> tuple[AgentDef, RuntimeConfig]:
    entry = ToolEntry(
        id="t.server", kind="mcp", transport="stdio", endpoint_env="FAKE_SERVER", only=only,
        effects="read", approval="never", status="enabled",
    )
    agent = AgentDef(id="a", instructions="x", model_profile="test/chat", tools=["t.server"])
    return agent, RuntimeConfig(providers={}, tools={"t.server": entry}, agents={}, modes={})


async def test_single_tools_of_a_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = tmp_path / "server.py"
    server.write_text(
        "from mcp.server.mcpserver import MCPServer\nm = MCPServer('s')\n"
        "@m.tool()\ndef status() -> str:\n    return 'all well'\n"
        "@m.tool(name='wb.now')\ndef now() -> str:\n    return 'it is noon'\n"
        "@m.tool()\ndef erase() -> str:\n    return 'gone'\nm.run()\n"
    )
    monkeypatch.setenv("FAKE_SERVER", f"python {shlex.quote(str(server))}")

    async def offered(only: list[str]) -> list[str]:
        agent_def, cfg = workbench(only)
        agent = Agent(TestModel(), toolsets=tools.build_toolsets(agent_def, cfg, lambda fn: fn))
        return sorted(tool["name"] for tool in await tools.catalog(agent, cfg))

    assert await offered([]) == ["erase", "status", "wb.now"]
    assert await offered(["status", "wb.now"]) == ["status", "wb_now"]
    agent_def, cfg = workbench(["wb.now"])
    agent = Agent(TestModel(), toolsets=tools.build_toolsets(agent_def, cfg, lambda fn: fn))
    async with agent:
        assert "it is noon" in (await agent.run("x")).output
    with pytest.raises(ConfigError, match="signs alone"):
        await offered(["wb.now", "wb_now"])
    with pytest.raises(ConfigError, match="only names unknown tools"):
        await offered(["status", "none"])
    monkeypatch.delenv("FAKE_SERVER")
    with pytest.raises(ConfigError, match="endpoint_env"):
        await offered([])
