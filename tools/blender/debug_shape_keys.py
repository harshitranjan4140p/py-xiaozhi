import sys
sys.path.insert(0, r"D:\Ren Ai\tools\blender")
import bpy
import build_ren_avatar as ren

ren.clean_scene()
target = ren.collection("DEBUG")
mat = ren.make_material("Debug", (1, 0, 0, 1))
mouth = ren.uv_sphere("MouthRig", (0, 0, 0), (0.04, 0.005, 0.007), mat, target, segments=24, rings=12)
print("BEFORE", mouth.data.shape_keys)
mouth.shape_key_add(name="Basis")
print("AFTER_BASIS", mouth.data.shape_keys, [k.name for k in mouth.data.shape_keys.key_blocks])
for key, sx, sz, dz in (("aa", .95, 3.7, -.006), ("ih", 1.35, 1.25, 0), ("ou", .5, 2.35, -.003)):
    ren.add_shape_key_scaled(mouth, key, sx, sz, dz)
    print("AFTER", key, [k.name for k in mouth.data.shape_keys.key_blocks], tuple(round(v, 4) for v in mouth.dimensions))
