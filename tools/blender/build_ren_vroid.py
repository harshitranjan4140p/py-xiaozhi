"""Build the production Ren avatar on the CC0 VRoid Vita topology.

Vita supplies production-grade topology, skinning, facial morphs, hands, and
hair physics. This script replaces its visual identity and metadata with the
original user-approved Ren design and adds Ren-specific geometry and motions.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, r"D:\Ren Ai\tools\blender")
import build_ren_avatar as ren

from bl_ext.user_default.vrm.editor.extension_accessor import (
    get_armature_extension,
    get_material_extension,
)


ROOT = Path(r"D:\Ren Ai")
SOURCE = ROOT / "external" / "vrm-samples" / "vroid" / "beta" / "Vita.vrm"
MODEL_DIR = ROOT / "assets" / "3d" / "model"
ARTIFACT_DIR = ROOT / "artifacts" / "3d"
BLEND_PATH = MODEL_DIR / "RenAvatar.blend"
VRM_PATH = ARTIFACT_DIR / "RenAvatar.vrm"
GLB_PATH = ARTIFACT_DIR / "RenAvatar.runtime.glb"
PREVIEW_PATH = ARTIFACT_DIR / "ren-avatar-preview-v2.png"
MODEL_DIR.mkdir(parents=True, exist_ok=True)
ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)


def import_base() -> bpy.types.Object:
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.vrm(filepath=str(SOURCE), use_addon_preferences=True)
    helper = bpy.data.objects.get("Cube")
    if helper and helper.type == "MESH" and helper.data.materials and helper.data.materials[0].name == "Material":
        bpy.data.objects.remove(helper, do_unlink=True)
    armature = next(obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE")
    armature.name = "RenRig"
    armature.data.name = "RenRig"
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH":
            if obj.name == "Face":
                obj.name = "Ren_Face"
            elif obj.name == "Body":
                obj.name = "Ren_Body"
            elif obj.name.startswith("Hair"):
                obj.name = "Ren_BaseHair"
    return armature


def set_mtoon_tint(material_name: str, color: tuple[float, float, float, float], shade: tuple[float, float, float]) -> None:
    material = bpy.data.materials.get(material_name)
    if not material:
        return
    material.diffuse_color = color
    extension = get_material_extension(material)
    mtoon = extension.mtoon1
    if not mtoon.enabled:
        return
    mtoon.pbr_metallic_roughness.base_color_factor = color
    mtoon.extensions.vrmc_materials_mtoon.shade_color_factor = shade


def recolor_base() -> None:
    skin = (0.52, 0.285, 0.17, 1.0)
    skin_shade = (0.26, 0.105, 0.065)
    indigo = (0.075, 0.10, 0.42, 1.0)
    indigo_shade = (0.012, 0.018, 0.11)
    hair = (0.018, 0.022, 0.055, 1.0)
    hair_shade = (0.002, 0.004, 0.015)
    iris = (0.38, 0.30, 1.0, 1.0)

    for material in bpy.data.materials:
        name = material.name
        if "_SKIN" in name and not name.startswith("MToon Outline"):
            set_mtoon_tint(name, skin, skin_shade)
        elif "_HAIR" in name and not name.startswith("MToon Outline"):
            set_mtoon_tint(name, hair, hair_shade)
        elif "Tops" in name and not name.startswith("MToon Outline"):
            set_mtoon_tint(name, indigo, indigo_shade)
        elif "Shoes" in name and not name.startswith("MToon Outline"):
            set_mtoon_tint(name, (0.045, 0.065, 0.28, 1.0), (0.006, 0.01, 0.07))
        elif "EyeIris" in name and not name.startswith("MToon Outline"):
            set_mtoon_tint(name, iris, (0.06, 0.04, 0.25))


def reduce_eye_scale() -> None:
    face = bpy.data.objects.get("Ren_Face")
    if not face or not face.data.shape_keys:
        return
    eye_materials = {
        index
        for index, material in enumerate(face.data.materials)
        if material and any(token in material.name for token in ("EyeWhite", "EyeIris", "EyeHighlight", "FaceEyeline", "FaceEyelash", "EyeExtra"))
    }
    eye_vertices: set[int] = set()
    for polygon in face.data.polygons:
        if polygon.material_index in eye_materials:
            eye_vertices.update(polygon.vertices)
    basis = face.data.shape_keys.key_blocks["Basis"]
    sides = {
        "left": [index for index in eye_vertices if basis.data[index].co.x >= 0],
        "right": [index for index in eye_vertices if basis.data[index].co.x < 0],
    }
    for key in face.data.shape_keys.key_blocks:
        for indices in sides.values():
            if not indices:
                continue
            center = sum((key.data[index].co for index in indices), Vector()) / len(indices)
            for index in indices:
                relative = key.data[index].co - center
                key.data[index].co = center + Vector((relative.x * 0.86, relative.y, relative.z * 0.82))


def create_detail_materials() -> dict[str, bpy.types.Material]:
    return {
        "hair": ren.make_material("Ren_PonytailBlack", (0.006, 0.009, 0.025, 1.0), roughness=0.26),
        "hair_highlight": ren.make_material("Ren_HairBlueHighlight", (0.018, 0.06, 0.16, 1.0), roughness=0.24),
        "indigo": ren.make_material("Ren_IndigoWrap", (0.018, 0.035, 0.15, 1.0), roughness=0.48),
        "undersuit": ren.make_material("Ren_Undersuit", (0.006, 0.009, 0.028, 1.0), roughness=0.54),
        "copper": ren.make_material("Ren_CopperTrim", (0.62, 0.25, 0.09, 1.0), metallic=0.55, roughness=0.25),
        "cyan": ren.make_material("Ren_CyanCrystal", (0.0, 0.55, 1.0, 1.0), metallic=0.25, roughness=0.18, emission_strength=2.2),
        "violet": ren.make_material("Ren_VioletCrystal", (0.35, 0.08, 1.0, 1.0), metallic=0.25, roughness=0.18, emission_strength=2.0),
        "panel": ren.make_material("Ren_TranslucentCoat", (0.025, 0.14, 0.55, 0.48), roughness=0.30),
    }


def add_ponytail_bones(armature: bpy.types.Object, top_z: float) -> list[tuple[float, float, float]]:
    head_name = "J_Bip_C_Head"
    points = [
        (0.015, 0.045, top_z - 0.11),
        (0.06, 0.10, top_z + 0.025),
        (0.15, 0.14, top_z - 0.005),
        (0.25, 0.15, top_z - 0.17),
        (0.30, 0.145, top_z - 0.38),
        (0.27, 0.135, top_z - 0.60),
        (0.20, 0.12, top_z - 0.80),
    ]
    bpy.context.view_layer.objects.active = armature
    armature.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    for index in range(len(points) - 1):
        bone = armature.data.edit_bones.new(f"Ren_Ponytail_{index + 1:02d}")
        bone.head = points[index]
        bone.tail = points[index + 1]
        bone.parent = armature.data.edit_bones[head_name] if index == 0 else armature.data.edit_bones[f"Ren_Ponytail_{index:02d}"]
        bone.use_connect = index > 0
    bpy.ops.object.mode_set(mode="OBJECT")
    return points


def tapered_curve(
    name: str,
    points: list[tuple[float, float, float]],
    radii: list[float],
    material: bpy.types.Material,
    target: bpy.types.Collection,
) -> bpy.types.Object:
    curve = bpy.data.curves.new(name + "Data", "CURVE")
    curve.dimensions = "3D"
    curve.resolution_u = 4
    curve.bevel_depth = 0.072
    curve.bevel_resolution = 4
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(len(points) - 1)
    for point, co, radius in zip(spline.bezier_points, points, radii):
        point.co = co
        point.radius = radius
        point.handle_left_type = "AUTO"
        point.handle_right_type = "AUTO"
    obj = bpy.data.objects.new(name, curve)
    target.objects.link(obj)
    curve.materials.append(material)
    return obj


def skin_curve_to_chain(
    obj: bpy.types.Object,
    armature: bpy.types.Object,
    points: list[tuple[float, float, float]],
) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.convert(target="MESH")
    segment_centers = [
        (Vector(points[index]) + Vector(points[index + 1])) * 0.5
        for index in range(len(points) - 1)
    ]
    groups = [obj.vertex_groups.new(name=f"Ren_Ponytail_{index + 1:02d}") for index in range(len(segment_centers))]
    for vertex in obj.data.vertices:
        nearest = min(range(len(segment_centers)), key=lambda index: (vertex.co - segment_centers[index]).length_squared)
        groups[nearest].add([vertex.index], 1.0, "REPLACE")
    modifier = obj.modifiers.new("RenRig", "ARMATURE")
    modifier.object = armature
    obj.parent = armature


def add_ren_geometry(armature: bpy.types.Object) -> None:
    details = bpy.data.collections.new("REN_DESIGN_DETAILS")
    bpy.context.scene.collection.children.link(details)
    materials = create_detail_materials()
    m = materials
    visible_meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH" and obj.name.startswith("Ren_")]
    top_z = max((obj.matrix_world @ Vector(corner)).z for obj in visible_meshes for corner in obj.bound_box)
    points = add_ponytail_bones(armature, top_z)

    # Continuous, layered, tapered hair ribbons. Vertices are weighted along
    # the six-joint chain so the silhouette stays smooth while it swings.
    strand_offsets = (
        (-0.028, -0.012, 0.010, 1.00),
        (0.024, 0.008, 0.002, 0.92),
        (0.052, -0.004, -0.012, 0.76),
        (-0.055, 0.006, -0.020, 0.72),
    )
    for strand, (ox, oy, oz, scale) in enumerate(strand_offsets):
        strand_points = [(x + ox * (0.35 + index / 8), y + oy, z + oz * (index / 6)) for index, (x, y, z) in enumerate(points)]
        ribbon = tapered_curve(
            f"RenPonytailStrand_{strand}", strand_points,
            [value * scale for value in (1.15, 1.35, 1.28, 1.08, 0.86, 0.58, 0.20)],
            m["hair"], details,
        )
        skin_curve_to_chain(ribbon, armature, strand_points)
    highlight_points = [(x - 0.020, y - 0.024, z + 0.004) for x, y, z in points]
    highlight = tapered_curve("RenPonytailHighlight", highlight_points, [0.16, 0.20, 0.18, 0.14, 0.10, 0.06, 0.01], m["hair_highlight"], details)
    skin_curve_to_chain(highlight, armature, highlight_points)
    clasp = ren.diamond("RenPonytailClasp", points[0], (0.045, 0.034, 0.048), m["violet"], details)
    ren.rigid_skin(clasp, armature, "J_Bip_C_Head")

    # High collar, wrap construction, restrained copper circuitry and pendant.
    collar = ren.cylinder_between("RenHighCollar", (-0.0, 0.0, 1.32), (0.0, 0.0, 1.41), (0.078, 0.068), m["indigo"], details)
    ren.rigid_skin(collar, armature, "J_Bip_C_Neck")
    collar_trim = ren.curve_tube("RenCollarTrim", [(-0.073, -0.035, 1.39), (0, -0.076, 1.36), (0.073, -0.035, 1.39)], 0.008, m["copper"], details)
    ren.rigid_skin(collar_trim, armature, "J_Bip_C_UpperChest")
    wrap = ren.curve_tube("RenCopperWrap", [(-0.13, -0.075, 1.38), (-0.04, -0.105, 1.27), (0.06, -0.10, 1.13), (0.15, -0.065, 1.01)], 0.010, m["copper"], details)
    ren.rigid_skin(wrap, armature, "J_Bip_C_Chest")
    circuit = ren.curve_tube("RenCyanCircuit", [(0.025, -0.105, 1.29), (0.075, -0.11, 1.20), (0.11, -0.09, 1.12)], 0.005, m["cyan"], details)
    ren.rigid_skin(circuit, armature, "J_Bip_C_Chest")
    pendant = ren.diamond("RenCollarCrystal", (0, -0.092, 1.35), (0.024, 0.011, 0.034), m["cyan"], details)
    ren.rigid_skin(pendant, armature, "J_Bip_C_UpperChest")
    for side, sign in (("L", 1), ("R", -1)):
        earring = ren.diamond(f"RenEarring_{side}", (0.103 * sign, -0.008, 1.49), (0.012, 0.009, 0.027), m["violet"], details)
        ren.rigid_skin(earring, armature, "J_Bip_C_Head")

    # Long split overlay panels retain full-leg readability at taskbar scale.
    for side, sign in (("L", 1), ("R", -1)):
        vertices = [
            (0.025 * sign, 0.04, 1.06),
            (0.19 * sign, 0.025, 1.02),
            (0.24 * sign, 0.055, 0.42),
            (0.055 * sign, 0.07, 0.52),
        ]
        faces = [(0, 1, 2, 3)] if sign > 0 else [(0, 3, 2, 1)]
        panel = ren.quad_mesh(f"RenCoatPanel_{side}", vertices, faces, m["panel"], details)
        solidify = panel.modifiers.new("RenPanelThickness", "SOLIDIFY")
        solidify.thickness = 0.004
        ren.rigid_skin(panel, armature, "J_Bip_C_Hips")
        trim = ren.curve_tube(f"RenCoatTrim_{side}", vertices, 0.007, m["copper"], details, cyclic=True)
        ren.rigid_skin(trim, armature, "J_Bip_C_Hips")


def configure_vrm1(armature: bpy.types.Object) -> None:
    extension = get_armature_extension(armature.data)
    extension.spec_version = extension.SPEC_VERSION_VRM1
    bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically(armature_object_name=armature.name)
    bpy.ops.vrm.assign_vrm1_expressions_from_vrm0(armature_object_name=armature.name)
    bpy.ops.vrm.assign_spring_bone1_automatically(armature_object_name=armature.name)

    meta = extension.vrm1.meta
    meta.vrm_name = "Ren"
    meta.version = "2.0.0"
    meta.authors.clear()
    author = meta.authors.add()
    author.value = "Ren AI project"
    meta.references.clear()
    for value in (
        "Original Ren character design approved by the user",
        "Topology foundation: VRoid Studio Vita sample, CC0 1.0",
        "https://github.com/madjin/vrm-samples",
    ):
        item = meta.references.add()
        item.value = value
    meta.copyright_information = "Ren design; Vita topology foundation is CC0"
    meta.third_party_licenses = "Vita sample topology: CC0 1.0 Universal"
    meta.avatar_permission = "onlyAuthor"
    meta.commercial_usage = "personalNonProfit"
    meta.credit_notation = "unnecessary"
    meta.modification = "allowModification"
    meta.allow_redistribution = False
    meta.allow_excessively_violent_usage = False
    meta.allow_excessively_sexual_usage = False
    meta.allow_political_or_religious_usage = False
    meta.allow_antisocial_or_hate_usage = False

    # Add the custom ponytail chain to Spring Bone 1.0.
    spring_bone = extension.spring_bone1
    spring = spring_bone.add_spring()
    spring.vrm_name = "Ren high ponytail"
    spring.center.bone_name = "J_Bip_C_Hips"
    for index in range(1, 7):
        joint = spring.add_joint()
        joint.node.bone_name = f"Ren_Ponytail_{index:02d}"
        joint.hit_radius = 0.025
        joint.stiffness = 1.1
        joint.drag_force = 0.42
        joint.gravity_power = 0.18
        joint.gravity_dir = (0, 0, -1)

    errors = list(extension.vrm1.humanoid.human_bones.error_messages())
    print("VRM1_HUMANOID_ERRORS", errors)
    if errors:
        raise RuntimeError("Invalid VRM1 humanoid: " + "; ".join(errors))


def create_motion_library(armature: bpy.types.Object) -> None:
    idle = ren.make_action(armature, "Ren_Idle", 120, {
        "J_Bip_L_UpperArm": [(1, (-68, 0, 0)), (60, (-66, 0, 1)), (120, (-68, 0, 0))],
        "J_Bip_R_UpperArm": [(1, (-68, 0, 0)), (60, (-66, 0, -1)), (120, (-68, 0, 0))],
        "J_Bip_C_Chest": [(1, (0, 0, -1)), (60, (1.3, 0, 1)), (120, (0, 0, -1))],
        "J_Bip_C_Head": [(1, (0, 0, 1)), (60, (-1, 2, -1)), (120, (0, 0, 1))],
        "Ren_Ponytail_01": [(1, (0, 0, -2)), (60, (2, 0, 3)), (120, (0, 0, -2))],
    })
    ren.make_action(armature, "Ren_Listen", 96, {
        "J_Bip_L_UpperArm": [(1, (-68, 0, 0)), (96, (-68, 0, 0))],
        "J_Bip_R_UpperArm": [(1, (-68, 0, 0)), (96, (-68, 0, 0))],
        "J_Bip_C_Head": [(1, (0, 0, 0)), (28, (0, -5, 7)), (68, (2, -5, 7)), (96, (0, 0, 0))],
    })
    ren.make_action(armature, "Ren_Wave", 80, {
        "J_Bip_L_UpperArm": [(1, (-68, 0, 0)), (80, (-68, 0, 0))],
        "J_Bip_R_UpperArm": [(1, (-68, 0, 0)), (18, (35, 0, -12)), (62, (35, 0, -12)), (80, (-68, 0, 0))],
        "J_Bip_R_LowerArm": [(1, (0, 0, 0)), (18, (0, -10, -70)), (34, (0, -20, -45)), (48, (0, 5, -80)), (62, (0, -20, -45)), (80, (0, 0, 0))],
    })
    ren.make_action(armature, "Ren_Point", 72, {
        "J_Bip_R_UpperArm": [(1, (-68, 0, 0)), (72, (-68, 0, 0))],
        "J_Bip_L_UpperArm": [(1, (-68, 0, 0)), (20, (0, 0, 0)), (56, (0, 0, 0)), (72, (-68, 0, 0))],
        "J_Bip_L_LowerArm": [(1, (0, 0, 0)), (20, (0, 0, 5)), (56, (0, 0, 5)), (72, (0, 0, 0))],
    })
    ren.make_action(armature, "Ren_Walk", 48, {
        "J_Bip_L_UpperLeg": [(1, (24, 0, 0)), (25, (-24, 0, 0)), (48, (24, 0, 0))],
        "J_Bip_R_UpperLeg": [(1, (-24, 0, 0)), (25, (24, 0, 0)), (48, (-24, 0, 0))],
        "J_Bip_L_LowerLeg": [(1, (2, 0, 0)), (13, (34, 0, 0)), (25, (2, 0, 0)), (48, (2, 0, 0))],
        "J_Bip_R_LowerLeg": [(1, (2, 0, 0)), (25, (2, 0, 0)), (37, (34, 0, 0)), (48, (2, 0, 0))],
    })
    ren.make_action(armature, "Ren_Jump", 60, {
        "J_Bip_L_UpperLeg": [(1, (0, 0, 0)), (20, (-35, 0, 0)), (34, (10, 0, 0)), (60, (0, 0, 0))],
        "J_Bip_R_UpperLeg": [(1, (0, 0, 0)), (20, (-35, 0, 0)), (34, (10, 0, 0)), (60, (0, 0, 0))],
        "J_Bip_L_LowerLeg": [(1, (0, 0, 0)), (20, (58, 0, 0)), (34, (16, 0, 0)), (60, (0, 0, 0))],
        "J_Bip_R_LowerLeg": [(1, (0, 0, 0)), (20, (58, 0, 0)), (34, (16, 0, 0)), (60, (0, 0, 0))],
    })
    armature.animation_data.action = idle
    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 120


def setup_preview() -> None:
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 800
    scene.render.resolution_y = 1100
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    scene.render.filepath = str(PREVIEW_PATH)
    scene.view_settings.look = "Medium High Contrast"
    scene.world.color = (0.004, 0.006, 0.018)
    bpy.ops.object.camera_add(location=(0, -3.7, 1.10))
    camera = bpy.context.object
    camera.name = "RenPreviewCamera"
    camera.data.lens = 58
    camera.rotation_euler = (Vector((0, 0, 0.92)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera
    for name, location, energy, color, size in (
        ("RenKey", (-2.5, -3.5, 3.7), 1100, (0.72, 0.82, 1.0), 3.5),
        ("RenFill", (2.8, -2.0, 2.6), 650, (0.42, 0.52, 1.0), 3.0),
        ("RenRim", (1.8, 2.2, 3.5), 1200, (0.26, 0.08, 1.0), 2.0),
    ):
        data = bpy.data.lights.new(name, "AREA")
        data.energy = energy
        data.color = color
        data.size = size
        lamp = bpy.data.objects.new(name, data)
        lamp.location = location
        lamp.rotation_euler = (Vector((0, 0, 1.0)) - lamp.location).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lamp)


def export_all(armature: bpy.types.Object) -> None:
    scene = bpy.context.scene
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_PATH))
    bpy.ops.render.render(write_still=True)
    bpy.ops.object.select_all(action="SELECT")
    try:
        bpy.ops.export_scene.gltf(
            filepath=str(GLB_PATH), export_format="GLB", use_selection=False,
            export_animations=True, export_animation_mode="ACTIONS",
            export_skins=True, export_morph=True, export_lights=False, export_cameras=False,
        )
    except TypeError:
        bpy.ops.export_scene.gltf(
            filepath=str(GLB_PATH), export_format="GLB", use_selection=False,
            export_animations=True, export_skins=True, export_morph=True,
            export_lights=False, export_cameras=False,
        )
    bpy.context.view_layer.objects.active = armature
    result = bpy.ops.export_scene.vrm(
        filepath=str(VRM_PATH), armature_object_name=armature.name, ignore_warning=True,
    )
    print("VRM_EXPORT_RESULT", result)
    if result != {"FINISHED"}:
        raise RuntimeError(f"VRM export failed: {result}")


def main() -> None:
    armature = import_base()
    recolor_base()
    reduce_eye_scale()
    add_ren_geometry(armature)
    configure_vrm1(armature)
    create_motion_library(armature)
    setup_preview()
    export_all(armature)
    print("REN_PRODUCTION_BLEND", BLEND_PATH)
    print("REN_PRODUCTION_VRM", VRM_PATH)
    print("REN_PRODUCTION_GLB", GLB_PATH)
    print("REN_PRODUCTION_PREVIEW", PREVIEW_PATH)


if __name__ == "__main__":
    main()
