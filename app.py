from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import requests

try:
    import qrcode
    from PySide6.QtCore import QThread, Qt, Signal
    from PySide6.QtGui import QClipboard, QPixmap
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFrame,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QPlainTextEdit,
        QProgressBar,
        QSlider,
        QSpinBox,
        QStackedWidget,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )
except ModuleNotFoundError as exc:  # pragma: no cover
    missing = exc.name or "PySide6/qrcode"
    print(
        f"缺少 GUI 依赖: {missing}\n"
        "请在当前目录执行：python -m pip install -r requirements-gui.txt\n"
        "或者双击 run_app.bat 自动安装后启动。",
        file=sys.stderr,
    )
    raise SystemExit(2)

from main import (
    BiliBili,
    DEFAULT_USER_AGENT,
    QUALITY_NAMES,
    find_potplayer,
    potplayer_url,
    write_m3u,
)
from stream_proxy import LocalStreamProxy


BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
USER_APP_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "BiliLivePotPlayer"
USER_APP_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = USER_APP_DIR / "bilibili_potplayer_app.json"
QR_GENERATE_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
QR_POLL_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"
NAV_URL = "https://api.bilibili.com/x/web-interface/nav"
CREATE_NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0


QUALITY_OPTIONS = [
    ("最高可用", None),
    ("原画 qn=10000", 10000),
    ("蓝光 qn=400", 400),
    ("超清 qn=250", 250),
    ("高清 qn=150", 150),
]


APP_QSS = """
* { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 14px; }
QMainWindow, QWidget#Root { background: #f1f2f3; color: #18191c; }
QFrame#Shell {
    background: #ffffff;
    border: 1px solid #e3e5e7; border-radius: 20px;
}
QFrame#Sidebar {
    background: #f6f7f8; border: 1px solid #e7e9ec; border-radius: 16px;
}
QFrame#Card, QGroupBox {
    background: #ffffff; border: 1px solid #e3e5e7;
    border-radius: 16px; margin-top: 12px;
}
QGroupBox::title { subcontrol-origin: margin; left: 16px; padding: 0 8px; color: #18191c; font-weight: 700; }
QLabel#Title { font-size: 22px; font-weight: 700; color: #18191c; }
QLabel#BrandTag {
    color: #ffffff; background: #fb7299; border-radius: 8px;
    padding: 4px 10px; font-size: 12px; font-weight: 700;
}
QLabel#SubTitle, QLabel#Muted, QLabel#Hint { color: #61666d; }
QLabel#Badge {
    color: #008ac5; background: #e6f7fd;
    border: 1px solid #b8e8fa; border-radius: 999px; padding: 5px 12px; font-weight: 600; font-size: 12px;
}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {
    color: #18191c; background: #f6f7f8;
    border: 1px solid #dcdfe4; border-radius: 10px; padding: 8px 11px;
    selection-background-color: #00aeec; selection-color: #ffffff;
}
QPlainTextEdit, QTextEdit { padding: 10px; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    background: #ffffff; border: 1px solid #00aeec;
}
QComboBox::drop-down { border: 0; width: 26px; }
QComboBox QAbstractItemView {
    background: #ffffff; color: #18191c; selection-background-color: #ffeef3; selection-color: #fb7299;
    border: 1px solid #e3e5e7; border-radius: 8px;
}
QPushButton {
    color: #18191c; background: #f6f7f8;
    border: 1px solid #dcdfe4; border-radius: 10px; padding: 9px 14px; font-weight: 600;
}
QPushButton:hover { background: #eef0f3; border-color: #c9cdd4; }
QPushButton:pressed { background: #e3e5e7; }
QPushButton#PrimaryButton {
    color: #ffffff; background: #fb7299; border: 0;
}
QPushButton#PrimaryButton:hover { background: #ff85a8; }
QPushButton#PrimaryButton:pressed { background: #e45c84; }
QPushButton#DangerButton { color: #d93025; background: #fff1f0; border-color: #ffccc7; }
QPushButton#DangerButton:hover { background: #ffe2e0; }
QPushButton#NavButton {
    text-align: left; padding: 11px 14px; border-radius: 11px;
    background: transparent; border: 1px solid transparent; color: #61666d;
}
QPushButton#NavButton:hover { background: #eef0f3; color: #18191c; }
QPushButton#NavButton[active="true"] {
    background: #ffeef3; border-color: #ffc8d8; color: #fb7299; font-weight: 700;
}
QListWidget {
    background: #f6f7f8; border: 1px solid #e3e5e7;
    border-radius: 12px; color: #18191c; padding: 6px;
}
QListWidget::item { border-radius: 8px; padding: 9px 10px; }
QListWidget::item:selected { background: #ffeef3; color: #fb7299; font-weight: 600; }
QCheckBox { color: #18191c; spacing: 8px; }
QSlider::groove:horizontal { height: 6px; background: #e3e5e7; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #fb7299; border-radius: 3px; }
QSlider::handle:horizontal { width: 16px; height: 16px; margin: -5px 0; border-radius: 8px; background: #fb7299; border: 2px solid #ffffff; }
QProgressBar {
    border: 0; border-radius: 4px;
    background: #e7e9ec; color: transparent; height: 6px;
}
QProgressBar::chunk { border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #00aeec, stop:1 #fb7299); }
"""


