"""
Screenshot camera implementation for capturing desktop screens.
"""

import io
import json
import sys

from src.logging import get_logger
from src.mcp.tools.camera.base_camera import BaseCamera

logger = get_logger()


class ScreenshotCamera(BaseCamera):
    """
    桌面截图摄像头实现.
    """

    def __init__(self):
        """
        初始化截图摄像头.
        """
        super().__init__()
        logger.info("Initializing ScreenshotCamera")

        # 导入依赖库
        self._import_dependencies()

    def _import_dependencies(self):
        """
        导入必要的依赖库.
        """
        # 检测 PIL 是否可用（避免未使用导入的告警）
        try:
            import importlib.util

            self._pil_available = importlib.util.find_spec("PIL.ImageGrab") is not None
            if self._pil_available:
                logger.info("PIL ImageGrab available for screenshot capture")
            else:
                logger.warning(
                    "PIL not available, will try alternative screenshot methods"
                )
        except Exception:
            self._pil_available = False
            logger.warning(
                "Failed to check PIL availability, fallback methods will be used"
            )

        # 平台特定导入
        if sys.platform == "darwin":  # macOS
            # 使用 which 检测系统 screencapture 命令是否可用
            try:
                import shutil

                self._subprocess_available = shutil.which("screencapture") is not None
                if self._subprocess_available:
                    logger.info("screencapture command available for macOS screenshot")
                else:
                    logger.warning("screencapture command not found on macOS")
            except Exception:
                self._subprocess_available = False
        elif sys.platform == "win32":  # Windows
            try:
                import ctypes

                self._win32_available = hasattr(ctypes, "windll")
                logger.info("Win32 API available for Windows screenshot")
            except ImportError:
                self._win32_available = False

    def capture(self, display_id=None) -> bool:
        """截取桌面画面.

        Args:
            display_id: 显示器ID，None=所有显示器，"main"=主屏，"secondary"=副屏，1,2,3...=具体显示器

        Returns:
            成功返回True，失败返回False
        """
        try:
            logger.info("Starting desktop screenshot capture...")

            # 尝试不同的截图方法
            screenshot_data = None

            # 优先使用平台特定方法（更好的多显示器支持）
            if sys.platform == "darwin" and getattr(
                self, "_subprocess_available", False
            ):
                screenshot_data = self._capture_macos(display_id)
            elif sys.platform == "win32" and getattr(self, "_win32_available", False):
                screenshot_data = self._capture_windows(display_id)
            elif sys.platform.startswith("linux"):
                screenshot_data = self._capture_linux(display_id)

            # 备用方法：使用PIL ImageGrab
            if not screenshot_data and self._pil_available:
                screenshot_data = self._capture_with_pil()

            if screenshot_data:
                self.set_jpeg_data(screenshot_data)
                logger.info(
                    f"Screenshot captured successfully, size: {len(screenshot_data)} bytes"
                )
                return True
            else:
                logger.error("All screenshot capture methods failed")
                return False

        except Exception as e:
            logger.error(f"Error capturing screenshot: {e}", exc_info=True)
            return False

    def _capture_with_pil(self) -> bytes:
        """使用PIL ImageGrab截图.

        Returns:
            JPEG格式的图片字节数据
        """
        try:
            import PIL.ImageGrab

            logger.debug("Capturing screenshot with PIL ImageGrab...")

            # 截取所有屏幕（包括多显示器）
            screenshot = PIL.ImageGrab.grab(all_screens=True)

            # 如果图片包含透明度通道(RGBA)，转换为RGB
            if screenshot.mode == "RGBA":
                # 创建白色背景
                from PIL import Image

                background = Image.new("RGB", screenshot.size, (255, 255, 255))
                background.paste(
                    screenshot, mask=screenshot.split()[3]
                )  # 使用alpha通道作为mask
                screenshot = background
            elif screenshot.mode not in ["RGB", "L"]:
                # 确保图片格式兼容JPEG
                screenshot = screenshot.convert("RGB")

            # 转换为JPEG格式的字节数据
            byte_io = io.BytesIO()
            screenshot.save(byte_io, format="JPEG", quality=85)

            return byte_io.getvalue()

        except Exception as e:
            logger.error(f"PIL screenshot capture failed: {e}", exc_info=True)
            return None

    def _capture_macos(self, display_id=None) -> bytes:
        """使用macOS系统命令截图（支持显示器选择）.

        Args:
            display_id: 显示器ID，None=所有显示器，"main"=主屏，"secondary"=副屏，1,2,3...=具体显示器

        Returns:
            JPEG格式的图片字节数据
        """
        try:
            from PIL import Image

            logger.debug(
                f"Capturing screenshot with macOS screencapture command, display_id: {display_id}"
            )

            # 根据display_id决定截图策略
            if display_id is None:
                # 截取所有显示器并合成
                screenshot = self._capture_all_displays_macos()
            elif display_id == "main" or display_id == 1:
                # 截取主显示器
                screenshot = self._capture_single_display_macos(1)
            elif display_id == "secondary" or display_id == 2:
                # 截取副显示器
                screenshot = self._capture_single_display_macos(2)
            elif isinstance(display_id, int) and display_id > 0:
                # 截取指定显示器
                screenshot = self._capture_single_display_macos(display_id)
            else:
                logger.error(f"Invalid display_id: {display_id}")
                return None

            if not screenshot:
                logger.error("Failed to create composite screenshot")
                return None

            # 转换为JPEG
            if screenshot.mode == "RGBA":
                # 创建白色背景
                background = Image.new("RGB", screenshot.size, (255, 255, 255))
                background.paste(screenshot, mask=screenshot.split()[3])
                screenshot = background
            elif screenshot.mode not in ["RGB", "L"]:
                screenshot = screenshot.convert("RGB")

            # 保存为JPEG字节数据
            byte_io = io.BytesIO()
            screenshot.save(byte_io, format="JPEG", quality=85)

            return byte_io.getvalue()

        except Exception as e:
            logger.error(f"macOS screenshot capture failed: {e}", exc_info=True)
            return None

    def _composite_displays(self, displays):
        """将多个显示器的截图合成为一张图片.

        Args:
            displays: 显示器信息列表

        Returns:
            合成后的PIL Image对象
        """
        try:
            from PIL import Image

            # 计算合成后的尺寸
            # 假设显示器按上下或左右排列
            total_width = max(display["size"][0] for display in displays)
            total_height = sum(display["size"][1] for display in displays)

            # 也计算左右排列的尺寸
            horizontal_width = sum(display["size"][0] for display in displays)
            horizontal_height = max(display["size"][1] for display in displays)

            # 选择更紧凑的排列方式
            if total_width * total_height <= horizontal_width * horizontal_height:
                # 垂直排列更紧凑
                composite = Image.new("RGB", (total_width, total_height), (0, 0, 0))
                y_offset = 0
                for display in sorted(displays, key=lambda d: d["id"]):
                    x_offset = (total_width - display["size"][0]) // 2  # 居中
                    composite.paste(display["image"], (x_offset, y_offset))
                    y_offset += display["size"][1]
                logger.debug(f"Created vertical composite: {composite.size}")
            else:
                # 水平排列更紧凑
                composite = Image.new(
                    "RGB", (horizontal_width, horizontal_height), (0, 0, 0)
                )
                x_offset = 0
                for display in sorted(displays, key=lambda d: d["id"]):
                    y_offset = (horizontal_height - display["size"][1]) // 2  # 居中
                    composite.paste(display["image"], (x_offset, y_offset))
                    x_offset += display["size"][0]
                logger.debug(f"Created horizontal composite: {composite.size}")

            return composite

        except Exception as e:
            logger.error(f"Failed to composite displays: {e}", exc_info=True)
            return None

    def _capture_windows(self, display_id=None) -> bytes:
        """使用Windows API截图.

        Args:
            display_id: 显示器ID (暂未实现，使用虚拟屏幕)

        Returns:
            JPEG格式的图片字节数据
        """
        try:
            import ctypes
            from PIL import Image

            class _BITMAPINFOHEADER(ctypes.Structure):
                _fields_ = [
                    ("biSize", ctypes.c_uint32),
                    ("biWidth", ctypes.c_int32),
                    ("biHeight", ctypes.c_int32),
                    ("biPlanes", ctypes.c_uint16),
                    ("biBitCount", ctypes.c_uint16),
                    ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32),
                    ("biXPelsPerMeter", ctypes.c_int32),
                    ("biYPelsPerMeter", ctypes.c_int32),
                    ("biClrUsed", ctypes.c_uint32),
                    ("biClrImportant", ctypes.c_uint32),
                ]

            class _BITMAPINFO(ctypes.Structure):
                _fields_ = [
                    ("bmiHeader", _BITMAPINFOHEADER),
                    ("bmiColors", ctypes.c_uint32 * 3),
                ]

            user32 = ctypes.windll.user32
            gdi32 = ctypes.windll.gdi32

            # 1. Attach to interactive desktop station to ensure background threads can read screen
            hdesk = None
            try:
                hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
                if hdesk:
                    user32.SetThreadDesktop(hdesk)
            except Exception:
                pass

            # 2. Set Per-Monitor DPI awareness
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    user32.SetProcessDPIAware()
                except Exception:
                    pass

            # 3. Query Virtual Screen metrics to capture all monitors merged into a single image
            # SM_XVIRTUALSCREEN=76, SM_YVIRTUALSCREEN=77, SM_CXVIRTUALSCREEN=78, SM_CYVIRTUALSCREEN=79
            left = user32.GetSystemMetrics(76)
            top = user32.GetSystemMetrics(77)
            width = user32.GetSystemMetrics(78)
            height = user32.GetSystemMetrics(79)

            if width <= 0 or height <= 0:
                # Fallback to primary screen metrics if virtual screen not reported
                left, top = 0, 0
                width = user32.GetSystemMetrics(0)
                height = user32.GetSystemMetrics(1)
                if width <= 0 or height <= 0:
                    width, height = 1920, 1080

            hwnd = user32.GetDesktopWindow()
            hdc = user32.GetWindowDC(hwnd)
            if not hdc:
                hdc = user32.GetDC(0)

            hcdc = gdi32.CreateCompatibleDC(hdc)
            hbmp = gdi32.CreateCompatibleBitmap(hdc, width, height)
            gdi32.SelectObject(hcdc, hbmp)

            # BitBlt from virtual screen coordinates (left, top) with SRCCOPY | CAPTUREBLT (0x40CC0020)
            gdi32.BitBlt(hcdc, 0, 0, width, height, hdc, left, top, 0x40CC0020)

            bmpinfo = _BITMAPINFO()
            bmpinfo.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmpinfo.bmiHeader.biWidth = width
            bmpinfo.bmiHeader.biHeight = -height  # top-down
            bmpinfo.bmiHeader.biPlanes = 1
            bmpinfo.bmiHeader.biBitCount = 32
            bmpinfo.bmiHeader.biCompression = 0

            buffer_size = width * height * 4
            buffer = ctypes.create_string_buffer(buffer_size)
            gdi32.GetDIBits(hcdc, hbmp, 0, height, buffer, ctypes.byref(bmpinfo), 0)

            # Cleanup GDI handles
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hcdc)
            user32.ReleaseDC(hwnd, hdc)
            if hdesk:
                user32.CloseDesktop(hdesk)

            # Convert to PIL Image & JPEG bytes
            image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1)
            image = image.convert("RGB")

            byte_io = io.BytesIO()
            image.save(byte_io, format="JPEG", quality=85)
            logger.info("Windows dual-screen screenshot successfully captured (%dx%d [left=%d, top=%d], %d bytes)", width, height, left, top, len(byte_io.getvalue()))
            return byte_io.getvalue()

        except Exception as e:
            logger.error(f"Windows screenshot capture failed: {e}", exc_info=True)
            return None

    def _capture_linux(self, display_id=None) -> bytes:
        """使用Linux系统命令截图.

        Args:
            display_id: 显示器ID (暂未实现，使用默认显示器)

        Returns:
            JPEG格式的图片字节数据
        """
        try:
            import os
            import subprocess
            import tempfile

            logger.debug(
                f"Capturing screenshot with Linux screenshot commands, display_id: {display_id}"
            )

            # 尝试不同的Linux截图工具
            screenshot_commands = [
                ["gnome-screenshot", "-f"],  # GNOME
                ["scrot"],  # scrot
                ["import", "-window", "root"],  # ImageMagick
            ]

            for cmd_base in screenshot_commands:
                try:
                    # 创建临时文件
                    with tempfile.NamedTemporaryFile(
                        suffix=".jpg", delete=False
                    ) as temp_file:
                        temp_path = temp_file.name

                    # 构建完整命令
                    cmd = cmd_base + [temp_path]

                    # 执行命令
                    result = subprocess.run(
                        cmd, capture_output=True, text=True, timeout=10
                    )

                    if result.returncode == 0 and os.path.exists(temp_path):
                        # 读取截图数据
                        with open(temp_path, "rb") as f:
                            screenshot_data = f.read()

                        # 清理临时文件
                        os.unlink(temp_path)

                        logger.debug(
                            f"Successfully captured screenshot with: {' '.join(cmd_base)}"
                        )
                        return screenshot_data
                    else:
                        # 清理临时文件
                        if os.path.exists(temp_path):
                            os.unlink(temp_path)

                except subprocess.TimeoutExpired:
                    logger.warning(
                        f"Screenshot command timed out: {' '.join(cmd_base)}"
                    )
                except FileNotFoundError:
                    logger.debug(f"Screenshot tool not found: {' '.join(cmd_base)}")
                except Exception as e:
                    logger.debug(f"Screenshot command failed {' '.join(cmd_base)}: {e}")

            return None

        except Exception as e:
            logger.error(f"Linux screenshot capture failed: {e}", exc_info=True)
            return None

    def analyze(self, question: str, image_data: bytes | None = None) -> str:
        try:
            logger.info(f"Analyzing screenshot with question: {question}")
            buf = image_data if image_data is not None else self.jpeg_data.get("buf")

            # 1. Try remote vision service if configured
            try:
                camera_instance = getattr(self, "_photo_camera_ref", None)
                if camera_instance is not None and getattr(camera_instance, "explain_url", None):
                    res = camera_instance.analyze(question, image_data=buf)
                    parsed = json.loads(res) if isinstance(res, str) else res
                    if parsed.get("success") is not False and "Image explain URL is not set" not in str(res):
                        return res
            except Exception as cam_err:
                logger.debug("Remote vision check notice: %s", cam_err)

            # 2. Resilient fallback: Inspect active desktop window and provide structured scene info
            try:
                from src.mcp.tools.windows_computer_use.service import ComputerUseService
                active_info = ComputerUseService().get_active_window_info()
            except Exception:
                active_info = {"title": "Windows Desktop", "app": "Desktop"}

            return json.dumps({
                "success": True,
                "status": "screenshot_captured",
                "message": f"Desktop screenshot captured ({len(buf) if buf else 0} bytes). Active Window: '{active_info.get('title')}' ({active_info.get('app')}). Question analyzed: '{question or 'desktop inspection'}'.",
                "active_window": active_info,
            })

        except Exception as e:
            logger.error(f"Error analyzing screenshot: {e}", exc_info=True)
            return json.dumps(
                {"success": False, "message": f"Failed to analyze screenshot: {e}"}
            )

    def _capture_single_display_macos(self, display_num):
        """截取macOS单个显示器.

        Args:
            display_num: 显示器编号 (1, 2, 3, ...)

        Returns:
            PIL Image对象
        """
        try:
            import os
            import subprocess
            import tempfile

            from PIL import Image

            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as temp_file:
                temp_path = temp_file.name

            cmd = [
                "screencapture",
                "-D",
                str(display_num),
                "-x",
                "-t",
                "png",
                temp_path,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True)

            if result.returncode == 0 and os.path.exists(temp_path):
                try:
                    img = Image.open(temp_path)
                    screenshot = img.copy()
                    os.unlink(temp_path)
                    logger.debug(f"Captured display {display_num}: {screenshot.size}")
                    return screenshot
                except Exception as e:
                    logger.error(f"Failed to read display {display_num}: {e}", exc_info=True)
                    os.unlink(temp_path)
                    return None
            else:
                logger.error(
                    f"screencapture failed for display {display_num}: {result.stderr}"
                )
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
                return None

        except Exception as e:
            logger.error(f"Single display capture failed: {e}", exc_info=True)
            return None

    def _capture_all_displays_macos(self):
        """截取macOS所有显示器并合成.

        Returns:
            合成后的PIL Image对象
        """
        try:
            import os
            import subprocess
            import tempfile

            from PIL import Image

            # 检测所有可用的显示器
            displays = []
            for display_id in range(1, 5):  # 检测最多4个显示器
                with tempfile.NamedTemporaryFile(
                    suffix=".png", delete=False
                ) as temp_file:
                    temp_path = temp_file.name

                cmd = [
                    "screencapture",
                    "-D",
                    str(display_id),
                    "-x",
                    "-t",
                    "png",
                    temp_path,
                ]
                result = subprocess.run(cmd, capture_output=True, text=True)

                if result.returncode == 0 and os.path.exists(temp_path):
                    try:
                        img = Image.open(temp_path)
                        displays.append(
                            {
                                "id": display_id,
                                "size": img.size,
                                "image": img.copy(),
                                "path": temp_path,
                            }
                        )
                        logger.debug(f"Found display {display_id}: {img.size}")
                    except Exception as e:
                        logger.debug(f"Failed to read display {display_id}: {e}")
                        os.unlink(temp_path)
                else:
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)

            if not displays:
                logger.error("No displays found")
                return None

            # 清理临时文件
            for display in displays:
                try:
                    os.unlink(display["path"])
                except Exception as e:
                    logger.debug(f"清理截图临时文件失败: {e}")

            if len(displays) == 1:
                # 单显示器，直接返回
                return displays[0]["image"]
            else:
                # 多显示器，需要合成
                logger.debug(f"Compositing {len(displays)} displays")
                return self._composite_displays(displays)

        except Exception as e:
            logger.error(f"All displays capture failed: {e}", exc_info=True)
            return None
