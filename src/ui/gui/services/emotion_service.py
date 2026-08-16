"""表情服务 - 管理表情资源."""

from pathlib import Path

from PySide6.QtCore import QObject, QUrl

from src.logging import get_logger
from src.utils.resource_finder import get_assets_dir

logger = get_logger()


class EmotionService(QObject):
    """表情服务 - 处理表情文件的查找和 URL 转换."""

    EXTENSIONS = (".mp4", ".webm", ".png", ".webp", ".gif", ".jpg", ".jpeg")
    ALIASES = {
        # Directional & turning states
        "left": "turn_left",
        "turn_left": "turn_left",
        "look_left": "turn_left",
        "right": "turn_right",
        "turn_right": "turn_right",
        "look_right": "turn_right",
        "forward": "neutral",
        "front": "neutral",
        # Tool & system states
        "gmail": "searching_gmail",
        "mail": "searching_gmail",
        "email": "searching_gmail",
        "search_gmail": "searching_gmail",
        "tools": "searching_tools",
        "tool": "searching_tools",
        "search_tools": "searching_tools",
        "searching": "searching_tools",
        "mcp": "searching_tools",
        "waiting": "waiting",
        "wait": "waiting",
        "standby": "waiting",
        "idle": "neutral",
        "talk": "speaking",
        "talking": "speaking",
        "listen": "listening",
        "think": "thinking",
        "processing": "thinking",
        # Emotion states
        "angry": "alert",
        "confident": "speaking",
        "confused": "thinking",
        "cool": "happy",
        "crying": "concerned",
        "delicious": "happy",
        "embarrassed": "concerned",
        "exhausted": "tired",
        "funny": "excited",
        "kissy": "happy",
        "laughing": "excited",
        "loving": "happy",
        "relaxed": "neutral",
        "resting": "tired",
        "sad": "concerned",
        "shocked": "alert",
        "silly": "excited",
        "sitting": "tired",
        "sleepy": "tired",
        "surprised": "alert",
        "tired": "tired",
        "winking": "happy",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cache: dict[str, str] = {}
        self._emotion_dir = get_assets_dir() / "ren_avatar"
        self._video_dir = self._emotion_dir / "videos"

        if not self._emotion_dir.exists():
            logger.warning(f"表情目录不存在: {self._emotion_dir}")

    def get_emotion_url(self, emotion_name: str) -> str:
        """获取表情或视频状态的 QML 可用 URL.

        Args:
            emotion_name: 表情或动作状态名称

        Returns:
            file:// URL 或空字符串
        """
        # 检查缓存
        if emotion_name in self._cache:
            return self._cache[emotion_name]

        normalized = str(emotion_name or "neutral").strip().casefold()
        normalized = self.ALIASES.get(normalized, normalized)
        path = self._find_emotion_file(normalized)
        if not path:
            # 回退到 neutral
            path = self._find_emotion_file("neutral")

        # 转换为 URL
        if path:
            url = QUrl.fromLocalFile(str(path)).toString()
        else:
            url = ""
            logger.warning(f"Ren avatar state {emotion_name} not found")

        self._cache[emotion_name] = url
        return url

    def _find_emotion_file(self, name: str) -> Path | None:
        """查找视频或表情文件 (优先匹配视频 loops)."""
        # 1. Check videos directory first for video loops
        if self._video_dir.exists():
            for ext in (".mp4", ".webm"):
                video_path = self._video_dir / f"{name}{ext}"
                if video_path.exists():
                    return video_path

        # 2. Check main ren_avatar directory
        for ext in self.EXTENSIONS:
            file_path = self._emotion_dir / f"{name}{ext}"
            if file_path.exists():
                return file_path
        return None

    def clear_cache(self):
        """清空缓存."""
        self._cache.clear()

    def preload(self, names: list[str]):
        """预加载表情与视频."""
        for name in names:
            self.get_emotion_url(name)
        logger.debug(f"已预加载 {len(names)} 个状态/表情")
