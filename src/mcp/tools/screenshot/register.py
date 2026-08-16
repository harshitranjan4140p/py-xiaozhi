"""截图 MCP 工具注册与工厂."""

import asyncio
import json
from typing import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .screenshot_camera import ScreenshotCamera

logger = get_logger()


def create_screenshot_camera() -> ScreenshotCamera:
    """创建桌面截图实现."""
    return ScreenshotCamera()


def register_screenshot_tools(
    add_tool: Callable[[McpTool], None],
    photo_camera=None,
) -> None:
    """注册 take_screenshot.

    photo_camera: 可选，用于分析时复用 explain URL/token（与 take_photo 同一 camera）。
    """
    camera = create_screenshot_camera()
    if photo_camera is not None and hasattr(photo_camera, "get_explain_url"):
        # 与拍照共用 vision 配置（若已配置）
        try:
            url = getattr(photo_camera, "explain_url", None) or getattr(
                photo_camera, "_explain_url", None
            )
            token = getattr(photo_camera, "explain_token", None) or getattr(
                photo_camera, "_explain_token", None
            )
            if url and hasattr(camera, "set_explain_url"):
                camera.set_explain_url(url)
            if token and hasattr(camera, "set_explain_token"):
                camera.set_explain_token(token)
        except Exception as e:
            logger.debug(f"同步 vision 配置到截图摄像头失败: {e}", exc_info=True)

    # analyze 若需要 fallback 到 photo camera 的 explain 设置，挂引用
    camera._photo_camera_ref = photo_camera  # type: ignore[attr-defined]

    async def take_screenshot(arguments: dict) -> str:
        logger.info(
            f"Using screenshot camera implementation: {camera.__class__.__name__}"
        )

        question = arguments.get("question", "")
        display_id = arguments.get("display", None)

        if display_id:
            if isinstance(display_id, str):
                if display_id.lower() in ["main", "主屏", "主显示器", "笔记本", "内屏"]:
                    display_id = "main"
                elif display_id.lower() in [
                    "secondary",
                    "副屏",
                    "副显示器",
                    "外接",
                    "外屏",
                    "第二屏",
                ]:
                    display_id = "secondary"
                else:
                    try:
                        display_id = int(display_id)
                    except ValueError:
                        logger.warning(
                            f"Invalid display parameter: {display_id}, using default"
                        )
                        display_id = None

        logger.info(
            f"Taking screenshot with question: {question}, display: {display_id}"
        )

        success = await asyncio.to_thread(camera.capture, display_id)
        if not success:
            logger.error("Failed to capture screenshot")
            return json.dumps(
                {"success": False, "message": "Failed to capture screenshot"}
            )

        logger.info("Screenshot captured, starting analysis...")
        return await asyncio.to_thread(camera.analyze, question)

    add_tool(
        McpTool(
            "take_screenshot",
            (
                "Capture and visually analyze the user's Windows desktop using XiaoZhi's vision service. "
                "Call this only when the user explicitly asks you to look at, read, inspect, or diagnose what is on the screen. "
                "It can identify applications, visible text, UI elements, errors, and multiple displays. "
                "Set question to exactly what should be inspected. display may be 'main', 'secondary', a display number, or empty for all displays. "
                "The screenshot leaves the PC and is sent to XiaoZhi's configured vision endpoint."
            ),
            PropertyList(
                [
                    Property("question", PropertyType.STRING, default_value=""),
                    Property("display", PropertyType.STRING, default_value=""),
                ]
            ),
            take_screenshot,
            sensitive_result=True,
        )
    )
    add_tool(
        McpTool(
            "self.camera.screenshot",
            "Capture and visually inspect what is on the user's desktop screen.",
            PropertyList(
                [
                    Property("question", PropertyType.STRING, default_value=""),
                    Property("display", PropertyType.STRING, default_value=""),
                ]
            ),
            take_screenshot,
            sensitive_result=True,
        )
    )
    logger.info("已注册 take_screenshot & self.camera.screenshot")
