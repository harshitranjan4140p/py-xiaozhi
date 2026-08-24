import sys
from pathlib import Path
import bpy

source = Path(r"D:\Ren Ai\external\vrm-samples\vroid\beta\Vita.vrm")
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
bpy.ops.import_scene.vrm(filepath=str(source), use_addon_preferences=True)
helper = bpy.data.objects.get("Cube")
if helper:
    bpy.data.objects.remove(helper, do_unlink=True)

for obj in bpy.context.scene.objects:
    if obj.type == "ARMATURE":
        print("ARMATURE", obj.name, "bones", [b.name for b in obj.data.bones])
    if obj.type == "MESH":
        print("MESH", obj.name, "verts", len(obj.data.vertices), "materials", [m.name for m in obj.data.materials], "keys", [k.name for k in obj.data.shape_keys.key_blocks] if obj.data.shape_keys else [])
for mat in bpy.data.materials:
    print("MATERIAL", mat.name, "diffuse", tuple(round(v, 4) for v in mat.diffuse_color), "nodes", [(n.name, n.type, [i.name for i in n.inputs][:15]) for n in mat.node_tree.nodes] if mat.use_nodes else [])
for image in bpy.data.images:
    print("IMAGE", image.name, image.size[:], image.file_format, image.packed_file is not None)
