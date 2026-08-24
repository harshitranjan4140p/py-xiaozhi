import bpy


MODULE = "bl_ext.user_default.vrm"


def main() -> None:
    try:
        bpy.ops.preferences.addon_enable(module=MODULE)
        bpy.ops.wm.save_userpref()
    except Exception as exc:
        print(f"VRM_EXTENSION_ERROR: {exc!r}")
        raise
    enabled = MODULE in bpy.context.preferences.addons
    print(f"VRM_EXTENSION_ENABLED={enabled}")
    if not enabled:
        raise RuntimeError(f"{MODULE} was not enabled")


if __name__ == "__main__":
    main()
