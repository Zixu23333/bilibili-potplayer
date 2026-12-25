from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import requests


ROOM_INIT_URL = "https://api.live.bilibili.com/room/v1/Room/room_init"
PLAY_INFO_URL = (
    "https://api.live.bilibili.com/xlive/web-room/v2/index/getRoomPlayInfo"
)
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
APP_VERSION = "1.0.0"

QUALITY_NAMES = {
    80: "流畅",
    150: "高清",
    250: "超清",
    400: "蓝光",
    10000: "原画",
    15000: "2K",
    20000: "4K",
    30000: "杜比",
}


class BiliBiliError(RuntimeError):
    pass


class BiliBili:
    """获取哔哩哔哩直播间可供外部播放器使用的直链。"""

    def __init__(
        self,
        rid: str | int,
        *,
        cookie: str | None = None,
        timeout: float = 15,
    ) -> None:
        room_id = str(rid).strip()
        if not room_id.isdigit():
            raise BiliBiliError(f"无效的直播间号: {rid!r}")

        self.rid = room_id
        self.timeout = timeout
        self.session = requests.Session()
        self.s = self.session
        self.headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Referer": f"https://live.bilibili.com/{room_id}",
            "Origin": "https://live.bilibili.com",
        }
        if cookie:
            self.headers["Cookie"] = cookie.strip()
        self.header = self.headers

        room_data = self._request_json(ROOM_INIT_URL, {"id": room_id})["data"]
        if room_data.get("live_status") != 1:
            raise BiliBiliError(f"bilibili {room_id} 未开播")

        self.real_room_id = int(room_data["room_id"])
        self.short_room_id = int(room_data.get("short_id") or 0)
        self.actual_qn: int | None = None
        self.selected_format: str | None = None
        self.selected_codec: str | None = None

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> "BiliBili":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _request_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self.session.get(
                url,
                headers=self.headers,
                params=params,
                timeout=self.timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            raise BiliBiliError(f"请求失败: {exc}") from exc
        except ValueError as exc:
            raise BiliBiliError("接口返回的不是有效 JSON") from exc

        if payload.get("code") != 0:
            message = payload.get("message") or payload.get("msg") or "未知错误"
            raise BiliBiliError(f"哔哩哔哩接口错误: {message}")
        if not payload.get("data"):
            raise BiliBiliError("哔哩哔哩接口未返回有效数据")
        return payload

    def _fetch_play_info(self, qn: int) -> dict[str, Any]:
        params = {
            "room_id": self.real_room_id,
            "protocol": "0,1",
            "format": "0,1,2",
            "codec": "0,1,2",
            "qn": qn,
            "platform": "h5",
            "ptype": 8,
            "dolby": 5,
            "panorama": 1,
        }
        payload = self._request_json(PLAY_INFO_URL, params)
        try:
            return payload["data"]["playurl_info"]["playurl"]
        except (KeyError, TypeError) as exc:
            raise BiliBiliError("直播接口没有返回播放地址") from exc

    @staticmethod
    def _available_qn(playurl: dict[str, Any]) -> list[int]:
        qualities: set[int] = set()
        for stream in playurl.get("stream", []):
            for stream_format in stream.get("format", []):
                for codec in stream_format.get("codec", []):
                    qualities.update(int(qn) for qn in codec.get("accept_qn", []))
        return sorted(qualities, reverse=True)

    @staticmethod
    def _choose_qn(available: list[int], requested_qn: int | None) -> int:
        if not available:
            raise BiliBiliError("直播间没有提供可用画质")
        if requested_qn is None:
            return available[0]
        if requested_qn in available:
            return requested_qn

        lower = [qn for qn in available if qn <= requested_qn]
        return max(lower) if lower else min(available)

    @staticmethod
    def _build_url(host: str, base_url: str, extra: str) -> str:
        if extra and not base_url.endswith("?") and not extra.startswith("?"):
            separator = "&" if "?" in base_url else "?"
        else:
            separator = ""
        return f"{host.rstrip('/')}{base_url}{separator}{extra}"

    def get_real_url(
        self,
        current_qn: int | None = None,
        *,
        stream_format: str = "ts",
        codec_name: str = "avc",
    ) -> dict[str, str]:
        """
        返回可直接粘贴到 PotPlayer 的直播地址。

        current_qn=None 时请求直播间当前账号可获得的最高画质。
        默认选择 HLS-TS + AVC，兼容性通常优于 HEVC、AV1 和 fMP4。
        """
        discovery_qn = current_qn if current_qn is not None else 30000
        playurl = self._fetch_play_info(discovery_qn)
        selected_qn = self._choose_qn(
            self._available_qn(playurl),
            current_qn,
        )

        if not self._contains_qn(playurl, selected_qn):
            playurl = self._fetch_play_info(selected_qn)
        elif self._current_qn(playurl, stream_format, codec_name) != selected_qn:
            playurl = self._fetch_play_info(selected_qn)

        urls, actual_qn = self._extract_urls(
            playurl,
            stream_format=stream_format,
            codec_name=codec_name,
        )
        self.actual_qn = actual_qn
        self.selected_format = stream_format
        self.selected_codec = codec_name
        return {f"线路{index}": url for index, url in enumerate(urls, 1)}

    @staticmethod
    def _contains_qn(playurl: dict[str, Any], qn: int) -> bool:
        return qn in BiliBili._available_qn(playurl)

    @staticmethod
    def _current_qn(
        playurl: dict[str, Any],
        stream_format: str,
        codec_name: str,
    ) -> int | None:
        for stream in playurl.get("stream", []):
            for item in stream.get("format", []):
                if item.get("format_name") != stream_format:
                    continue
                for codec in item.get("codec", []):
                    if codec.get("codec_name") == codec_name:
                        return int(codec.get("current_qn") or 0)
        return None

    @staticmethod
    def _extract_urls(
        playurl: dict[str, Any],
        *,
        stream_format: str,
        codec_name: str,
    ) -> tuple[list[str], int]:
        for stream in playurl.get("stream", []):
            for item in stream.get("format", []):
                if item.get("format_name") != stream_format:
                    continue
                for codec in item.get("codec", []):
                    if codec.get("codec_name") != codec_name:
                        continue

                    base_url = codec.get("base_url") or ""
                    urls = [
                        BiliBili._build_url(
                            info.get("host") or "",
                            base_url,
                            info.get("extra") or "",
                        )
                        for info in codec.get("url_info", [])
                        if info.get("host")
                    ]
                    if urls:
                        return urls, int(codec.get("current_qn") or 0)

        raise BiliBiliError(
            f"直播间没有提供 {stream_format.upper()} / {codec_name.upper()} 流"
        )


def get_real_url(
    rid: str | int,
    qn: int | None = None,
    *,
    cookie: str | None = None,
) -> dict[str, str] | bool:
    """保留简单函数调用方式；失败时返回 False。"""
    try:
        with BiliBili(rid, cookie=cookie) as bilibili:
            return bilibili.get_real_url(qn)
    except BiliBiliError as exc:
        print(f"Exception: {exc}", file=sys.stderr)
        return False


def potplayer_url(url: str, user_agent: str, referer: str) -> str:
    """附加 PotPlayer 支持的 URL 请求头参数。"""
    return f"{url}|user_agent={user_agent}&referer={referer}"


def write_m3u(
    path: Path,
    title: str,
    urls: dict[str, str],
    *,
    user_agent: str,
    referer: str,
) -> None:
    lines = ["#EXTM3U"]
    for route, url in urls.items():
        lines.extend(
            (
                f"#EXTINF:-1,{title} - {route}",
                potplayer_url(url, user_agent, referer),
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def find_potplayer(explicit_path: str | None = None) -> str | None:
    if explicit_path:
        path = Path(explicit_path).expanduser()
        return str(path) if path.is_file() else None

    command = shutil.which("PotPlayerMini64") or shutil.which("PotPlayerMini")
    if command:
        return command

    candidates = [
        Path(os.environ.get("ProgramFiles", "")) / "DAUM/PotPlayer/PotPlayerMini64.exe",
        Path(os.environ.get("ProgramFiles(x86)", ""))
        / "DAUM/PotPlayer/PotPlayerMini.exe",
    ]
    return next((str(path) for path in candidates if path.is_file()), None)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="获取哔哩哔哩直播直链，默认输出 PotPlayer 兼容的 HLS-TS/AVC 流。",
    )
    parser.add_argument("room_id", nargs="?", help="直播间号或短号")
    parser.add_argument(
        "--qn",
        type=int,
        default=None,
        help="画质编号；不指定时获取当前账号可用的最高画质",
    )
    parser.add_argument(
        "--cookie",
        default=os.environ.get("BILIBILI_COOKIE"),
        help="可选的哔哩哔哩 Cookie；也可设置 BILIBILI_COOKIE",
    )
    parser.add_argument(
        "--format",
        choices=("ts", "fmp4", "flv"),
        default="ts",
        dest="stream_format",
        help="流格式，默认 ts",
    )
    parser.add_argument(
        "--codec",
        choices=("avc", "hevc", "av1"),
        default="avc",
        help="视频编码，默认 avc",
    )
    parser.add_argument("--m3u", type=Path, help="将全部线路写入 M3U 播放列表")
    parser.add_argument(
        "--play",
        action="store_true",
        help="获取成功后用 PotPlayer 打开第一条线路",
    )
    parser.add_argument(
        "--no-proxy",
        action="store_true",
        help="禁用本地防断流代理，直接将原始 CDN 地址交给 PotPlayer",
    )
    parser.add_argument("--potplayer", help="PotPlayer 可执行文件路径")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    room_id = args.room_id or input("请输入 bilibili 直播房间号：\n").strip()
    potplayer_process: subprocess.Popen | None = None
    stream_proxy = None

    try:
        with BiliBili(room_id, cookie=args.cookie) as bilibili:
            urls = bilibili.get_real_url(
                args.qn,
                stream_format=args.stream_format,
                codec_name=args.codec,
            )

            quality = QUALITY_NAMES.get(
                bilibili.actual_qn or 0,
                str(bilibili.actual_qn or "未知"),
            )
            print(f"真实房间号: {bilibili.real_room_id}")
            print(
                f"实际画质: {quality} (qn={bilibili.actual_qn}), "
                f"格式: {args.stream_format}, 编码: {args.codec}"
            )
            for route, url in urls.items():
                print(f"{route}: {url}")

            if args.m3u:
                output = args.m3u.expanduser().resolve()
                output.parent.mkdir(parents=True, exist_ok=True)
                write_m3u(
                    output,
                    f"Bilibili Live {bilibili.real_room_id} [{quality}]",
                    urls,
                    user_agent=bilibili.headers["User-Agent"],
                    referer=bilibili.headers["Referer"],
                )
                print(f"M3U 已写入: {output}")

            if args.play:
                executable = find_potplayer(args.potplayer)
                if not executable:
                    raise BiliBiliError("未找到 PotPlayer，请使用 --potplayer 指定路径")
                if args.no_proxy:
                    potplayer_process = subprocess.Popen(
                        [
                            executable,
                            next(iter(urls.values())),
                            f'/user_agent={bilibili.headers["User-Agent"]}',
                            f'/referer={bilibili.headers["Referer"]}',
                            "/new",
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    print("已交给 PotPlayer 打开（直连模式）")
                else:
                    from stream_proxy import LocalStreamProxy

                    stream_proxy = LocalStreamProxy(
                        room_id=room_id,
                        urls=list(urls.values()),
                        headers=bilibili.headers,
                        cookie=args.cookie,
                        qn=args.qn,
                        stream_format=args.stream_format,
                        codec=args.codec,
                        log_callback=lambda msg: print(f"[代理] {msg}"),
                    ).start()
                    potplayer_process = subprocess.Popen(
                        [executable, stream_proxy.play_url, "/new"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    print("已交给 PotPlayer 打开（本地防断流代理模式）")

        if stream_proxy is not None and potplayer_process is not None:
            print("本地防断流代理运行中，关闭 PotPlayer 后将自动退出...")
            try:
                potplayer_process.wait()
            except KeyboardInterrupt:
                pass
        return 0
    except (BiliBiliError, OSError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    finally:
        if stream_proxy is not None:
            stream_proxy.stop()


if __name__ == "__main__":
    raise SystemExit(main())
