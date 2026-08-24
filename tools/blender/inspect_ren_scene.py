from pathlib import Path
import bpy

blend = Path(r"D:\Ren Ai\assets\3d\model\RenAvatar.blend")
bpy.ops.wm.open_mainfile(filepath=str(blend))
for obj in bpy.context.scene.objects:
    if obj.type != "MESH":
        continue
    dimensions = tuple(round(float(v), 4) for v in obj.dimensions)
    if max(dimensions) > 1.0 or obj.name.lower().startswith("cube"):
        print(f"LARGE_MESH name={obj.name!r} data={obj.data.name!r} dims={dimensions} hide_render={obj.hide_render} materials={[m.name for m in obj.data.materials]}")
for object_name in ("MouthRig", "EyeWhite_L", "Iris_L", "Pupil_L"):
    obj = bpy.data.objects.get(object_name)
    if not obj:
        continue
    print("FACE_OBJECT", object_name, "location", tuple(round(v, 4) for v in obj.location), "dimensions", tuple(round(v, 4) for v in obj.dimensions))
    if obj.data.shape_keys:
        print("SHAPE_VALUES", object_name, {key.name: round(key.value, 4) for key in obj.data.shape_keys.key_blocks})
for obj in bpy.context.scene.objects:
    if obj.type == "MESH" and obj.data.shape_keys:
        print("SHAPE_OWNER", obj.name, [key.name for key in obj.data.shape_keys.key_blocks])

from bl_ext.user_default.vrm.editor.extension_accessor import get_armature_extension
armature = bpy.data.objects.get("RenRig")
ext = get_armature_extension(armature.data)
human_bones = ext.vrm1.humanoid.human_bones
print("VRM_ERRORS", list(human_bones.error_messages()))
for human_name, human_bone in human_bones.human_bone_name_to_human_bone().items():
    if human_bone.node.bone_name:
        print("VRM_BONE", human_name.value, human_bone.node.bone_name)
