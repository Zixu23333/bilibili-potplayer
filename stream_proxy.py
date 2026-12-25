from __future__ import annotations

import re
import threading
import time
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse, urlunparse

import requests

from main import BiliBili, BiliBiliError, DEFAULT_USER_AGENT


_URI_ATTR_RE = re.compile(r'URI="([^"]+)"')
_MEDIA_SEQ_RE = re.compile(r"^#EXT-X-MEDIA-SEQUENCE:(\d+)")


class _StreamState:
    """线程安全地维护当前直播间多线路列表、请求头与自动刷新状态。"""

    def __init__(
        self,
        *,
        room_id: str | int,
        urls: list[str],
        headers: dict[str, str],
        cookie: str | None = None,
        qn: int | None = None,
        stream_format: str = "ts",
        codec: str = "avc",
        initial_index: int = 0,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.room_id = str(room_id).strip()
        self.urls = list(urls)
        self.headers = dict(headers)
        self.cookie = cookie
        self.qn = qn
        self.stream_format = stream_format
        self.codec = codec
        self.current_index = initial_index % len(self.urls) if self.urls else 0
        self.log_callback = log_callback

        self.lock = threading.RLock()
        self.session = requests.Session()
        self.last_refresh_at = time.monotonic()
        self.needs_discontinuity = False
        self.discontinuity_uris: deque[str] = deque(maxlen=32)
        self.last_media_sequence: int | None = None
        self.stopped = False

    def log(self, message: str) -> None:
        if self.log_callback:
            try:
                self.log_callback(message)
            except Exception:
                pass

    def close(self) -> None:
        with self.lock:
            self.stopped = True
            self.session.close()

    def current_url(self) -> str:
        with self.lock:
            if not self.urls:
                raise BiliBiliError("没有可用的直播流地址")
            return self.urls[self.current_index]

    def all_urls(self) -> list[str]:
        with self.lock:
            if not self.urls:
                return []
            ordered = self.urls[self.current_index :] + self.urls[: self.current_index]
            return ordered

    def rotate_route(self, reason: str = "") -> str:
        with self.lock:
            if len(self.urls) > 1:
                self.current_index = (self.current_index + 1) % len(self.urls)
                self.needs_discontinuity = True
                suffix = f"（{reason}）" if reason else ""
                self.log(f"代理自动切换到线路 {self.current_index + 1}{suffix}")
            return self.current_url()

    def refresh_urls(self, *, force: bool = False, reason: str = "") -> bool:
        with self.lock:
            if self.stopped:
                return False
            now = time.monotonic()
            if not force and (now - self.last_refresh_at) < 5.0:
                return bool(self.urls)

            try:
                with BiliBili(self.room_id, cookie=self.cookie) as bili:
                    new_urls_map = bili.get_real_url(
                        self.qn,
                        stream_format=self.stream_format,
                        codec_name=self.codec,
                    )
                    new_urls = list(new_urls_map.values())
                    if not new_urls:
                        return False
                    self.urls = new_urls
                    self.current_index = 0
                    self.headers = dict(bili.headers)
                    self.last_refresh_at = time.monotonic()
                    self.needs_discontinuity = True
                    suffix = f"（{reason}）" if reason else ""
                    self.log(f"代理已刷新直播源，共 {len(new_urls)} 条线路{suffix}")
                    return True
            except Exception as exc:
                self.last_refresh_at = time.monotonic()
                self.log(f"代理刷新直播源失败：{exc}")
                return False

    def request_headers(self) -> dict[str, str]:
        with self.lock:
            headers = {
                "User-Agent": self.headers.get("User-Agent", DEFAULT_USER_AGENT),
                "Referer": self.headers.get(
                    "Referer", f"https://live.bilibili.com/{self.room_id}"
                ),
                "Origin": self.headers.get("Origin", "https://live.bilibili.com"),
                "Connection": "keep-alive",
            }
            cookie = self.headers.get("Cookie") or self.cookie
            if cookie:
                headers["Cookie"] = cookie
            return headers


def _swap_host(original_url: str, route_url: str) -> str:
    """将分片 URL 的 CDN 节点替换为另一条线路的协议和域名。"""
    orig = urlparse(original_url)
    target = urlparse(route_url)
    if not target.scheme or not target.netloc:
        return original_url
    return urlunparse(
        (target.scheme, target.netloc, orig.path, orig.params, orig.query, orig.fragment)
    )


def _make_handler(state: _StreamState, port_holder: list[int]) -> type[BaseHTTPRequestHandler]:
    class StreamProxyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            return

        def _base_proxy_url(self) -> str:
            return f"http://127.0.0.1:{port_holder[0]}"

        def do_HEAD(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path in ("/live.m3u8", "/playlist"):
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/vnd.apple.mpegurl; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
            elif parsed.path == "/live.flv":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "video/x-flv")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
            else:
                self.send_response(HTTPStatus.OK)
                self.send_header("Connection", "close")
                self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/live.m3u8":
                self._serve_playlist(explicit_url=None)
            elif parsed.path == "/playlist":
                qs = parse_qs(parsed.query)
                target = unquote(qs.get("url", [""])[0])
                if not target:
                    self.send_error(HTTPStatus.BAD_REQUEST, "Missing url")
                    return
                self._serve_playlist(explicit_url=target)
            elif parsed.path == "/seg":
                qs = parse_qs(parsed.query)
                target = unquote(qs.get("url", [""])[0])
                if not target:
                    self.send_error(HTTPStatus.BAD_REQUEST, "Missing url")
                    return
                self._serve_segment(target)
            elif parsed.path == "/live.flv":
                self._serve_flv()
            else:
                self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

        def _fetch_playlist_text(self, explicit_url: str | None) -> tuple[str, str] | None:
            # 超过 20 分钟主动检查一次，或遇到 403/错误时立即切线并刷新
            if (time.monotonic() - state.last_refresh_at) > 1200 and explicit_url is None:
                state.refresh_urls(reason="定时保活刷新")

            attempts = max(len(state.urls), 1) + 2
            refreshed = False

            for attempt in range(attempts):
                if state.stopped:
                    return None
                upstream_url = explicit_url or state.current_url()
                try:
                    resp = state.session.get(
                        upstream_url,
                        headers=state.request_headers(),
                        timeout=(5, 10),
                    )
                    if resp.status_code in (403, 404, 410) or resp.status_code >= 500:
                        raise requests.HTTPError(
                            f"HTTP {resp.status_code}", response=resp
                        )
                    resp.raise_for_status()
                    text = resp.text
                    if "#EXTM3U" not in text:
                        raise ValueError("上游返回的不是有效的 M3U8 列表")
                    return resp.url or upstream_url, text
                except Exception as exc:
                    if explicit_url is not None:
                        # 子播放列表失败时，尝试刷新主列表并回退到新线路
                        explicit_url = None
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    if status in (403, 410) and not refreshed:
                        refreshed = True
                        state.refresh_urls(force=True, reason=f"HTTP {status}")
                    elif attempt + 1 < len(state.urls):
                        state.rotate_route(str(exc))
                    elif not refreshed:
                        refreshed = True
                        state.refresh_urls(force=True, reason=str(exc))
                    else:
                        state.rotate_route(str(exc))
                    time.sleep(0.2)
            return None

        def _rewrite_playlist(self, base_url: str, text: str) -> str:
            proxy_base = self._base_proxy_url()
            lines = text.splitlines()
            out: list[str] = []
            is_master = "#EXT-X-STREAM-INF" in text
            expect_stream_uri = False
            first_segment_seen = False

            with state.lock:
                # 检测 media sequence 是否回退（常见于 CDN 切节点）
                for line in lines:
                    m = _MEDIA_SEQ_RE.match(line.strip())
                    if m:
                        seq = int(m.group(1))
                        if (
                            state.last_media_sequence is not None
                            and seq < state.last_media_sequence
                        ):
                            state.needs_discontinuity = True
                        state.last_media_sequence = seq
                        break

            for raw_line in lines:
                line = raw_line.strip()
                if not line:
                    continue

                if line.startswith("#"):
                    if line.startswith("#EXT-X-STREAM-INF"):
                        expect_stream_uri = True
                        out.append(raw_line)
                        continue

                    if line.startswith("#EXT-X-MAP:") or line.startswith("#EXT-X-KEY:"):
                        def _replace_uri(match: re.Match[str]) -> str:
                            abs_uri = urljoin(base_url, match.group(1))
                            return f'URI="{proxy_base}/seg?url={quote(abs_uri, safe="")}"'

                        out.append(_URI_ATTR_RE.sub(_replace_uri, raw_line))
                        continue

                    out.append(raw_line)
                    continue

                abs_uri = urljoin(base_url, line)
                if is_master and expect_stream_uri:
                    expect_stream_uri = False
                    out.append(f"{proxy_base}/playlist?url={quote(abs_uri, safe='')}")
                    continue

                if not first_segment_seen:
                    first_segment_seen = True
                    with state.lock:
                        if state.needs_discontinuity:
                            state.needs_discontinuity = False
                            if abs_uri not in state.discontinuity_uris:
                                state.discontinuity_uris.append(abs_uri)
                        if abs_uri in state.discontinuity_uris:
                            if not out or out[-1].strip() != "#EXT-X-DISCONTINUITY":
                                out.append("#EXT-X-DISCONTINUITY")

                out.append(f"{proxy_base}/seg?url={quote(abs_uri, safe='')}")

            return "\n".join(out) + "\n"

        def _serve_playlist(self, explicit_url: str | None) -> None:
            result = self._fetch_playlist_text(explicit_url)
            if not result:
                self.send_error(HTTPStatus.BAD_GATEWAY, "Failed to fetch upstream playlist")
                return

            final_url, text = result
            rewritten = self._rewrite_playlist(final_url, text)
            body = rewritten.encode("utf-8")
            try:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/vnd.apple.mpegurl; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-cache, no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        def _serve_segment(self, target_url: str) -> None:
            candidates: list[str] = [target_url]
            for route in state.all_urls():
                swapped = _swap_host(target_url, route)
                if swapped not in candidates:
                    candidates.append(swapped)

            refreshed = False
            for round_idx in range(2):
                for url in list(candidates):
                    if state.stopped:
                        return
                    try:
                        resp = state.session.get(
                            url,
                            headers=state.request_headers(),
                            timeout=(5, 15),
                        )
                        if resp.status_code in (403, 404, 410) or resp.status_code >= 500:
                            raise requests.HTTPError(
                                f"HTTP {resp.status_code}", response=resp
                            )
                        resp.raise_for_status()
                        data = resp.content
                        if not data:
                            raise ValueError("空分片")
                        content_type = resp.headers.get(
                            "Content-Type", "video/mp2t"
                        )
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", content_type)
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        return
                    except Exception:
                        continue

                if round_idx == 0 and not refreshed:
                    refreshed = True
                    if state.refresh_urls(force=True, reason="分片拉取失败"):
                        for route in state.all_urls():
                            swapped = _swap_host(target_url, route)
                            if swapped not in candidates:
                                candidates.append(swapped)

            try:
                self.send_error(HTTPStatus.BAD_GATEWAY, "Failed to fetch segment")
            except OSError:
                pass

        def _serve_flv(self) -> None:
            headers_sent = False
            first_stream = True
            consecutive_failures = 0

            while not state.stopped:
                upstream_url = state.current_url()
                try:
                    with state.session.get(
                        upstream_url,
                        headers=state.request_headers(),
                        stream=True,
                        timeout=(6, 15),
                    ) as resp:
                        if resp.status_code in (403, 404, 410) or resp.status_code >= 500:
                            raise requests.HTTPError(
                                f"HTTP {resp.status_code}", response=resp
                            )
                        resp.raise_for_status()

                        if not headers_sent:
                            self.send_response(HTTPStatus.OK)
                            self.send_header("Content-Type", "video/x-flv")
                            self.send_header("Cache-Control", "no-cache")
                            self.send_header("Connection", "close")
                            self.end_headers()
                            headers_sent = True

                        consecutive_failures = 0
                        skip_remaining = 0 if first_stream else 13
                        first_stream = False

                        for chunk in resp.iter_content(chunk_size=65536):
                            if state.stopped:
                                return
                            if not chunk:
                                continue
                            if skip_remaining > 0:
                                if len(chunk) <= skip_remaining:
                                    skip_remaining -= len(chunk)
                                    continue
                                chunk = chunk[skip_remaining:]
                                skip_remaining = 0
                            self.wfile.write(chunk)
                            self.wfile.flush()

                    # 上游正常 EOF（断流），准备重连
                    state.log("FLV 上游断流，正在自动重连...")
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return
                except Exception as exc:
                    consecutive_failures += 1
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    if status in (403, 410) or consecutive_failures >= len(state.urls):
                        state.refresh_urls(force=True, reason=f"FLV 重连: {exc}")
                    else:
                        state.rotate_route(f"FLV 重连: {exc}")
                    if consecutive_failures > max(len(state.urls) * 2, 4):
                        return
                    time.sleep(0.5)
                    continue

                state.rotate_route("FLV 上游断开")
                time.sleep(0.3)

    return StreamProxyHandler


class LocalStreamProxy:
    """本地 HTTP 直播流中继代理：自动保活、切线容灾与过期刷新。"""

    def __init__(
        self,
        *,
        room_id: str | int,
        urls: list[str],
        headers: dict[str, str],
        cookie: str | None = None,
        qn: int | None = None,
        stream_format: str = "ts",
        codec: str = "avc",
        initial_index: int = 0,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.state = _StreamState(
            room_id=room_id,
            urls=urls,
            headers=headers,
            cookie=cookie,
            qn=qn,
            stream_format=stream_format,
            codec=codec,
            initial_index=initial_index,
            log_callback=log_callback,
        )
        self.stream_format = stream_format
        self._port_holder: list[int] = [0]
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "LocalStreamProxy":
        handler_cls = _make_handler(self.state, self._port_holder)
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self._server.daemon_threads = True
        self._port_holder[0] = int(self._server.server_address[1])
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="BiliLiveStreamProxy",
            daemon=True,
        )
        self._thread.start()
        self.state.log(f"本地防断流代理已启动: {self.play_url}")
        return self

    @property
    def port(self) -> int:
        return self._port_holder[0]

    @property
    def play_url(self) -> str:
        suffix = "live.flv" if self.stream_format == "flv" else "live.m3u8"
        return f"http://127.0.0.1:{self.port}/{suffix}"

    def stop(self) -> None:
        self.state.close()
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except OSError:
                pass
            self._server = None
        self._thread = None