def cookies_to_string(cookie_jar: requests.cookies.RequestsCookieJar) -> str:
    return "; ".join(f"{cookie.name}={cookie.value}" for cookie in cookie_jar)


def mask_cookie(cookie: str) -> str:
    cookie = (cookie or "").strip()
    if not cookie:
        return "未填写"
    parts: list[str] = []
    for item in cookie.split(";"):
        item = item.strip()
        if not item:
            continue
        name, _, value = item.partition("=")
        if name in {"SESSDATA", "bili_jct", "DedeUserID"}:
            tail = value[-4:] if len(value) > 8 else ""
            parts.append(f"{name}={value[:4]}...{tail}")
    return "; ".join(parts) or "已填写 Cookie"


def normalize_hex_color(value: Any, default: str = "#000000") -> str:
    text = str(value or "").strip()
    if "#" in text:
        text = text[text.rfind("#") + 1 :]
    text = text.strip().strip(";，,")
    if len(text) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in text):
        return f"#{text.lower()}"
    return default


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.is_file():
        return {}
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(data: dict[str, Any]) -> None:
    CONFIG_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


class QRLoginWorker(QThread):
    qr_ready = Signal(str)
    status = Signal(str)
    success = Signal(str)
    failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": DEFAULT_USER_AGENT,
                "Referer": "https://www.bilibili.com/",
                "Origin": "https://www.bilibili.com",
            }
        )

    def run(self) -> None:
        try:
            payload = self.session.get(QR_GENERATE_URL, timeout=15).json()
            if payload.get("code") != 0:
                raise RuntimeError(payload.get("message") or "二维码生成失败")
            data = payload.get("data") or {}
            login_url = data.get("url")
            qrcode_key = data.get("qrcode_key")
            if not login_url or not qrcode_key:
                raise RuntimeError("二维码接口未返回 url/qrcode_key")

            qr_path = Path(tempfile.gettempdir()) / f"bili-login-{qrcode_key}.png"
            qrcode.make(login_url).save(qr_path)
            self.qr_ready.emit(str(qr_path))
            self.status.emit("二维码已生成，请用哔哩哔哩 App 扫码确认")

            deadline = time.time() + 180
            while time.time() < deadline and not self.isInterruptionRequested():
                time.sleep(2)
                poll = self.session.get(
                    QR_POLL_URL,
                    params={"qrcode_key": qrcode_key},
                    timeout=15,
                )
                payload = poll.json()
                if payload.get("code") != 0:
                    raise RuntimeError(payload.get("message") or "二维码轮询失败")
                pdata = payload.get("data") or {}
                code = int(pdata.get("code", -1))
                message = pdata.get("message") or ""
                if code == 0:
                    cookie = cookies_to_string(self.session.cookies)
                    if "SESSDATA=" not in cookie:
                        cookie = cookies_to_string(poll.cookies)
                    if "SESSDATA=" not in cookie:
                        raise RuntimeError("扫码成功但没有拿到 SESSDATA")
                    self.success.emit(cookie)
                    return
                if code == 86101:
                    self.status.emit("等待扫码...")
                elif code == 86090:
                    self.status.emit("已扫码，等待手机确认...")
                elif code == 86038:
                    raise RuntimeError("二维码已过期，请刷新")
                else:
                    self.status.emit(message or f"等待确认，状态码 {code}")
            if not self.isInterruptionRequested():
                raise RuntimeError("二维码登录超时，请刷新二维码")
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(str(exc))


