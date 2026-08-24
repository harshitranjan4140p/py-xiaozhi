from pathlib import Path
import math
import bpy

bpy.ops.wm.open_mainfile(filepath=r"D:\Ren Ai\assets\3d\model\RenAvatar.blend")
arm = bpy.data.objects["RenRig"]
arm.animation_data.action = None
scene = bpy.context.scene
scene.render.resolution_x = 500
scene.render.resolution_y = 700
scene.render.resolution_percentage = 100
scene.render.filepath = r"D:\Ren Ai\artifacts\3d\arm-axis-x.png"
for axis in "XYZ":
    for pose_bone in arm.pose.bones:
        pose_bone.rotation_mode = "XYZ"
        pose_bone.rotation_euler = (0, 0, 0)
    left = arm.pose.bones["J_Bip_L_UpperArm"]
    right = arm.pose.bones["J_Bip_R_UpperArm"]
    if axis == "X":
        left.rotation_euler.x = math.radians(68)
        right.rotation_euler.x = math.radians(-68)
    elif axis == "Y":
        left.rotation_euler.y = math.radians(68)
        right.rotation_euler.y = math.radians(-68)
    else:
        left.rotation_euler.z = math.radians(68)
        right.rotation_euler.z = math.radians(-68)
    scene.render.filepath = rf"D:\Ren Ai\artifacts\3d\arm-axis-{axis.lower()}.png"
    scene.frame_set(1)
    bpy.ops.render.render(write_still=True)
