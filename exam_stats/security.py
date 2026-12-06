"""비밀번호 해시 유틸. 저장은 'salt$hash' 형식(솔트 포함 SHA-256).

- 실행 비밀번호(부서장용), 총괄 비밀번호(장비점수 수정용)를 해시로만 저장.
- 관리자(마스터) 비밀번호는 소스에 평문 없이 해시로만 임베드(MASTER_PW_HASH, 설정 방법은 README).
- DB 접속 비밀번호는 config 에 평문 대신 난독화 토큰으로 넣을 수 있다(obf_*).
  주의: 난독화는 '메모장으로 못 읽게' 하는 수준이지 강력한 암호화가 아니다.
- 평문은 어디에도 저장하지 않는다.
"""
import base64
import hashlib
import os

# 관리자(마스터) 비밀번호 해시 — 관리자 탭 진입/비밀번호 설정용. 평문은 담지 않음.
MASTER_PW_HASH = "REPLACE_WITH_MASTER_PW_HASH"   # security.make_hash("비밀번호") 결과("salt$hash")

# DB 비밀번호 난독화용 임베드 키(난독화 목적, 강력 암호화 아님)
_OBF_KEY = b"REPLACE_WITH_OBF_KEY"


def _keystream(n, salt):
    out = b""
    i = 0
    while len(out) < n:
        out += hashlib.sha256(_OBF_KEY + salt + i.to_bytes(4, "big")).digest()
        i += 1
    return out[:n]


def obf_encrypt(plaintext: str) -> str:
    salt = os.urandom(8)
    data = plaintext.encode("utf-8")
    ks = _keystream(len(data), salt)
    enc = bytes(a ^ b for a, b in zip(data, ks))
    return base64.urlsafe_b64encode(salt + enc).decode()


def obf_decrypt(token: str) -> str:
    raw = base64.urlsafe_b64decode(token.encode())
    salt, enc = raw[:8], raw[8:]
    ks = _keystream(len(enc), salt)
    data = bytes(a ^ b for a, b in zip(enc, ks))
    return data.decode("utf-8")


def make_hash(password: str) -> str:
    salt = os.urandom(16).hex()
    h = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
    return f"{salt}${h}"


def verify(password: str, stored: str) -> bool:
    if not stored or "$" not in stored:
        return False
    salt, h = stored.split("$", 1)
    calc = hashlib.sha256((salt + (password or "")).encode("utf-8")).hexdigest()
    # 상수시간 비교
    return _consteq(calc, h)


def _consteq(a: str, b: str) -> bool:
    if len(a) != len(b):
        return False
    r = 0
    for x, y in zip(a, b):
        r |= ord(x) ^ ord(y)
    return r == 0
