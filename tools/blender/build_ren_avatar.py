"""Build Ren's original rigged VRM/GLB avatar from approved design sheets.

Run with the portable Blender bundled in .tools. The result is intentionally
procedural and deterministic so the editable source, runtime model, VRM, and
preview can be regenerated together.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


ROOT = Path(r"D:\Ren Ai")
MODEL_DIR = ROOT / "assets" / "3d" / "model"
ARTIFACT_DIR = ROOT / "artifacts" / "3d"
BLEND_PATH = MODEL_DIR / "RenAvatar.blend"
VRM_PATH = ARTIFACT_DIR / "RenAvatar.vrm"
GLB_PATH = ARTIFACT_DIR / "RenAvatar.runtime.glb"
PREVIEW_PATH = ARTIFACT_DIR / "ren-avatar-preview-v1.png"
MODEL_DIR.mkdir(parents=True, exist_ok=True)
ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)


COLORS = {
    "skin": (0.46, 0.225, 0.115, 1.0),
    "skin_light": (0.62, 0.33, 0.18, 1.0),
    "hair": (0.008, 0.012, 0.025, 1.0),
    "hair_highlight": (0.025, 0.045, 0.09, 1.0),
    "indigo": (0.018, 0.035, 0.12, 1.0),
    "indigo_light": (0.035, 0.075, 0.24, 1.0),
    "undersuit": (0.008, 0.012, 0.03, 1.0),
    "copper": (0.56, 0.235, 0.11, 1.0),
    "cyan": (0.0, 0.62, 1.0, 1.0),
    "violet": (0.34, 0.10, 1.0, 1.0),
    "eye_white": (0.78, 0.88, 1.0, 1.0),
    "iris": (0.15, 0.20, 0.78, 1.0),
    "pupil": (0.005, 0.008, 0.02, 1.0),
    "lip": (0.47, 0.10, 0.10, 1.0),
    "mouth": (0.055, 0.008, 0.012, 1.0),
    "panel": (0.035, 0.20, 0.55, 0.52),
}


def clean_scene() -> None:
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablocks in (
        bpy.data.meshes,
        bpy.data.curves,
        bpy.data.armatures,
        bpy.data.materials,
        bpy.data.cameras,
        bpy.data.lights,
    ):
        for block in list(datablocks):
            if block.users == 0:
                datablocks.remove(block)


def collection(name: str) -> bpy.types.Collection:
    value = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(value)
    return value


def move_to_collection(obj: bpy.types.Object, target: bpy.types.Collection) -> None:
    for current in list(obj.users_collection):
        current.objects.unlink(obj)
    target.objects.link(obj)


def make_material(
    name: str,
    rgba: tuple[float, float, float, float],
    *,
    metallic: float = 0.0,
    roughness: float = 0.5,
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = rgba
    mat.use_nodes = True
    mat.surface_render_method = "DITHERED" if rgba[3] < 0.999 else "DITHERED"
    node = mat.node_tree.nodes.get("Principled BSDF")
    if node:
        node.inputs["Base Color"].default_value = rgba
        node.inputs["Metallic"].default_value = metallic
        node.inputs["Roughness"].default_value = roughness
        node.inputs["Alpha"].default_value = rgba[3]
        if emission_strength:
            node.inputs["Emission Color"].default_value = rgba
            node.inputs["Emission Strength"].default_value = emission_strength
    return mat


def smooth(obj: bpy.types.Object, bevel: float = 0.0, subdiv: int = 0) -> bpy.types.Object:
    if obj.type == "MESH":
        for poly in obj.data.polygons:
            poly.use_smooth = True
        if bevel:
            modifier = obj.modifiers.new("EdgeSoftening", "BEVEL")
            modifier.width = bevel
            modifier.segments = 2
        if subdiv:
            modifier = obj.modifiers.new("SurfaceSmoothing", "SUBSURF")
            modifier.levels = subdiv
            modifier.render_levels = subdiv
    return obj


def uv_sphere(
    name: str,
    location: tuple[float, float, float],
    scale: tuple[float, float, float],
    material: bpy.types.Material,
    target: bpy.types.Collection,
    *,
    segments: int = 32,
    rings: int = 20,
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=segments,
        ring_count=rings,
        location=location,
    )
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(material)
    smooth(obj)
    move_to_collection(obj, target)
    return obj


def cylinder_between(
    name: str,
    start: tuple[float, float, float],
    end: tuple[float, float, float],
    radius: float | tuple[float, float],
    material: bpy.types.Material,
    target: bpy.types.Collection,
    *,
    vertices: int = 24,
) -> bpy.types.Object:
    a, b = Vector(start), Vector(end)
    delta = b - a
    midpoint = (a + b) * 0.5
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=vertices,
        radius=1.0,
        depth=delta.length,
        location=midpoint,
    )
    obj = bpy.context.object
    obj.name = name
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = delta.to_track_quat("Z", "Y")
    rx, ry = (radius, radius) if isinstance(radius, (int, float)) else radius
    obj.scale.x = rx
    obj.scale.y = ry
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(material)
    smooth(obj, bevel=min(rx, ry) * 0.2)
    move_to_collection(obj, target)
    return obj


def cone_between(
    name: str,
    start: tuple[float, float, float],
    end: tuple[float, float, float],
    radius_a: float,
    radius_b: float,
    material: bpy.types.Material,
    target: bpy.types.Collection,
) -> bpy.types.Object:
    a, b = Vector(start), Vector(end)
    delta = b - a
    bpy.ops.mesh.primitive_cone_add(
        vertices=24,
        radius1=radius_a,
        radius2=radius_b,
        depth=delta.length,
        location=(a + b) * 0.5,
    )
    obj = bpy.context.object
    obj.name = name
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = delta.to_track_quat("Z", "Y")
    obj.data.materials.append(material)
    smooth(obj, bevel=min(radius_a, radius_b) * 0.12)
    move_to_collection(obj, target)
    return obj


def curve_tube(
    name: str,
    points: list[tuple[float, float, float]],
    radius: float,
    material: bpy.types.Material,
    target: bpy.types.Collection,
    *,
    cyclic: bool = False,
) -> bpy.types.Object:
    curve = bpy.data.curves.new(name + "Data", "CURVE")
    curve.dimensions = "3D"
    curve.resolution_u = 3
    curve.bevel_depth = radius
    curve.bevel_resolution = 3
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(len(points) - 1)
    for point, co in zip(spline.bezier_points, points):
        point.co = co
        point.handle_left_type = "AUTO"
        point.handle_right_type = "AUTO"
    spline.use_cyclic_u = cyclic
    obj = bpy.data.objects.new(name, curve)
    target.objects.link(obj)
    curve.materials.append(material)
    return obj


def diamond(
    name: str,
    location: tuple[float, float, float],
    scale: tuple[float, float, float],
    material: bpy.types.Material,
    target: bpy.types.Collection,
) -> bpy.types.Object:
    vertices = [
        (0, 0, 1.0),
        (0, 0, -1.0),
        (1.0, 0, 0),
        (-1.0, 0, 0),
        (0, 1.0, 0),
        (0, -1.0, 0),
    ]
    faces = [
        (0, 2, 4), (0, 4, 3), (0, 3, 5), (0, 5, 2),
        (1, 4, 2), (1, 3, 4), (1, 5, 3), (1, 2, 5),
    ]
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    target.objects.link(obj)
    obj.name = name
    obj.location = location
    obj.scale = scale
    obj.data.materials.append(material)
    return obj


def quad_mesh(
    name: str,
    vertices: list[tuple[float, float, float]],
    faces: list[tuple[int, ...]],
    material: bpy.types.Material,
    target: bpy.types.Collection,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    target.objects.link(obj)
    mesh.materials.append(material)
    return obj


def add_bone(
    armature: bpy.types.Armature,
    name: str,
    head: tuple[float, float, float],
    tail: tuple[float, float, float],
    parent: str | None = None,
    connected: bool = False,
) -> None:
    bone = armature.edit_bones.new(name)
    bone.head = head
    bone.tail = tail
    if parent:
        bone.parent = armature.edit_bones[parent]
        bone.use_connect = connected


def create_armature(target: bpy.types.Collection) -> bpy.types.Object:
    data = bpy.data.armatures.new("RenRig")
    obj = bpy.data.objects.new("RenRig", data)
    target.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")

    add_bone(data, "root", (0, 0, 0.0), (0, 0, 0.12))
    add_bone(data, "hips", (0, 0, 0.92), (0, 0, 1.06), "root")
    add_bone(data, "spine", (0, 0, 1.06), (0, 0, 1.25), "hips", True)
    add_bone(data, "chest", (0, 0, 1.25), (0, 0, 1.43), "spine", True)
    add_bone(data, "upperChest", (0, 0, 1.43), (0, 0, 1.54), "chest", True)
    add_bone(data, "neck", (0, 0, 1.54), (0, 0, 1.64), "upperChest", True)
    add_bone(data, "head", (0, 0, 1.64), (0, 0, 1.92), "neck", True)
    add_bone(data, "jaw", (0, -0.11, 1.77), (0, -0.15, 1.69), "head")
    add_bone(data, "leftEye", (0.072, -0.11, 1.80), (0.072, -0.19, 1.80), "head")
    add_bone(data, "rightEye", (-0.072, -0.11, 1.80), (-0.072, -0.19, 1.80), "head")

    for side, sign in (("left", 1), ("right", -1)):
        add_bone(data, side + "Shoulder", (0.10 * sign, 0, 1.50), (0.23 * sign, 0, 1.49), "upperChest")
        add_bone(data, side + "UpperArm", (0.23 * sign, 0, 1.49), (0.52 * sign, 0, 1.38), side + "Shoulder", True)
        add_bone(data, side + "LowerArm", (0.52 * sign, 0, 1.38), (0.80 * sign, 0, 1.26), side + "UpperArm", True)
        add_bone(data, side + "Hand", (0.80 * sign, 0, 1.26), (0.96 * sign, -0.005, 1.19), side + "LowerArm", True)
        add_bone(data, side + "UpperLeg", (0.095 * sign, 0, 0.98), (0.10 * sign, 0, 0.57), "hips")
        add_bone(data, side + "LowerLeg", (0.10 * sign, 0, 0.57), (0.095 * sign, 0, 0.14), side + "UpperLeg", True)
        add_bone(data, side + "Foot", (0.095 * sign, 0, 0.14), (0.095 * sign, -0.16, 0.06), side + "LowerLeg", True)
        add_bone(data, side + "Toes", (0.095 * sign, -0.16, 0.06), (0.095 * sign, -0.27, 0.055), side + "Foot", True)
        add_bone(data, side + "ThumbProximal", (0.84 * sign, -0.01, 1.23), (0.90 * sign, -0.05, 1.19), side + "Hand")
        add_bone(data, side + "ThumbDistal", (0.90 * sign, -0.05, 1.19), (0.95 * sign, -0.06, 1.17), side + "ThumbProximal", True)
        for finger, z_offset in (("Index", 0.018), ("Middle", 0.0), ("Ring", -0.014)):
            start = (0.84 * sign, -0.015, 1.22 + z_offset)
            middle = (0.90 * sign, -0.025, 1.20 + z_offset)
            end = (0.95 * sign, -0.03, 1.18 + z_offset)
            add_bone(data, side + finger + "Proximal", start, middle, side + "Hand")
            add_bone(data, side + finger + "Distal", middle, end, side + finger + "Proximal", True)

    # Dynamic chains: high ponytail, side locks, and split coat panels.
    pony_points = [
        (0.01, 0.09, 1.94),
        (0.08, 0.15, 2.02),
        (0.18, 0.18, 1.94),
        (0.29, 0.18, 1.78),
        (0.34, 0.17, 1.58),
        (0.30, 0.16, 1.37),
        (0.22, 0.14, 1.18),
    ]
    for index in range(len(pony_points) - 1):
        add_bone(
            data,
            f"ponytail{index + 1:02d}",
            pony_points[index],
            pony_points[index + 1],
            "head" if index == 0 else f"ponytail{index:02d}",
            index > 0,
        )
    for side, sign in (("L", 1), ("R", -1)):
        chain = [
            (0.075 * sign, -0.08, 1.88),
            (0.12 * sign, -0.13, 1.71),
            (0.14 * sign, -0.10, 1.52),
        ]
        for index in range(2):
            add_bone(data, f"sideLock{side}{index + 1}", chain[index], chain[index + 1], "head" if index == 0 else f"sideLock{side}{index}", index > 0)
        coat = [(0.14 * sign, 0.02, 1.05), (0.20 * sign, 0.04, 0.70), (0.22 * sign, 0.06, 0.33)]
        for index in range(2):
            add_bone(data, f"coat{side}{index + 1}", coat[index], coat[index + 1], "hips" if index == 0 else f"coat{side}{index}", index > 0)

    bpy.ops.object.mode_set(mode="OBJECT")
    obj.show_in_front = True
    obj.data.display_type = "OCTAHEDRAL"
    return obj


def rigid_skin(obj: bpy.types.Object, armature: bpy.types.Object, bone: str) -> None:
    if obj.type == "CURVE":
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.convert(target="MESH")
    group = obj.vertex_groups.new(name=bone)
    group.add(list(range(len(obj.data.vertices))), 1.0, "REPLACE")
    modifier = obj.modifiers.new("RenRig", "ARMATURE")
    modifier.object = armature
    obj.parent = armature


def add_shape_key_scaled(obj: bpy.types.Object, name: str, sx: float, sz: float, dz: float = 0.0) -> None:
    key = obj.shape_key_add(name=name)
    basis = obj.data.shape_keys.key_blocks["Basis"]
    center = sum((vertex.co for vertex in basis.data), Vector()) / len(basis.data)
    for source, target in zip(basis.data, key.data):
        relative = source.co - center
        target.co = center + Vector((relative.x * sx, relative.y, relative.z * sz + dz))


def build_character(armature: bpy.types.Object, geo: bpy.types.Collection, fx: bpy.types.Collection) -> dict[str, bpy.types.Object]:
    materials = {
        key: make_material(
            "Ren_" + key.title(),
            color,
            metallic=0.45 if key in {"copper", "cyan", "violet"} else 0.0,
            roughness=0.23 if key in {"hair", "hair_highlight", "copper"} else 0.48,
            emission_strength=2.0 if key in {"cyan", "violet"} else 0.0,
        )
        for key, color in COLORS.items()
    }
    m = materials
    objects: dict[str, bpy.types.Object] = {}

    # Lower body and boots.
    for side, sign in (("L", 1), ("R", -1)):
        bone_side = "left" if side == "L" else "right"
        thigh = cylinder_between(f"Thigh_{side}", (0.095 * sign, 0, 0.96), (0.10 * sign, 0, 0.57), (0.078, 0.070), m["indigo"], geo)
        shin = cylinder_between(f"Shin_{side}", (0.10 * sign, 0, 0.58), (0.095 * sign, 0, 0.17), (0.062, 0.055), m["undersuit"], geo)
        boot = cylinder_between(f"Boot_{side}", (0.095 * sign, 0.015, 0.42), (0.095 * sign, 0, 0.095), (0.082, 0.075), m["indigo"], geo)
        foot = uv_sphere(f"Foot_{side}", (0.095 * sign, -0.10, 0.075), (0.082, 0.17, 0.055), m["indigo"], geo, segments=24, rings=14)
        knee = diamond(f"KneeCrystal_{side}", (0.095 * sign, -0.073, 0.48), (0.023, 0.012, 0.04), m["cyan"], fx)
        boot_trim = curve_tube(f"BootTrim_{side}", [(0.03 * sign, -0.07, 0.20), (0.095 * sign, -0.082, 0.16), (0.16 * sign, -0.07, 0.20)], 0.008, m["copper"], fx)
        for obj, bone in ((thigh, bone_side + "UpperLeg"), (shin, bone_side + "LowerLeg"), (boot, bone_side + "LowerLeg"), (foot, bone_side + "Foot"), (knee, bone_side + "LowerLeg"), (boot_trim, bone_side + "LowerLeg")):
            rigid_skin(obj, armature, bone)

    hips = uv_sphere("HipSuit", (0, 0, 1.00), (0.195, 0.125, 0.15), m["indigo"], geo)
    rigid_skin(hips, armature, "hips")
    belt = curve_tube("CopperWaist", [(-0.20, -0.10, 1.05), (0, -0.145, 1.00), (0.20, -0.10, 1.05)], 0.012, m["copper"], fx)
    rigid_skin(belt, armature, "hips")

    # Torso: fitted indigo wrap with dark under-layer and copper seam.
    undersuit = uv_sphere("TorsoUndersuit", (0, 0.006, 1.31), (0.205, 0.125, 0.285), m["undersuit"], geo)
    tunic = uv_sphere("IndigoWrapTunic", (0, -0.01, 1.34), (0.215, 0.132, 0.27), m["indigo"], geo)
    rigid_skin(undersuit, armature, "chest")
    rigid_skin(tunic, armature, "chest")
    wrap = curve_tube("CopperWrapSeam", [(-0.13, -0.15, 1.53), (-0.04, -0.164, 1.37), (0.06, -0.155, 1.20), (0.17, -0.13, 1.05)], 0.012, m["copper"], fx)
    collar = curve_tube("CopperCollar", [(-0.10, -0.10, 1.55), (0, -0.145, 1.50), (0.10, -0.10, 1.55)], 0.011, m["copper"], fx)
    cyan_seam = curve_tube("CyanTorsoCircuit", [(0.04, -0.157, 1.32), (0.09, -0.15, 1.24), (0.14, -0.13, 1.18)], 0.006, m["cyan"], fx)
    for obj in (wrap, collar, cyan_seam):
        rigid_skin(obj, armature, "chest")

    # Arms, hands and small articulated-looking fingers.
    for side, sign in (("L", 1), ("R", -1)):
        bone_side = "left" if side == "L" else "right"
        upper = cylinder_between(f"UpperArm_{side}", (0.24 * sign, 0, 1.48), (0.51 * sign, 0, 1.38), (0.056, 0.052), m["indigo"], geo)
        lower = cylinder_between(f"LowerArm_{side}", (0.52 * sign, 0, 1.38), (0.79 * sign, 0, 1.26), (0.045, 0.041), m["undersuit"], geo)
        cuff = cylinder_between(f"CopperCuff_{side}", (0.69 * sign, 0, 1.31), (0.75 * sign, 0, 1.285), (0.06, 0.055), m["copper"], fx)
        hand = uv_sphere(f"Hand_{side}", (0.86 * sign, -0.005, 1.23), (0.070, 0.038, 0.045), m["skin"], geo, segments=24, rings=14)
        for idx, zoff in enumerate((0.024, 0.008, -0.008, -0.023)):
            finger = cylinder_between(f"Finger_{side}_{idx}", (0.88 * sign, -0.012, 1.225 + zoff), (0.96 * sign, -0.018, 1.195 + zoff), 0.012, m["skin"], geo, vertices=16)
            rigid_skin(finger, armature, bone_side + "Hand")
        thumb = cylinder_between(f"Thumb_{side}", (0.85 * sign, -0.025, 1.22), (0.91 * sign, -0.055, 1.17), 0.014, m["skin"], geo, vertices=16)
        for obj, bone in ((upper, bone_side + "UpperArm"), (lower, bone_side + "LowerArm"), (cuff, bone_side + "LowerArm"), (hand, bone_side + "Hand"), (thumb, bone_side + "Hand")):
            rigid_skin(obj, armature, bone)

    # Neck, head and ears.
    neck = cylinder_between("Neck", (0, 0, 1.52), (0, 0, 1.67), (0.061, 0.057), m["skin"], geo)
    head = uv_sphere("Head", (0, 0, 1.79), (0.138, 0.115, 0.17), m["skin"], geo)
    chin = uv_sphere("Jawline", (0, -0.009, 1.70), (0.105, 0.098, 0.090), m["skin"], geo)
    left_ear = uv_sphere("Ear_L", (0.134, -0.005, 1.79), (0.020, 0.018, 0.040), m["skin"], geo, segments=20, rings=12)
    right_ear = uv_sphere("Ear_R", (-0.134, -0.005, 1.79), (0.020, 0.018, 0.040), m["skin"], geo, segments=20, rings=12)
    for obj in (neck,):
        rigid_skin(obj, armature, "neck")
    for obj in (head, chin, left_ear, right_ear):
        rigid_skin(obj, armature, "head")

    # Anime eyes, pupils, highlights and brows.
    eye_parts: list[bpy.types.Object] = []
    for side, sign in (("L", 1), ("R", -1)):
        bone_side = "left" if side == "L" else "right"
        white = uv_sphere(f"EyeWhite_{side}", (0.054 * sign, -0.126, 1.812), (0.040, 0.009, 0.020), m["eye_white"], geo, segments=24, rings=14)
        iris = uv_sphere(f"Iris_{side}", (0.054 * sign, -0.136, 1.812), (0.014, 0.004, 0.016), m["iris"], geo, segments=24, rings=14)
        pupil = uv_sphere(f"Pupil_{side}", (0.054 * sign, -0.141, 1.812), (0.006, 0.002, 0.010), m["pupil"], geo, segments=20, rings=12)
        shine = uv_sphere(f"EyeShine_{side}", (0.050 * sign, -0.144, 1.819), (0.0035, 0.0015, 0.004), m["eye_white"], fx, segments=16, rings=8)
        brow = curve_tube(f"Brow_{side}", [(0.021 * sign, -0.129, 1.846), (0.054 * sign, -0.136, 1.852), (0.088 * sign, -0.127, 1.844)], 0.0045, m["hair"], geo)
        for obj in (white, iris, pupil, shine, brow):
            rigid_skin(obj, armature, bone_side + "Eye" if obj in (iris, pupil, shine) else "head")
        # Blink shape keys live on the whole visible eye stack.
        for obj in (white, iris, pupil, shine):
            obj.shape_key_add(name="Basis")
            add_shape_key_scaled(obj, "Blink", 1.0, 0.04)
            add_shape_key_scaled(obj, f"Blink_{side}", 1.0, 0.04)
        eye_parts.extend((white, iris, pupil, shine))

    # Mouth rig with phonemes and expressions.
    mouth = uv_sphere("MouthRig", (0, -0.116, 1.716), (0.032, 0.004, 0.005), m["mouth"], geo, segments=24, rings=12)
    mouth.shape_key_add(name="Basis")
    for key, sx, sz, dz in (
        ("aa", 0.95, 3.7, -0.006),
        ("ih", 1.35, 1.25, 0.0),
        ("ou", 0.50, 2.35, -0.003),
        ("ee", 1.50, 0.75, 0.001),
        ("oh", 0.72, 3.0, -0.004),
        ("happy", 1.25, 0.65, 0.012),
        ("sad", 1.05, 0.85, -0.010),
        ("surprised", 0.72, 3.6, -0.006),
        ("relaxed", 1.1, 0.9, 0.004),
    ):
        add_shape_key_scaled(mouth, key, sx, sz, dz)
    rigid_skin(mouth, armature, "jaw")
    objects["mouth"] = mouth
    objects["eye_parts"] = eye_parts

    nose = curve_tube("NoseLine", [(0.0, -0.133, 1.78), (-0.006, -0.143, 1.748), (0.008, -0.14, 1.742)], 0.0035, m["skin_light"], geo)
    rigid_skin(nose, armature, "head")

    # Hair cap, fringe, side locks and large articulated ponytail.
    cap = uv_sphere("HairCap", (0, 0.022, 1.85), (0.150, 0.130, 0.16), m["hair"], geo)
    rigid_skin(cap, armature, "head")
    for idx, (x, z, width, lean) in enumerate(((-0.10, 1.89, 0.052, 0.03), (-0.04, 1.91, 0.060, 0.015), (0.025, 1.91, 0.055, -0.02), (0.085, 1.88, 0.050, -0.035))):
        bang = cone_between(f"Bang_{idx}", (x, -0.135, 1.93), (x + lean, -0.157, z - 0.105), width * 0.82, 0.006, m["hair"], geo)
        rigid_skin(bang, armature, "head")
    lock_l = curve_tube("SideLock_L", [(0.105, -0.075, 1.91), (0.132, -0.115, 1.72), (0.126, -0.08, 1.54)], 0.026, m["hair"], geo)
    lock_r = curve_tube("SideLock_R", [(-0.105, -0.075, 1.91), (-0.132, -0.115, 1.72), (-0.126, -0.08, 1.54)], 0.026, m["hair"], geo)
    rigid_skin(lock_l, armature, "sideLockL1")
    rigid_skin(lock_r, armature, "sideLockR1")
    clasp = diamond("PonytailClasp", (0.015, 0.08, 1.965), (0.055, 0.04, 0.055), m["violet"], fx)
    rigid_skin(clasp, armature, "head")

    pony_points = [(0.01, 0.09, 1.94), (0.08, 0.15, 2.02), (0.18, 0.18, 1.94), (0.29, 0.18, 1.78), (0.34, 0.17, 1.58), (0.30, 0.16, 1.37), (0.22, 0.14, 1.18)]
    for index in range(len(pony_points) - 1):
        radius_a = 0.105 - index * 0.010
        radius_b = max(0.045, radius_a - 0.012)
        segment = cone_between(f"Ponytail_{index + 1}", pony_points[index], pony_points[index + 1], radius_a, radius_b, m["hair"], geo)
        rigid_skin(segment, armature, f"ponytail{index + 1:02d}")
    for offset, mat_key in ((0.028, "hair_highlight"), (-0.035, "cyan")):
        ribbon = curve_tube("PonytailRibbon_" + mat_key, [(x + offset, y - 0.015, z) for x, y, z in pony_points], 0.008 if mat_key == "cyan" else 0.013, m[mat_key], fx)
        rigid_skin(ribbon, armature, "ponytail01")

    # Crystal jewelry.
    pendant = diamond("CollarCrystal", (0, -0.157, 1.50), (0.035, 0.014, 0.055), m["cyan"], fx)
    rigid_skin(pendant, armature, "chest")
    for side, sign in (("L", 1), ("R", -1)):
        earring = diamond(f"Earring_{side}", (0.158 * sign, -0.025, 1.70), (0.018, 0.012, 0.04), m["violet"], fx)
        rigid_skin(earring, armature, "head")

    # Two translucent coat tails with copper trim, each on a spring chain.
    for side, sign in (("L", 1), ("R", -1)):
        verts = [
            (0.02 * sign, 0.06, 1.08),
            (0.22 * sign, 0.04, 1.04),
            (0.28 * sign, 0.07, 0.34),
            (0.05 * sign, 0.08, 0.48),
        ]
        if sign < 0:
            faces = [(0, 3, 2, 1)]
        else:
            faces = [(0, 1, 2, 3)]
        panel = quad_mesh(f"CoatPanel_{side}", verts, faces, m["panel"], geo)
        solid = panel.modifiers.new("PanelThickness", "SOLIDIFY")
        solid.thickness = 0.006
        bevel = panel.modifiers.new("PanelEdge", "BEVEL")
        bevel.width = 0.007
        bevel.segments = 2
        rigid_skin(panel, armature, f"coat{side}1")
        trim = curve_tube(f"CoatTrim_{side}", [verts[0], verts[1], verts[2], verts[3]], 0.009, m["copper"], fx, cyclic=True)
        rigid_skin(trim, armature, f"coat{side}1")

    objects["materials"] = materials
    return objects


def set_vrm_humanoid(armature: bpy.types.Object, mouth: bpy.types.Object, eye_parts: list[bpy.types.Object]) -> None:
    from bl_ext.user_default.vrm.editor.extension_accessor import get_armature_extension

    ext = get_armature_extension(armature.data)
    ext.spec_version = ext.SPEC_VERSION_VRM1
    vrm1 = ext.vrm1
    meta = vrm1.meta
    meta.vrm_name = "Ren"
    meta.version = "1.0.0"
    author = meta.authors.add()
    author.value = "Ren AI project"
    reference = meta.references.add()
    reference.value = "Original character based on the user-approved Ren design sheet"
    meta.copyright_information = "Original Ren character asset"
    meta.avatar_permission = "onlyAuthor"
    meta.commercial_usage = "personalNonProfit"
    meta.credit_notation = "unnecessary"
    meta.modification = "allowModification"
    meta.allow_redistribution = False
    meta.allow_excessively_violent_usage = False
    meta.allow_excessively_sexual_usage = False
    meta.allow_political_or_religious_usage = False
    meta.allow_antisocial_or_hate_usage = False

    mapping = {
        "hips": "hips", "spine": "spine", "chest": "chest", "upper_chest": "upperChest",
        "neck": "neck", "head": "head", "jaw": "jaw", "left_eye": "leftEye", "right_eye": "rightEye",
        "left_shoulder": "leftShoulder", "left_upper_arm": "leftUpperArm", "left_lower_arm": "leftLowerArm", "left_hand": "leftHand",
        "right_shoulder": "rightShoulder", "right_upper_arm": "rightUpperArm", "right_lower_arm": "rightLowerArm", "right_hand": "rightHand",
        "left_upper_leg": "leftUpperLeg", "left_lower_leg": "leftLowerLeg", "left_foot": "leftFoot", "left_toes": "leftToes",
        "right_upper_leg": "rightUpperLeg", "right_lower_leg": "rightLowerLeg", "right_foot": "rightFoot", "right_toes": "rightToes",
        "left_thumb_metacarpal": "leftThumbProximal", "left_thumb_proximal": "leftThumbDistal",
        "right_thumb_metacarpal": "rightThumbProximal", "right_thumb_proximal": "rightThumbDistal",
        "left_index_proximal": "leftIndexProximal", "left_index_intermediate": "leftIndexDistal",
        "right_index_proximal": "rightIndexProximal", "right_index_intermediate": "rightIndexDistal",
        "left_middle_proximal": "leftMiddleProximal", "left_middle_intermediate": "leftMiddleDistal",
        "right_middle_proximal": "rightMiddleProximal", "right_middle_intermediate": "rightMiddleDistal",
        "left_ring_proximal": "leftRingProximal", "left_ring_intermediate": "leftRingDistal",
        "right_ring_proximal": "rightRingProximal", "right_ring_intermediate": "rightRingDistal",
    }
    human_bones = vrm1.humanoid.human_bones
    human_bones.filter_by_human_bone_hierarchy = False
    human_bones.initial_automatic_bone_assignment = False
    for property_name, bone_name in mapping.items():
        if hasattr(human_bones, property_name) and armature.data.bones.get(bone_name):
            getattr(human_bones, property_name).node.bone_name = bone_name

    expressions = vrm1.expressions.preset

    def bind(expression, obj: bpy.types.Object, key: str, weight: float = 1.0) -> None:
        item = expression.morph_target_binds.add()
        item.node.mesh_object_name = obj.name
        item.index = key
        item.weight = weight

    for preset, key in (("aa", "aa"), ("ih", "ih"), ("ou", "ou"), ("ee", "ee"), ("oh", "oh"), ("happy", "happy"), ("sad", "sad"), ("surprised", "surprised"), ("relaxed", "relaxed")):
        bind(getattr(expressions, preset), mouth, key)
    for obj in eye_parts:
        side = "L" if obj.name.endswith("_L") else "R"
        bind(expressions.blink, obj, "Blink")
        bind(expressions.blink_left if side == "L" else expressions.blink_right, obj, f"Blink_{side}")
    expressions.blink.is_binary = False
    expressions.blink_left.is_binary = False
    expressions.blink_right.is_binary = False
    vrm1.look_at.type = "bone"
    vrm1.look_at.offset_from_head_bone = (0.0, -0.075, 0.12)


def add_spring_bones(armature: bpy.types.Object) -> None:
    from bl_ext.user_default.vrm.editor.extension_accessor import get_armature_extension

    spring_bone = get_armature_extension(armature.data).spring_bone1
    collider_group = spring_bone.add_collider_group()
    collider_group.vrm_name = "HeadAndTorso"
    for bone_name, radius in (("head", 0.16), ("upperChest", 0.19), ("hips", 0.18)):
        collider = spring_bone.add_collider(bpy.context, armature)
        collider.node.bone_name = bone_name
        collider.shape_type = "Sphere"
        collider.shape.sphere.radius = radius
        ref = collider_group.colliders.add()
        ref.collider_uuid = collider.uuid

    def spring(name: str, bones: list[str], stiffness: float, drag: float, gravity: float, radius: float) -> None:
        value = spring_bone.add_spring()
        value.vrm_name = name
        value.center.bone_name = "hips"
        group_ref = value.add_collider_group()
        group_ref.collider_group_uuid = collider_group.uuid
        for bone_name in bones:
            joint = value.add_joint()
            joint.node.bone_name = bone_name
            joint.hit_radius = radius
            joint.stiffness = stiffness
            joint.drag_force = drag
            joint.gravity_power = gravity
            joint.gravity_dir = (0, 0, -1)

    spring("Ponytail", [f"ponytail{i:02d}" for i in range(1, 7)], 1.15, 0.42, 0.22, 0.035)
    spring("Left side lock", ["sideLockL1", "sideLockL2"], 1.35, 0.50, 0.16, 0.018)
    spring("Right side lock", ["sideLockR1", "sideLockR2"], 1.35, 0.50, 0.16, 0.018)
    spring("Left coat panel", ["coatL1", "coatL2"], 1.75, 0.55, 0.35, 0.025)
    spring("Right coat panel", ["coatR1", "coatR2"], 1.75, 0.55, 0.35, 0.025)


def key_rotation(pose_bone, frame: int, xyz_degrees: tuple[float, float, float]) -> None:
    pose_bone.rotation_mode = "XYZ"
    pose_bone.rotation_euler = tuple(math.radians(v) for v in xyz_degrees)
    pose_bone.keyframe_insert("rotation_euler", frame=frame)


def make_action(armature: bpy.types.Object, name: str, frame_end: int, keyframes: dict[str, list[tuple[int, tuple[float, float, float]]]]) -> bpy.types.Action:
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    armature.animation_data_create()
    armature.animation_data.action = action
    for bone_name, frames in keyframes.items():
        bone = armature.pose.bones.get(bone_name)
        if not bone:
            continue
        for frame, rotation in frames:
            key_rotation(bone, frame, rotation)
    # Blender 5.x uses layered/slotted actions; older versions expose fcurves
    # directly. Keyframe interpolation defaults to Bezier in either API.
    for curve in getattr(action, "fcurves", ()):
        for point in curve.keyframe_points:
            point.interpolation = "BEZIER"
    action["ren_frame_end"] = frame_end
    return action


def create_animations(armature: bpy.types.Object) -> None:
    idle = make_action(armature, "Ren_Idle", 120, {
        "chest": [(1, (0, 0, -1)), (60, (1.5, 0, 1)), (120, (0, 0, -1))],
        "head": [(1, (0, 0, 1.5)), (60, (-1, 2, -1.5)), (120, (0, 0, 1.5))],
        "leftUpperArm": [(1, (0, 0, -2)), (60, (0, 0, 1)), (120, (0, 0, -2))],
        "rightUpperArm": [(1, (0, 0, 2)), (60, (0, 0, -1)), (120, (0, 0, 2))],
        "ponytail01": [(1, (0, 0, -2)), (60, (2, 0, 3)), (120, (0, 0, -2))],
    })
    make_action(armature, "Ren_Wave", 80, {
        "rightUpperArm": [(1, (0, 0, 0)), (18, (5, 25, -115)), (80, (0, 0, 0))],
        "rightLowerArm": [(1, (0, 0, 0)), (18, (0, -10, -75)), (32, (0, -20, -50)), (46, (0, 5, -85)), (60, (0, -20, -50)), (80, (0, 0, 0))],
        "rightHand": [(18, (0, 0, 15)), (32, (0, 0, -18)), (46, (0, 0, 18)), (60, (0, 0, -15))],
        "head": [(1, (0, 0, 0)), (26, (0, 0, 6)), (58, (0, 0, -4)), (80, (0, 0, 0))],
    })
    make_action(armature, "Ren_Point", 72, {
        "leftUpperArm": [(1, (0, 0, 0)), (20, (0, -12, -78)), (56, (0, -12, -78)), (72, (0, 0, 0))],
        "leftLowerArm": [(1, (0, 0, 0)), (20, (0, 0, 8)), (56, (0, 0, 8)), (72, (0, 0, 0))],
        "head": [(1, (0, 0, 0)), (20, (0, 7, -9)), (56, (0, 7, -9)), (72, (0, 0, 0))],
    })
    make_action(armature, "Ren_Walk", 48, {
        "leftUpperLeg": [(1, (25, 0, 0)), (13, (0, 0, 0)), (25, (-25, 0, 0)), (37, (0, 0, 0)), (48, (25, 0, 0))],
        "rightUpperLeg": [(1, (-25, 0, 0)), (13, (0, 0, 0)), (25, (25, 0, 0)), (37, (0, 0, 0)), (48, (-25, 0, 0))],
        "leftLowerLeg": [(1, (2, 0, 0)), (13, (35, 0, 0)), (25, (2, 0, 0)), (37, (5, 0, 0)), (48, (2, 0, 0))],
        "rightLowerLeg": [(1, (2, 0, 0)), (13, (5, 0, 0)), (25, (2, 0, 0)), (37, (35, 0, 0)), (48, (2, 0, 0))],
        "leftUpperArm": [(1, (-18, 0, 0)), (25, (18, 0, 0)), (48, (-18, 0, 0))],
        "rightUpperArm": [(1, (18, 0, 0)), (25, (-18, 0, 0)), (48, (18, 0, 0))],
    })
    make_action(armature, "Ren_Jump", 60, {
        "leftUpperLeg": [(1, (0, 0, 0)), (20, (-38, 0, 0)), (34, (12, 0, 0)), (60, (0, 0, 0))],
        "rightUpperLeg": [(1, (0, 0, 0)), (20, (-38, 0, 0)), (34, (12, 0, 0)), (60, (0, 0, 0))],
        "leftLowerLeg": [(1, (0, 0, 0)), (20, (60, 0, 0)), (34, (18, 0, 0)), (60, (0, 0, 0))],
        "rightLowerLeg": [(1, (0, 0, 0)), (20, (60, 0, 0)), (34, (18, 0, 0)), (60, (0, 0, 0))],
        "leftUpperArm": [(1, (0, 0, 0)), (30, (0, 0, -75)), (60, (0, 0, 0))],
        "rightUpperArm": [(1, (0, 0, 0)), (30, (0, 0, 75)), (60, (0, 0, 0))],
    })
    make_action(armature, "Ren_Listen", 96, {
        "head": [(1, (0, 0, 0)), (30, (0, -5, 7)), (68, (2, -5, 7)), (96, (0, 0, 0))],
        "chest": [(1, (0, 0, 0)), (30, (0, 0, 2)), (68, (0, 0, 2)), (96, (0, 0, 0))],
    })
    armature.animation_data.action = idle
    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 120


def setup_render(target: bpy.types.Collection) -> None:
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 900
    scene.render.resolution_y = 1200
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = True
    scene.render.filepath = str(PREVIEW_PATH)
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.world.color = (0.008, 0.01, 0.025)

    bpy.ops.object.camera_add(location=(0.0, -4.25, 1.22))
    camera = bpy.context.object
    camera.name = "PreviewCamera"
    target.objects.link(camera) if camera.name not in target.objects else None
    camera.data.lens = 58
    camera.data.sensor_width = 36
    direction = Vector((0.0, 0.0, 1.04)) - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera

    for name, location, energy, color, size in (
        ("Key", (-3.0, -4.0, 4.5), 1350, (0.62, 0.78, 1.0), 4.0),
        ("Fill", (3.5, -2.5, 3.0), 950, (0.34, 0.48, 1.0), 3.0),
        ("Rim", (2.0, 2.5, 4.0), 1450, (0.25, 0.08, 1.0), 2.0),
    ):
        data = bpy.data.lights.new(name, "AREA")
        data.energy = energy
        data.color = color
        data.shape = "DISK"
        data.size = size
        lamp = bpy.data.objects.new(name, data)
        lamp.location = location
        lamp.rotation_euler = (Vector((0, 0, 1.2)) - lamp.location).to_track_quat("-Z", "Y").to_euler()
        target.objects.link(lamp)


def convert_materials_to_mtoon() -> None:
    for material in bpy.data.materials:
        if not material.name.startswith("Ren_"):
            continue
        try:
            bpy.ops.vrm.convert_material_to_mtoon1(material_name=material.name)
        except Exception as exc:
            print(f"MToon conversion skipped for {material.name}: {exc}")


def export_all(armature: bpy.types.Object) -> None:
    from bl_ext.user_default.vrm.editor.extension_accessor import get_armature_extension

    human_bones = get_armature_extension(armature.data).vrm1.humanoid.human_bones
    errors = list(human_bones.error_messages())
    print(f"VRM_HUMANOID_ERRORS={errors}")
    if errors:
        raise RuntimeError("VRM humanoid mapping is invalid: " + "; ".join(errors))
    # The VRM extension can append a template cube while initializing its
    # material node library. It is not part of Ren and must never be rendered
    # or exported.
    helper_cube = bpy.data.objects.get("Cube")
    if helper_cube and helper_cube.type == "MESH" and helper_cube.data.materials and helper_cube.data.materials[0].name == "Material":
        bpy.data.objects.remove(helper_cube, do_unlink=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_PATH))
    scene = bpy.context.scene
    scene.frame_set(1)
    scene.render.filepath = str(PREVIEW_PATH)
    bpy.ops.render.render(write_still=True)

    bpy.ops.object.select_all(action="SELECT")
    try:
        bpy.ops.export_scene.gltf(
            filepath=str(GLB_PATH),
            export_format="GLB",
            use_selection=False,
            export_animations=True,
            export_animation_mode="ACTIONS",
            export_skins=True,
            export_morph=True,
            export_lights=False,
            export_cameras=False,
        )
    except TypeError:
        bpy.ops.export_scene.gltf(
            filepath=str(GLB_PATH),
            export_format="GLB",
            use_selection=False,
            export_animations=True,
            export_skins=True,
            export_morph=True,
            export_lights=False,
            export_cameras=False,
        )

    bpy.context.view_layer.objects.active = armature
    try:
        result = bpy.ops.export_scene.vrm(
            filepath=str(VRM_PATH),
            armature_object_name=armature.name,
            ignore_warning=True,
        )
        print(f"VRM_EXPORT_RESULT={result}")
    except Exception as exc:
        print(f"VRM_EXPORT_ERROR={type(exc).__name__}: {exc}")
        raise


def main() -> None:
    clean_scene()
    rig_collection = collection("REN_RIG")
    geo_collection = collection("REN_GEOMETRY")
    fx_collection = collection("REN_DETAILS")
    render_collection = collection("REN_PREVIEW")
    armature = create_armature(rig_collection)
    values = build_character(armature, geo_collection, fx_collection)
    print("MOUTH_KEYS_AFTER_BUILD", [key.name for key in values["mouth"].data.shape_keys.key_blocks] if values["mouth"].data.shape_keys else [])
    set_vrm_humanoid(armature, values["mouth"], values["eye_parts"])
    print("MOUTH_KEYS_AFTER_VRM", [key.name for key in values["mouth"].data.shape_keys.key_blocks] if values["mouth"].data.shape_keys else [])
    add_spring_bones(armature)
    create_animations(armature)
    setup_render(render_collection)
    export_all(armature)
    print(f"REN_BLEND={BLEND_PATH}")
    print(f"REN_VRM={VRM_PATH}")
    print(f"REN_GLB={GLB_PATH}")
    print(f"REN_PREVIEW={PREVIEW_PATH}")


if __name__ == "__main__":
    main()
