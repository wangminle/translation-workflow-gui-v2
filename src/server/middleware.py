"""ASGI 压缩中间件：只压缩文本类响应，二进制与分段响应原样透传。

不使用 Starlette 的 ``GZipMiddleware``：各版本的实现细节不同（例如 206 分段响应
是否压缩、是否删除 Content-Length），会让宿主机与部署容器表现不一致。这里只看
响应自身的状态与头部，行为与框架版本无关。

跳过条件（任一命中即透传）：
  * 请求不接受 gzip（按 q 值与 ``*`` 通配解析，``gzip;q=0`` 视为拒绝）；
  * 响应状态不是 200 段（204/206/304 等没有可整体压缩的实体）；
  * 已带 ``Content-Encoding`` 或 ``Content-Range``；
  * 响应声明了 ``Accept-Ranges``：同一 URL 的 206 响应直接透传原始字节，
    压缩表示若沿用原始强 ETag，续传客户端会把两种表示拼在一起；
  * Content-Type 不是文本类（PDF/zip/docx/xlsx/图片/音视频一律不压）。
"""
from __future__ import annotations

import math
import zlib

# 可以压缩的完整 MIME 类型；text/* 另行放行（SSE 除外），+json/+xml 后缀也放行。
COMPRESSIBLE_TYPES = frozenset({
    "application/json",
    "application/javascript",
    "application/x-javascript",
    "application/xml",
    "application/xhtml+xml",
    "application/rss+xml",
    "application/atom+xml",
    "application/manifest+json",
    "application/ld+json",
    "image/svg+xml",
})
SKIPPED_TYPES = frozenset({"text/event-stream"})


def _content_type(message: dict) -> str:
    for name, value in message.get("headers") or []:
        if name.lower() == b"content-type":
            return value.decode("latin-1")
    return ""


def _content_length(message: dict) -> int | None:
    for name, value in message.get("headers") or []:
        if name.lower() == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None
    return None


def is_compressible_type(content_type: str) -> bool:
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if not mime or mime in SKIPPED_TYPES:
        return False
    if mime.startswith("text/"):
        return True
    if mime in COMPRESSIBLE_TYPES:
        return True
    return mime.endswith(("+json", "+xml"))


def accepts_gzip(header: bytes | str | None) -> bool:
    """按 RFC 9110 的 q 值解析 Accept-Encoding；显式 gzip 优先于 x-gzip 与 ``*``。

    只看子串会把 ``gzip;q=0, identity;q=1`` 当成接受压缩，客户端明确拒绝后
    仍收到无法解码的响应。空头、仅 identity、gzip q=0 都是不接受。
    """
    text = header.decode("latin-1") if isinstance(header, (bytes, bytearray)) else (header or "")
    gzip_q: float | None = None
    x_gzip_q: float | None = None
    wildcard_q: float | None = None
    for item in text.split(","):
        part = item.strip()
        if not part:
            continue
        token, _, params = part.partition(";")
        token = token.strip().lower()
        quality = 1.0
        for param in params.split(";"):
            name, sep, value = param.partition("=")
            if sep and name.strip().lower() == "q":
                try:
                    parsed = float(value.strip())
                except ValueError:
                    quality = 0.0
                else:
                    quality = parsed if (math.isfinite(parsed) and 0.0 <= parsed <= 1.0) else 0.0
        if token == "gzip":
            gzip_q = quality
        elif token == "x-gzip":
            x_gzip_q = quality
        elif token == "*":
            wildcard_q = quality
    if gzip_q is not None:
        return gzip_q > 0
    if x_gzip_q is not None:
        return x_gzip_q > 0
    return wildcard_q is not None and wildcard_q > 0


def _joined_header(headers: list[tuple[bytes, bytes]], target: bytes) -> bytes:
    """按 RFC 9110 §5.3 用 ``, `` 拼接同名请求头，避免多行 Accept-Encoding 互相覆盖。"""
    return b", ".join(value for key, value in headers if key.lower() == target)


class SafeGZipMiddleware:
    """按响应内容类型与状态决定是否 gzip；只有文本类、非分段响应会被压缩。"""

    def __init__(self, app, minimum_size: int = 1024, compress_level: int = 6):
        self.app = app
        self.minimum_size = minimum_size
        self.compress_level = compress_level

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") == "HEAD":
            await self.app(scope, receive, send)
            return
        raw_headers = list(scope.get("headers") or [])
        if not accepts_gzip(_joined_header(raw_headers, b"accept-encoding")):
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path") or "")
        accept = _joined_header(raw_headers, b"accept").lower()
        if path.endswith("/stream") or b"text/event-stream" in accept:
            await self.app(scope, receive, send)
            return
        responder = _GZipResponder(send, self.minimum_size, self.compress_level)
        await self.app(scope, receive, responder)


