"""Runs inside Blender: build the scene described in ``$GRAPHICS_INPUT_DIR/scene.json`` (checked by
``tools/media.py``), render ``scene.png`` and save ``scene.blend``. The runtime never imports this
file; it hands it to the graphics service."""

import json
import math
import os
import sys
from pathlib import Path

SEGMENTS = 64
FPS = 24


def linear(color):
    """The colour ``#rrggbb`` as Blender counts it."""
    parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]


def letter_size(size, made):
    """The extent of a text of extent ``made`` that is to fit into ``size``: as large as the width
    and the height allow, in its own proportions, and no deeper than a fifth of its height."""
    fit = min(size[0] / made[0], size[2] / made[2])
    return made[0] * fit, min(size[1], made[2] * fit / 5), made[2] * fit


def main():
    import bpy
    import mathutils

    spec = json.loads((Path(os.environ["GRAPHICS_INPUT_DIR"]) / "scene.json").read_text("utf-8"))
    args = sys.argv[sys.argv.index("--") + 1 :]
    out = Path(args[args.index("--out") + 1])
    out.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    def material(color, finish):
        mat = bpy.data.materials.new(finish)
        mat.use_nodes = True
        node = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        rgba = (*linear(color), 1.0)
        node.inputs["Base Color"].default_value = rgba
        node.inputs["Roughness"].default_value = {
            "matte": 0.8, "glossy": 0.15, "metal": 0.25, "glass": 0.02, "glow": 0.5
        }[finish]
        node.inputs["Metallic"].default_value = float(finish == "metal")
        node.inputs["Transmission Weight"].default_value = float(finish == "glass")
        if finish == "glow":
            node.inputs["Emission Color"].default_value = rgba
            node.inputs["Emission Strength"].default_value = 4.0
        return mat

    def add(thing):
        shape = thing["shape"]
        if shape == "box":
            bpy.ops.mesh.primitive_cube_add(size=1)
        elif shape == "sphere":
            bpy.ops.mesh.primitive_uv_sphere_add(radius=0.5, segments=SEGMENTS, ring_count=32)
        elif shape == "cylinder":
            bpy.ops.mesh.primitive_cylinder_add(radius=0.5, depth=1, vertices=SEGMENTS)
        elif shape == "cone":
            bpy.ops.mesh.primitive_cone_add(radius1=0.5, depth=1, vertices=SEGMENTS)
        elif shape == "torus":
            bpy.ops.mesh.primitive_torus_add(
                major_radius=0.35, minor_radius=0.15, major_segments=96, minor_segments=32
            )
        else:
            bpy.ops.object.text_add()
            made = bpy.context.object
            made.data.body = thing["text"].strip() or "?"
            made.data.align_x, made.data.align_y = "CENTER", "CENTER"
            made.data.extrude = 0.05
            bpy.ops.object.convert(target="MESH")
            # Upright, to be read from the front: its height is along z and its depth along y.
            bpy.context.object.data.transform(mathutils.Matrix.Rotation(math.pi / 2, 4, "X"))
        made = bpy.context.object
        bpy.context.view_layer.update()
        if shape in ("torus", "text"):  # not one metre in every direction to begin with
            size = letter_size(thing["size"], made.dimensions) if shape == "text" else thing["size"]
            pairs = zip(size, made.dimensions, strict=True)
            made.scale = [wanted / now if now else 1 for wanted, now in pairs]
        else:
            made.scale = thing["size"]
        made.name = made.data.name = thing["name"]
        made.location = thing["at"]
        made.rotation_euler = [math.radians(a) for a in thing["turn"]]
        made.data.materials.append(material(thing["color"], thing["finish"]))
        if shape in ("sphere", "torus", "cylinder", "cone"):
            made.select_set(True)
            bpy.ops.object.shade_smooth_by_angle(angle=math.radians(40))

    for thing in spec["things"]:
        add(thing)
    if spec["floor"]:
        bpy.ops.mesh.primitive_plane_add(size=200)
        bpy.context.object.name = "floor"
        bpy.context.object.data.materials.append(material(spec["floor"], "matte"))

    target = bpy.data.objects.new("target", None)
    target.location = spec["camera_to"]
    scene.collection.objects.link(target)

    def aim(made):
        look = made.constraints.new("TRACK_TO")
        look.target, look.track_axis, look.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"

    x, y, z = spec["camera_to"]
    reach = max(math.dist(spec["camera_at"], spec["camera_to"]), 1.0)
    if spec["light"] == "studio":
        for dx, dy, dz, power, size in ((-0.6, -0.7, 0.9, 20, 0.5), (0.8, -0.2, 0.6, 4, 0.4)):
            bpy.ops.object.light_add(
                type="AREA", location=(x + dx * reach, y + dy * reach, z + dz * reach)
            )
            bpy.context.object.data.energy = power * reach**2
            bpy.context.object.data.size = size * reach
            aim(bpy.context.object)
    else:
        low = spec["light"] == "evening"
        bpy.ops.object.light_add(type="SUN", rotation=(math.radians(78 if low else 45), 0, 0.7))
        bpy.context.object.data.energy = 3.0
        bpy.context.object.data.angle = math.radians(3 if low else 1)
        if low:
            bpy.context.object.data.color = (1.0, 0.55, 0.25)

    world = bpy.data.worlds.new("world")
    world.use_nodes = True
    sky = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    sky.inputs["Color"].default_value = (*linear(spec["background"]), 1.0)
    sky.inputs["Strength"].default_value = 0.25 if spec["light"] == "evening" else 0.6
    if spec["light"] == "studio":  # seen as bright, but it lights less, so that forms get shadows
        nodes, links = world.node_tree.nodes, world.node_tree.links
        ray, strength = nodes.new("ShaderNodeLightPath"), nodes.new("ShaderNodeMapRange")
        strength.inputs["To Min"].default_value, strength.inputs["To Max"].default_value = 0.25, 0.6
        links.new(ray.outputs["Is Camera Ray"], strength.inputs["Value"])
        links.new(strength.outputs["Result"], sky.inputs["Strength"])
    scene.world = world

    bpy.ops.object.camera_add(location=spec["camera_at"])
    camera = scene.camera = bpy.context.object
    camera.data.clip_end = 1000
    aim(camera)
    scene.render.fps = FPS
    if spec["turntable_seconds"]:
        pivot = bpy.data.objects.new("pivot", None)
        pivot.location = spec["camera_to"]
        scene.collection.objects.link(pivot)
        bpy.context.view_layer.update()
        camera.parent = pivot
        camera.matrix_parent_inverse = pivot.matrix_world.inverted()
        frames = spec["turntable_seconds"] * FPS
        scene.frame_start, scene.frame_end = 1, frames
        turn = pivot.driver_add("rotation_euler", 2).driver  # evenly, without key frames
        turn.type = "SCRIPTED"
        turn.expression = f"(frame - 1) * {math.tau / frames!r}"
        scene.frame_set(1)

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = spec["samples"]
    scene.cycles.use_denoising = True
    scene.render.resolution_x, scene.render.resolution_y = spec["width"], spec["height"]
    scene.render.filepath = str(out / "scene.png")
    bpy.ops.render.render(write_still=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "scene.blend"))


if __name__ == "__main__":
    main()
