# 服务端短时读取本机 Supabase 私有桶，只接受已按组织检查过的随机对象键。
# 禁止列目录、重定向和代理；签名只在本次调用中使用，不记录地址或响应内容。
import json
import re
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.workflow import Actor, check_object

BUCKET = "bid-private"
SIGN_SECONDS = 300
TIMEOUT = 5
MAX_DOCUMENT = 50 * 1024 * 1024
MAX_REPLY = 16384
TOKEN = re.compile(r"token=[a-zA-Z0-9_.-]+")


class _Signed(BaseModel):
    signed_url: str = Field(alias="signedURL", max_length=MAX_REPLY)


class SupabaseStorage:
    def __init__(self, endpoint: str, token: str) -> None:
        self._url = endpoint.rstrip("/")
        self._token = token

    def _connection(self) -> tuple[HTTPConnection, str]:
        address = urlsplit(self._url)
        if (
            address.hostname not in {"127.0.0.1", "::1", "localhost"}
            or address.scheme not in {"http", "https"}
            or address.username is not None
            or address.path not in {"", "/storage/v1"}
            or address.query
            or address.fragment
            or address.port == 0
        ):
            raise BusinessError(Code.OFFLINE)
        transport = HTTPSConnection if address.scheme == "https" else HTTPConnection
        return transport(address.hostname, address.port, timeout=TIMEOUT), address.path

    def _request(self, target: str, *, sign: bool) -> bytes:
        connection, prefix = self._connection()
        limit = MAX_REPLY if sign else MAX_DOCUMENT
        try:
            if sign:
                headers = {
                    "Authorization": "Bearer " + self._token,
                    "Content-Type": "application/json",
                }
                body = json.dumps({"expiresIn": SIGN_SECONDS}).encode()
                connection.request("POST", prefix + target, body, headers)
            else:
                connection.request("GET", prefix + target)
            response = connection.getresponse()
            if response.status in {400, 401, 403, 404}:
                raise BusinessError(Code.DENIED)
            if response.status != 200:
                raise BusinessError(Code.OFFLINE)
            data = response.read(limit + 1)
            if not data or len(data) > limit or response.length:
                raise BusinessError(Code.OFFLINE)
            return data
        finally:
            connection.close()

    def read(self, actor: Actor, org: int, key: str) -> bytes:
        """按成员和组织键读取受限对象，返回内部字节。越权抛 DENIED，依赖异常抛 OFFLINE。"""
        check_object(actor, org, key)
        if not self._token:
            raise BusinessError(Code.OFFLINE)
        target = f"/object/sign/{BUCKET}/{key}"
        try:
            payload = self._request(target, sign=True)
            signed = _Signed.model_validate_json(payload).signed_url
            path, _, query = signed.partition("?")
            if path != target or not TOKEN.fullmatch(query):
                raise BusinessError(Code.OFFLINE)
            return self._request(signed, sign=False)
        except (HTTPException, OSError, ValueError):
            raise BusinessError(Code.OFFLINE) from None

    def _write(self, method: str, key: str, content: bytes | None, mime: str | None) -> None:
        if not self._token:
            raise BusinessError(Code.OFFLINE)
        connection, prefix = self._connection()
        try:
            headers = {"Authorization": "Bearer " + self._token}
            if mime is not None:
                headers["Content-Type"] = mime
            connection.request(method, f"{prefix}/object/{BUCKET}/{key}", content, headers)
            response = connection.getresponse()
            if response.status not in {200, 201, 204}:
                raise BusinessError(Code.OFFLINE)
        finally:
            connection.close()

    def put(self, actor: Actor, key: str, content: bytes, mime: str) -> None:
        """向本组织随机键写入已校验文件，禁止覆盖。越权抛 DENIED，写入异常抛 OFFLINE。"""
        check_object(actor, actor.org, key)
        try:
            self._write("POST", key, content, mime)
        except (HTTPException, OSError, ValueError):
            raise BusinessError(Code.OFFLINE) from None

    def discard(self, actor: Actor, key: str) -> None:
        """仅清理未入库的本次随机对象，无返回。越权或存储异常抛业务异常。"""
        check_object(actor, actor.org, key)
        try:
            self._write("DELETE", key, None, None)
        except (HTTPException, OSError, ValueError):
            raise BusinessError(Code.OFFLINE) from None