class _GZipResponder:
    """接管一次 HTTP 响应的 ASGI 消息流。

    mode 取值：pass（原样透传）、pending（等待首个正文字节以判断体积）、
    gzip（正在压缩）。一旦向客户端发出 response.start，mode 就不再变化。
    """

    def __init__(self, send, minimum_size: int, compress_level: int):
        self._send = send
        self._minimum = minimum_size
        self._level = compress_level
        self._start: dict | None = None
        self._mode = "pass"
        self._buffer = bytearray()
        self._zip: zlib.compressobj | None = None

    async def __call__(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "http.response.start":
            await self._on_start(message)
        elif kind == "http.response.body":
            await self._on_body(message)
        else:
            await self._send(message)

    async def _on_start(self, message: dict) -> None:
        self._start = message
        if not self._compressible_response(message):
            await self._send(message)
            return
        length = _content_length(message)
        if length is None:
            # 没有 Content-Length：先缓冲正文，够阈值再决定；此时不能先发 start。
            self._mode = "pending"
            return
        if length < self._minimum:
            await self._send(message)
            return
        await self._start_gzip(message)

    @staticmethod
    def _compressible_response(message: dict) -> bool:
        status = int(message.get("status") or 200)
        if status < 200 or status >= 300 or status in (204, 206):
            return False
        headers = {name.lower() for name, _ in message.get("headers") or []}
        if b"content-encoding" in headers or b"content-range" in headers:
            return False
        # 支持 Range 的资源（StaticFiles/FileResponse）必须保持单一表示：206 直接
        # 透传原始字节，压缩后再沿用原始强 ETag 会让续传拼接出错。
        if b"accept-ranges" in headers:
            return False
        return is_compressible_type(_content_type(message))

    async def _on_body(self, message: dict) -> None:
        body = message.get("body") or b""
        more = bool(message.get("more_body"))
        if self._mode == "pass":
            await self._send(message)
            return
        if self._mode == "pending":
            self._buffer.extend(body)
            if more and len(self._buffer) < self._minimum:
                return
            if not more and len(self._buffer) < self._minimum:
                # 收齐了也不到阈值：按原样发送，不压缩。
                assert self._start is not None
                await self._send(self._start)
                await self._send({"type": "http.response.body",
                                  "body": bytes(self._buffer), "more_body": False})
                self._mode = "pass"
                self._buffer.clear()
                return
            assert self._start is not None
            await self._start_gzip(self._start)
            body = bytes(self._buffer)
            self._buffer.clear()
        await self._emit_gzip(body, more)

    async def _start_gzip(self, message: dict) -> None:
        headers: list[tuple[bytes, bytes]] = []
        for name, value in message.get("headers") or []:
            lower = name.lower()
            if lower == b"content-length":
                continue
            if lower == b"etag":
                stripped = value.strip()
                if stripped and not stripped.startswith((b"W/", b"w/")):
                    # RFC 9110 §8.8.3.3：gzip 改变了字节表示，强 ETag 必须降级为弱校验器。
                    value = b"W/" + stripped
            headers.append((name, value))
        headers.append((b"content-encoding", b"gzip"))
        vary_index = next(
            (index for index, (name, _) in enumerate(headers) if name.lower() == b"vary"),
            None,
        )
        if vary_index is None:
            headers.append((b"vary", b"Accept-Encoding"))
        elif b"accept-encoding" not in headers[vary_index][1].lower():
            headers[vary_index] = (
                headers[vary_index][0],
                headers[vary_index][1] + b", Accept-Encoding",
            )
        self._zip = zlib.compressobj(self._level, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
        self._mode = "gzip"
        await self._send({**message, "headers": headers})

    async def _emit_gzip(self, body: bytes, more: bool) -> None:
        assert self._zip is not None
        out = self._zip.compress(body) if body else b""
        if more:
            if out:
                await self._send({"type": "http.response.body",
                                  "body": out, "more_body": True})
            return
        out += self._zip.flush()
        await self._send({"type": "http.response.body",
                          "body": out, "more_body": False})