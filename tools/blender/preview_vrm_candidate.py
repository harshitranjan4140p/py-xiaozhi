import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1 :]
source = Path(args[0])
output = Path(args[1])

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
bpy.ops.import_scene.vrm(filepath=str(source), use_addon_preferences=True)

helper_cube = bpy.data.objects.get("Cube")
if helper_cube and helper_cube.type == "MESH" and helper_cube.data.materials and helper_cube.data.materials[0].name == "Material":
    bpy.data.objects.remove(helper_cube, do_unlink=True)

meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH" and not obj.hide_render]
world_points = [obj.matrix_world @ Vector(corner) for obj in meshes for corner in obj.bound_box]
minimum = Vector((min(p.x for p in world_points), min(p.y for p in world_points), min(p.z for p in world_points)))
maximum = Vector((max(p.x for p in world_points), max(p.y for p in world_points), max(p.z for p in world_points)))
center = (minimum + maximum) * 0.5
height = maximum.z - minimum.z

scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE"
scene.render.resolution_x = 700
scene.render.resolution_y = 1000
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.film_transparent = True
scene.render.filepath = str(output)
scene.view_settings.look = "Medium High Contrast"

bpy.ops.object.camera_add(location=(center.x, minimum.y - height * 1.65, center.z))
camera = bpy.context.object
camera.data.lens = 58
camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
scene.camera = camera

for name, location, energy, color, size in (
    ("Key", (center.x - 2, minimum.y - 2, maximum.z + 1), 1200, (0.7, 0.82, 1.0), 4),
    ("Fill", (center.x + 2, minimum.y - 1, center.z), 700, (0.45, 0.55, 1.0), 3),
    ("Rim", (center.x + 1, maximum.y + 2, maximum.z), 1000, (0.3, 0.1, 1.0), 2),
):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = energy
    data.color = color
    data.size = size
    obj = bpy.data.objects.new(name, data)
    obj.location = location
    obj.rotation_euler = (center - obj.location).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(obj)

bpy.ops.render.render(write_still=True)
print("CANDIDATE_PREVIEW", source, output, "bounds", tuple(minimum), tuple(maximum))
