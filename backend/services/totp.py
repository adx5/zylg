"""TOTP 双因子（RFC 6238）实现，零第三方依赖

用于管理端（超管 / 财务 / 属地监管）登录二次校验。
"""
import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from urllib.parse import quote

STEP = 30
DIGITS = 6
ISSUER = os.environ.get("OTP_ISSUER", "众业领工")


def generate_secret(length: int = 20) -> str:
    return base64.b32encode(secrets.token_bytes(length)).decode("ascii")


def _hotp(key: bytes, counter: int) -> str:
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10 ** DIGITS)).zfill(DIGITS)


def totp_now(secret: str, at: float | None = None) -> str:
    key = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
    counter = int((at or time.time()) // STEP)
    return _hotp(key, counter)


def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    """允许前后各 1 个时间窗，容忍时钟漂移"""
    if not secret or not code or not code.isdigit() or len(code) != DIGITS:
        return False
    key = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
    counter = int(time.time() // STEP)
    for offset in range(-window, window + 1):
        if hmac.compare_digest(_hotp(key, counter + offset), code):
            return True
    return False


def provisioning_uri(secret: str, account: str) -> str:
    label = quote(f"{ISSUER}:{account}")
    return (
        f"otpauth://totp/{label}?secret={secret}"
        f"&issuer={quote(ISSUER)}&algorithm=SHA1&digits={DIGITS}&period={STEP}"
    )