class CookieCheckWorker(QThread):
    result = Signal(bool, str)

    def __init__(self, cookie: str) -> None:
        super().__init__()
        self.cookie = cookie

    def run(self) -> None:
        try:
            headers = {"User-Agent": DEFAULT_USER_AGENT, "Cookie": self.cookie}
            payload = requests.get(NAV_URL, headers=headers, timeout=15).json()
            data = payload.get("data") or {}
            if payload.get("code") == 0 and data.get("isLogin"):
                uname = data.get("uname") or "已登录账号"
                self.result.emit(True, f"登录有效：{uname}")
            else:
                self.result.emit(False, payload.get("message") or "Cookie 未登录或已过期")
        except Exception as exc:
            self.result.emit(False, f"验证失败：{exc}")


class FetchWorker(QThread):
    success = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        room_id: str,
        cookie: str,
        qn: int | None,
        stream_format: str,
        codec: str,
    ) -> None:
        super().__init__()
        self.room_id = room_id
        self.cookie = cookie
        self.qn = qn
        self.stream_format = stream_format
        self.codec = codec

    def run(self) -> None:
        try:
            with BiliBili(self.room_id, cookie=self.cookie or None) as bilibili:
                urls = bilibili.get_real_url(
                    self.qn,
                    stream_format=self.stream_format,
                    codec_name=self.codec,
                )
                self.success.emit(
                    {
                        "urls": urls,
                        "real_room_id": bilibili.real_room_id,
                        "actual_qn": bilibili.actual_qn,
                        "headers": bilibili.headers,
                        "room_id": self.room_id,
                        "qn": self.qn,
                        "stream_format": self.stream_format,
                        "codec": self.codec,
                        "cookie": self.cookie,
                    }
                )
        except Exception as exc:
            self.failed.emit(str(exc))


class AppWindow(QMainWindow):
    proxy_log_signal = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("BiliLive PotPlayer Studio")
        self.resize(1180, 760)
        self.setMinimumSize(960, 620)
        self.config = load_config()
        self.urls: dict[str, str] = {}
        self.play_result: dict[str, Any] = {}
        self.qr_worker: QRLoginWorker | None = None
        self.fetch_worker: FetchWorker | None = None
        self.cookie_worker: CookieCheckWorker | None = None
        self.potplayer_process: subprocess.Popen | None = None
        self.stream_proxy: LocalStreamProxy | None = None
        self.proxy_log_signal.connect(self._log)
        self._build_ui()
        self._load_config_to_ui()
        self._switch_page(0)
        self._set_status("就绪")

    def _build_ui(self) -> None:
        root = QWidget(objectName="Root")
        self.setCentralWidget(root)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(18, 18, 18, 18)

        shell = QFrame(objectName="Shell")
        root_layout.addWidget(shell)
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(22, 20, 22, 22)
        shell_layout.setSpacing(16)

        header = QHBoxLayout()
        shell_layout.addLayout(header)
        title_box = QVBoxLayout()
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_row.addWidget(QLabel("LIVE STUDIO", objectName="BrandTag"))
        title_row.addWidget(QLabel("BiliLive PotPlayer", objectName="Title"))
        title_row.addStretch(1)
        title_box.addLayout(title_row)
        title_box.addWidget(
            QLabel(
                "哔哩哔哩直播源代理 · 自动切线防断流 · PotPlayer 播放",
                objectName="SubTitle",
            )
        )
        header.addLayout(title_box, 1)
        self.login_badge = QLabel("未登录", objectName="Badge")
        self.player_badge = QLabel("PotPlayer 待检测", objectName="Badge")
        header.addWidget(self.login_badge)
        header.addWidget(self.player_badge)

        body = QHBoxLayout()
        body.setSpacing(16)
        shell_layout.addLayout(body, 1)

        sidebar = QFrame(objectName="Sidebar")
        sidebar.setFixedWidth(190)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(10, 10, 10, 10)
        side_layout.setSpacing(8)
        self.nav_buttons: list[QPushButton] = []
        for text, index in [
            ("播放控制", 0),
            ("登录", 1),
            ("画质/设置", 2),
            ("日志", 3),
        ]:
            btn = QPushButton(text, objectName="NavButton")
            btn.setProperty("active", index == 0)
            btn.clicked.connect(lambda checked=False, i=index: self._switch_page(i))
            self.nav_buttons.append(btn)
            side_layout.addWidget(btn)
        side_layout.addStretch(1)
        hint = QLabel("自动代理拉流与切线，防止 PotPlayer 观看过程中断流。", objectName="Hint")
        hint.setWordWrap(True)
        side_layout.addWidget(hint)
        body.addWidget(sidebar)

        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)
        self.stack.addWidget(self._page_play())
        self.stack.addWidget(self._page_login())
        self.stack.addWidget(self._page_settings())
        self.stack.addWidget(self._page_logs())

        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        shell_layout.addWidget(self.progress)

    def _page_play(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        top = QGroupBox("播放控制")
        grid = QGridLayout(top)
        grid.setSpacing(12)
        self.room_input = QLineEdit()
        self.room_input.setPlaceholderText("输入 B 站直播间号，例如 6")
        self.quality_combo = QComboBox()
        for label, value in QUALITY_OPTIONS:
            self.quality_combo.addItem(label, value)
        self.format_combo = QComboBox()
        self.format_combo.addItems(["ts", "fmp4", "flv"])
        self.codec_combo = QComboBox()
        self.codec_combo.addItems(["avc", "hevc", "av1"])
        self.fetch_btn = QPushButton("获取直播源")
        self.fetch_btn.clicked.connect(lambda: self.fetch_source(False))
        self.start_btn = QPushButton("启动 PotPlayer", objectName="PrimaryButton")
        self.start_btn.clicked.connect(lambda: self.fetch_source(True))
        grid.addWidget(QLabel("直播间号"), 0, 0)
        grid.addWidget(self.room_input, 1, 0)
        grid.addWidget(QLabel("画质"), 0, 1)
        grid.addWidget(self.quality_combo, 1, 1)
        grid.addWidget(QLabel("格式"), 0, 2)
        grid.addWidget(self.format_combo, 1, 2)
        grid.addWidget(QLabel("编码"), 0, 3)
        grid.addWidget(self.codec_combo, 1, 3)
        grid.addWidget(self.fetch_btn, 1, 4)
        grid.addWidget(self.start_btn, 1, 5)
        grid.setColumnStretch(0, 3)
        layout.addWidget(top)

        mid = QHBoxLayout()
        layout.addLayout(mid, 1)
        source_box = QGroupBox("直播源线路")
        source_layout = QVBoxLayout(source_box)
        self.route_list = QListWidget()
        source_layout.addWidget(self.route_list, 1)
        route_actions = QHBoxLayout()
        self.copy_btn = QPushButton("复制当前线路")
        self.copy_btn.clicked.connect(self.copy_selected_url)
        self.m3u_btn = QPushButton("保存 M3U")
        self.m3u_btn.clicked.connect(self.save_m3u)
        self.play_selected_btn = QPushButton("只打开当前线路")
        self.play_selected_btn.clicked.connect(self.launch_potplayer)
        route_actions.addWidget(self.copy_btn)
        route_actions.addWidget(self.m3u_btn)
        route_actions.addWidget(self.play_selected_btn)
        source_layout.addLayout(route_actions)
        mid.addWidget(source_box, 1)

        preview = QGroupBox("播放链路预览")
        prev_layout = QVBoxLayout(preview)
        self.preview_label = QLabel("输入直播间号后点击「获取直播源」或直接启动")
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setMinimumHeight(200)
        self.preview_label.setStyleSheet(
            "border-radius:12px; background:#f6f7f8; border:1px dashed #d8dce0; color:#61666d;"
        )
        prev_layout.addWidget(self.preview_label, 1)
        self.auto_play_check = QCheckBox("获取后自动打开 PotPlayer")
        self.auto_play_check.setChecked(True)
        prev_layout.addWidget(self.auto_play_check)
        mid.addWidget(preview, 1)
        return page

    def _page_login(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        qr_group = QGroupBox("扫码登录")
        qr_layout = QVBoxLayout(qr_group)
        self.qr_label = QLabel("点击下方「刷新二维码」获取登录码")
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setMinimumSize(260, 260)
        self.qr_label.setStyleSheet(
            "border-radius:14px; background:#f6f7f8; border:1px dashed #d8dce0; color:#61666d;"
        )
        qr_layout.addWidget(self.qr_label)
        self.qr_status = QLabel("扫码后会自动保存 Cookie", objectName="Hint")
        self.qr_status.setWordWrap(True)
        qr_layout.addWidget(self.qr_status)
        qr_buttons = QHBoxLayout()
        self.qr_btn = QPushButton("刷新二维码", objectName="PrimaryButton")
        self.qr_btn.clicked.connect(self.start_qr_login)
        self.qr_stop_btn = QPushButton("停止")
        self.qr_stop_btn.clicked.connect(self.stop_qr_login)
        qr_buttons.addWidget(self.qr_btn)
        qr_buttons.addWidget(self.qr_stop_btn)
        qr_layout.addLayout(qr_buttons)
        layout.addWidget(qr_group, 1)

        cookie_group = QGroupBox("Cookie 登录")
        cookie_layout = QVBoxLayout(cookie_group)
        self.cookie_edit = QPlainTextEdit()
        self.cookie_edit.setPlaceholderText(
            "SESSDATA=你的SESSDATA; bili_jct=...; DedeUserID=..."
        )
        cookie_layout.addWidget(self.cookie_edit, 1)
        self.cookie_summary = QLabel("未填写", objectName="Hint")
        self.cookie_summary.setWordWrap(True)
        cookie_layout.addWidget(self.cookie_summary)
        cookie_buttons = QHBoxLayout()
        self.save_cookie_btn = QPushButton("保存 Cookie")
        self.save_cookie_btn.clicked.connect(self.save_cookie)
        self.verify_cookie_btn = QPushButton("验证登录")
        self.verify_cookie_btn.clicked.connect(self.verify_cookie)
        self.clear_cookie_btn = QPushButton("清除", objectName="DangerButton")
        self.clear_cookie_btn.clicked.connect(self.clear_cookie)
        cookie_buttons.addWidget(self.save_cookie_btn)
        cookie_buttons.addWidget(self.verify_cookie_btn)
        cookie_buttons.addWidget(self.clear_cookie_btn)
        cookie_layout.addLayout(cookie_buttons)
        layout.addWidget(cookie_group, 2)
        return page

    def _page_settings(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        group = QGroupBox("PotPlayer 与 NVIDIA")
        grid = QGridLayout(group)
        self.potplayer_input = QLineEdit()
        self.potplayer_input.setPlaceholderText(
            "留空则自动检测 PotPlayerMini64.exe"
        )
        self.browse_potplayer_btn = QPushButton("选择")
        self.browse_potplayer_btn.clicked.connect(self.browse_potplayer)
        self.detect_potplayer_btn = QPushButton("自动检测")
        self.detect_potplayer_btn.clicked.connect(self.detect_potplayer)
        grid.addWidget(QLabel("PotPlayer 路径"), 0, 0)
        grid.addWidget(self.potplayer_input, 1, 0)
        grid.addWidget(self.browse_potplayer_btn, 1, 1)
        grid.addWidget(self.detect_potplayer_btn, 1, 2)
        self.nvidia_hint = QLabel(
            "NVIDIA 提高画质/帧率主要依赖显卡驱动和 PotPlayer 内置视频渲染器。"
            "软件会负责拿到浏览器等效请求头的直播源，避免 PotPlayer 403。",
            objectName="Hint",
        )
        self.nvidia_hint.setWordWrap(True)
        grid.addWidget(self.nvidia_hint, 2, 0, 1, 3)
        layout.addWidget(group)

        actions = QHBoxLayout()
        self.save_settings_btn = QPushButton("保存设置", objectName="PrimaryButton")
        self.save_settings_btn.clicked.connect(self.save_all_config)
        self.open_config_btn = QPushButton("打开配置目录")
        self.open_config_btn.clicked.connect(lambda: os.startfile(str(USER_APP_DIR)))
        actions.addWidget(self.save_settings_btn)
        actions.addWidget(self.open_config_btn)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addStretch(1)
        return page

    def _page_logs(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        self.log_edit = QTextEdit()
        self.log_edit.setReadOnly(True)
        layout.addWidget(self.log_edit, 1)
        buttons = QHBoxLayout()
        clear_btn = QPushButton("清空日志")
        clear_btn.clicked.connect(self.log_edit.clear)
        buttons.addWidget(clear_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return page

    def _switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _load_config_to_ui(self) -> None:
        self.room_input.setText(str(self.config.get("room_id") or ""))
        cookie = self.config.get("cookie") or ""
        self.cookie_edit.setPlainText(cookie)
        self.cookie_summary.setText(mask_cookie(cookie))
        self.login_badge.setText("Cookie 已保存" if cookie else "未登录")
        self.potplayer_input.setText(self.config.get("potplayer") or "")
        self.detect_potplayer()

    def collect_config(self) -> dict[str, Any]:
        data = dict(self.config)
        for key in list(data):
            if key.startswith("danmu_"):
                data.pop(key, None)
        data.update(
            {
                "room_id": self.room_input.text().strip(),
                "cookie": self.cookie_edit.toPlainText().strip(),
                "potplayer": self.potplayer_input.text().strip(),
            }
        )
        return data

    def save_all_config(self) -> None:
        self.config = self.collect_config()
        save_config(self.config)
        self.cookie_summary.setText(mask_cookie(self.config.get("cookie") or ""))
        self._log("设置已保存")

    def save_cookie(self) -> None:
        self.save_all_config()
        self.login_badge.setText(
            "Cookie 已保存" if self.cookie_edit.toPlainText().strip() else "未登录"
        )
        self._set_status("Cookie 已保存")

    def clear_cookie(self) -> None:
        self.cookie_edit.clear()
        self.save_all_config()
        self.login_badge.setText("未登录")
        self._set_status("Cookie 已清除")

    def start_qr_login(self) -> None:
        self.stop_qr_login()
        self.qr_worker = QRLoginWorker()
        self.qr_worker.qr_ready.connect(self._show_qr)
        self.qr_worker.status.connect(self._set_qr_status)
        self.qr_worker.success.connect(self._qr_success)
        self.qr_worker.failed.connect(self._qr_failed)
        self.qr_worker.finished.connect(lambda: self.progress.setRange(0, 1))
        self.progress.setRange(0, 0)
        self.qr_worker.start()

    def stop_qr_login(self) -> None:
        if self.qr_worker and self.qr_worker.isRunning():
            self.qr_worker.requestInterruption()
            self.qr_worker.wait(1200)
        if hasattr(self, "progress"):
            self.progress.setRange(0, 1)

    def _show_qr(self, path: str) -> None:
        pixmap = QPixmap(path).scaled(
            250,
            250,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.qr_label.setPixmap(pixmap)

    def _set_qr_status(self, text: str) -> None:
        self.qr_status.setText(text)
        self._log(text)

    def _qr_success(self, cookie: str) -> None:
        self.cookie_edit.setPlainText(cookie)
        self.save_cookie()
        self.login_badge.setText("扫码已登录")
        self.qr_status.setText("扫码登录成功，Cookie 已保存")
        self._log("扫码登录成功，Cookie 已保存")
        self.progress.setRange(0, 1)

    def _qr_failed(self, message: str) -> None:
        self.qr_status.setText(message)
        self._set_status("扫码登录失败")
        self._log(f"扫码登录失败：{message}")
        self.progress.setRange(0, 1)

    def verify_cookie(self) -> None:
        cookie = self.cookie_edit.toPlainText().strip()
        if not cookie:
            self._set_status("请先填写 Cookie")
            return
        self.cookie_worker = CookieCheckWorker(cookie)
        self.cookie_worker.result.connect(self._cookie_checked)
        self.progress.setRange(0, 0)
        self.cookie_worker.finished.connect(lambda: self.progress.setRange(0, 1))
        self.cookie_worker.start()

    def _cookie_checked(self, ok: bool, message: str) -> None:
        self.login_badge.setText("登录有效" if ok else "登录无效")
        self._set_status(message)
        self._log(message)

    def fetch_source(self, auto_play: bool = False) -> None:
        room_id = self.room_input.text().strip()
        if not room_id:
            self._set_status("请先输入直播间号")
            self._switch_page(0)
            return
        self.save_all_config()
        qn = self.quality_combo.currentData()
        stream_format = self.format_combo.currentText()
        codec = self.codec_combo.currentText()
        cookie = self.cookie_edit.toPlainText().strip()
        self.fetch_worker = FetchWorker(room_id, cookie, qn, stream_format, codec)
        self.fetch_worker.success.connect(lambda result: self._fetch_success(result, auto_play))
        self.fetch_worker.failed.connect(self._fetch_failed)
        self.progress.setRange(0, 0)
        self.fetch_worker.finished.connect(lambda: self.progress.setRange(0, 1))
        self._set_status("正在获取直播源...")
        self.fetch_worker.start()

    def _fetch_success(self, result: dict, auto_play: bool = False) -> None:
        self.play_result = result
        self.urls = result["urls"]
        self.route_list.clear()
        for route, url in self.urls.items():
            item = QListWidgetItem(f"{route}  ·  {url[:92]}...")
            item.setData(Qt.ItemDataRole.UserRole, route)
            self.route_list.addItem(item)
        if self.route_list.count():
            self.route_list.setCurrentRow(0)
        qn = result.get("actual_qn") or 0
        quality = QUALITY_NAMES.get(qn, str(qn or "未知"))
        self.preview_label.setText(
            f"真实房间号：{result.get('real_room_id')}\n"
            f"实际画质：{quality} qn={qn}\n"
            f"线路数量：{len(self.urls)}"
        )
        self._set_status("直播源获取成功")
        self._log(
            f"直播源获取成功：real_room_id={result.get('real_room_id')}, "
            f"qn={qn}, routes={len(self.urls)}"
        )
        if auto_play and self.auto_play_check.isChecked():
            self.launch_potplayer()

    def _fetch_failed(self, message: str) -> None:
        self._set_status("直播源获取失败")
        self._log(f"直播源获取失败：{message}")
        QMessageBox.warning(self, "获取失败", message)

    def selected_url(self) -> str | None:
        item = self.route_list.currentItem()
        if not item:
            return next(iter(self.urls.values()), None)
        route = item.data(Qt.ItemDataRole.UserRole)
        return self.urls.get(route)

    def copy_selected_url(self) -> None:
        url = self.selected_url()
        if not url:
            self._set_status("没有可复制的直播源")
            return
        headers = self.play_result.get("headers") or {}
        user_agent = headers.get("User-Agent", DEFAULT_USER_AGENT)
        referer = headers.get(
            "Referer",
            f"https://live.bilibili.com/{self.room_input.text().strip()}",
        )
        QApplication.clipboard().setText(
            potplayer_url(url, user_agent, referer),
            QClipboard.Mode.Clipboard,
        )
        self._set_status("已复制当前线路（含 PotPlayer 请求头）")

    def save_m3u(self) -> None:
        if not self.urls or not self.play_result:
            self._set_status("请先获取直播源")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "保存 M3U",
            str(APP_DIR / "bilibili-live.m3u"),
            "M3U (*.m3u)",
        )
        if not path:
            return
        headers = self.play_result.get("headers") or {}
        title = f"Bilibili Live {self.play_result.get('real_room_id')}"
        write_m3u(
            Path(path),
            title,
            self.urls,
            user_agent=headers.get("User-Agent", DEFAULT_USER_AGENT),
            referer=headers.get("Referer", "https://live.bilibili.com/"),
        )
        self._set_status("M3U 已保存")
        self._log(f"M3U 已保存：{path}")

    def stop_stream_proxy(self) -> None:
        if self.stream_proxy is not None:
            self.stream_proxy.stop()
            self.stream_proxy = None

    def launch_potplayer(self) -> int | None:
        url = self.selected_url()
        if not url:
            self._set_status("请先获取直播源")
            return None
        executable = find_potplayer(self.potplayer_input.text().strip() or None)
        if not executable:
            QMessageBox.warning(self, "未找到 PotPlayer", "请在设置中选择 PotPlayerMini64.exe")
            self._switch_page(2)
            return None
        headers = self.play_result.get("headers") or {}
        selected_index = max(0, self.route_list.currentRow())
        self.stop_stream_proxy()
        self.stream_proxy = LocalStreamProxy(
            room_id=self.play_result.get("room_id") or self.room_input.text().strip(),
            urls=list(self.urls.values()),
            headers=headers,
            cookie=self.play_result.get("cookie") or self.cookie_edit.toPlainText().strip() or None,
            qn=self.play_result.get("qn"),
            stream_format=self.play_result.get("stream_format") or self.format_combo.currentText(),
            codec=self.play_result.get("codec") or self.codec_combo.currentText(),
            initial_index=selected_index,
            log_callback=self.proxy_log_signal.emit,
        ).start()
        self.potplayer_process = subprocess.Popen(
            [executable, self.stream_proxy.play_url, "/new"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.player_badge.setText("PotPlayer 已启动")
        self._set_status("已启动 PotPlayer（本地防断流代理）")
        self._log("已通过本地防断流代理启动 PotPlayer，支持自动切线与过期刷新")
        return self.potplayer_process.pid

    def browse_potplayer(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 PotPlayer",
            str(Path(os.environ.get("ProgramFiles", "C:/Program Files"))),
            "Exe (*.exe)",
        )
        if path:
            self.potplayer_input.setText(path)
            self.save_all_config()
            self.detect_potplayer()

    def detect_potplayer(self) -> None:
        explicit = self.potplayer_input.text().strip() if hasattr(self, "potplayer_input") else ""
        found = find_potplayer(explicit or None)
        if found:
            self.player_badge.setText("PotPlayer 已检测")
            if not explicit:
                self.potplayer_input.setText(found)
            self._log(f"检测到 PotPlayer：{found}")
        else:
            self.player_badge.setText("PotPlayer 待配置")

    def _set_status(self, text: str) -> None:
        self.statusBar().showMessage(text, 5000)

    def _log(self, text: str) -> None:
        if not hasattr(self, "log_edit"):
            return
        ts = time.strftime("%H:%M:%S")
        cookie = self.cookie_edit.toPlainText().strip() if hasattr(self, "cookie_edit") else ""
        safe = text.replace(cookie, "[COOKIE]") if cookie else text
        self.log_edit.append(f"[{ts}] {safe}")

    def closeEvent(self, event) -> None:  # noqa: N802
        self.save_all_config()
        self.stop_qr_login()
        self.stop_stream_proxy()
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyleSheet(APP_QSS)
    window = AppWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
