# -*- coding: utf-8 -*-
"""yume_gdshare_notify 순수 로직 - BookOasis 코어 없이 시험할 수 있게 따로 둔다.

- 공유 링크 -> 폴더 ID -> share_key(중계 서버에 올리는 값) / 서명 키(올리지 않는 값)
  링크 원문은 중계 서버에 올리지 않는다. 중계 서버 기록은 이 플러그인을 쓰는 누구나 읽을 수 있어서,
  링크를 아는 사람만 share_key를 계산해 같은 공유를 찾을 수 있게 해시로 올린다.
- 내용 암호화: 중계 서버는 필터 없이도 모든 기록을 읽게 해 준다 - 그래서 소식 내용(라이브러리 이름·책 제목)은
  폴더 ID에서 나온 키로 암호화해 올린다 (표준 라이브러리만: HMAC-SHA256 카운터 모드 스트림 + 아래 서명).
- 서명: 중계 서버의 사용자 인증은 믿을 수 없다(/verify가 기존 사용자의 토큰을 바꿔 준다) - 그래서 소식마다
  폴더 ID에서 나온 키로 HMAC 서명을 붙인다. 링크를 모르는 사람은 진짜처럼 보이는 소식을 만들 수 없다.
- 중계 서버(plugin_data_relay) REST 클라이언트
"""
import base64
import hashlib
import os
import hmac
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

PLUGIN_ID = "yume_gdshare_notify"
DEFAULT_RELAY_URL = "https://bo-plugin-relay.fly.dev"
PROTOCOL = 1
KIND_EVENT = "event"      # 새 책이 올라왔다는 소식 (올리는 사람)
KIND_SUB = "sub"          # 이 공유를 받고 있다는 표시 (구독자, 하루 한 번 갱신)
MAX_TITLES = 10
MAX_TITLE_LEN = 80
MAX_NAME_LEN = 60
FUTURE_SKEW = 3600        # 이보다 먼 미래 시각의 소식은 믿지 않는다 (시계 차이 허용)
HTTP_TIMEOUT = 15

_FOLDER_RE = re.compile(r"folders/([A-Za-z0-9_-]{10,})")
_ID_PARAM_RE = re.compile(r"[?&]id=([A-Za-z0-9_-]{10,})")
_BARE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,}$")


# ── 공유 링크 ──
def folder_id(text):
    """구글 드라이브 공유 링크(또는 폴더 ID) -> 폴더 ID. 코어 utils.drive_helper.extract_gdrive_folder_id와 같은 규칙에
    ?id= 형식을 더했다. 아니면 None"""
    raw = str(text or "").strip()
    if not raw:
        return None
    m = _FOLDER_RE.search(raw)
    if m:
        return m.group(1)
    if "drive.google.com" in raw:
        m = _ID_PARAM_RE.search(raw)
        return m.group(1) if m else None
    return raw if _BARE_ID_RE.match(raw) else None


def library_folder_ids(physical_path):
    """라이브러리 경로(여러 줄)에서 구글 드라이브 공유 링크의 폴더 ID들. 로컬 경로 줄은 건너뛴다"""
    out = []
    for line in str(physical_path or "").replace("\r", "").split("\n"):
        line = line.strip()
        if "drive.google.com" not in line:
            continue
        fid = folder_id(line)
        if fid and fid not in out:
            out.append(fid)
    return out


def share_key(fid):
    """중계 서버에 올려 같은 공유를 찾는 값 (폴더 ID에서 거꾸로 알아낼 수 없음)"""
    return hashlib.sha256(("gdsn-share:" + fid).encode("utf-8")).hexdigest()[:40]


def _sign_key(fid):
    return hashlib.sha256(("gdsn-sign:" + fid).encode("utf-8")).digest()


def sign(fid, key, kind, payload_text):
    msg = "\n".join((str(PROTOCOL), key, kind, payload_text)).encode("utf-8")
    return hmac.new(_sign_key(fid), msg, hashlib.sha256).hexdigest()


def _enc_key(fid):
    return hashlib.sha256(("gdsn-enc:" + fid).encode("utf-8")).digest()


def _keystream(fid, nonce, n):
    key, out, i = _enc_key(fid), b"", 0
    while len(out) < n:
        out += hmac.new(key, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest()
        i += 1
    return out[:n]


def seal(fid, text):
    """평문 -> 'e1:' + base64(nonce 16바이트 + 암호문). 서명은 이 결과 위에 붙는다 (암호화한 뒤 서명)"""
    nonce = os.urandom(16)
    data = text.encode("utf-8")
    ct = bytes(a ^ b for a, b in zip(data, _keystream(fid, nonce, len(data))))
    return "e1:" + base64.b64encode(nonce + ct).decode("ascii")


def unseal(fid, sealed):
    if not isinstance(sealed, str) or not sealed.startswith("e1:"):
        return None
    try:
        raw = base64.b64decode(sealed[3:], validate=True)
    except (ValueError, TypeError):
        return None
    if len(raw) < 17:
        return None
    nonce, ct = raw[:16], raw[16:]
    try:
        return bytes(a ^ b for a, b in zip(ct, _keystream(fid, nonce, len(ct)))).decode("utf-8")
    except UnicodeDecodeError:
        return None


def verify(fid, record):
    """중계 서버 기록 하나가 이 공유(폴더 ID)를 아는 사람이 만든 것인지. 맞으면 payload(dict), 아니면 None"""
    try:
        key, kind, text, sig = record["share_key"], record["kind"], record["payload"], record["sig"]
    except (KeyError, TypeError):
        return None
    if not (isinstance(text, str) and isinstance(sig, str)) or key != share_key(fid):
        return None
    if not hmac.compare_digest(sign(fid, key, kind, text), sig):
        return None
    plain = unseal(fid, text)
    if plain is None:
        return None
    try:
        payload = json.loads(plain)
    except ValueError:
        return None
    if not isinstance(payload, dict) or payload.get("v") != PROTOCOL:
        return None
    try:
        payload["ts"] = int(payload.get("ts") or 0)
    except (TypeError, ValueError):
        return None
    return payload


def make_record(fid, kind, payload):
    """중계 서버에 올릴 values (share_key·kind·payload·sig)"""
    body = dict(payload, v=PROTOCOL)
    body.setdefault("ts", int(time.time()))
    text = seal(fid, json.dumps(body, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    key = share_key(fid)
    return {"share_key": key, "kind": kind, "payload": text, "sig": sign(fid, key, kind, text)}


def event_payload(library_name, count, titles, ts=None):
    titles = [str(t or "").strip()[:MAX_TITLE_LEN] for t in (titles or []) if str(t or "").strip()][:MAX_TITLES]
    try:
        count = max(0, int(count or 0))
    except (TypeError, ValueError):
        count = len(titles)
    return {"name": str(library_name or "").strip()[:MAX_NAME_LEN], "count": count, "titles": titles,
            "ts": int(ts if ts is not None else time.time())}


def newest_event(fid, records, *, me="", after_id=0, after_ts=0, last_sig="", now=None):
    """기록들 중 믿을 수 있는 가장 새 소식. 기준은 중계 서버가 매기는 기록 번호(after_id 이후) - 시계가 다른
    서재끼리도 놓치지 않게. 소식 시각(ts)은 이미 받은 소식보다 오래되지 않은 것(after_ts 이상)만, 마지막에 받은
    소식과 똑같은 것(last_sig)은 빼서, 예전 소식을 다시 올리는(재전송) 것을 막는다 (같은 초에 난 두 소식은 받는다). 내가 올린 것·서명이 틀린 것·먼 미래 것은 뺀다.
    반환: (payload, record) 또는 (None, None)"""
    now = time.time() if now is None else now
    best, best_rec = None, None
    for rec in records or []:
        if not isinstance(rec, dict) or rec.get("kind") != KIND_EVENT or (me and rec.get("user_id") == me):
            continue
        try:
            rid = int(rec.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if rid <= after_id:
            continue
        p = verify(fid, rec)
        if not p or p["ts"] < after_ts or p["ts"] > now + FUTURE_SKEW or (last_sig and rec.get("sig") == last_sig):
            continue
        if best is None or rid > int(best_rec["id"]):
            best, best_rec = p, rec
    return best, best_rec


def max_record_id(records):
    ids = []
    for rec in records or []:
        try:
            ids.append(int(rec.get("id") or 0))
        except (TypeError, ValueError, AttributeError):
            pass
    return max(ids) if ids else 0


def subscriber_count(fid, records, *, me="", days=7, now=None):
    """최근 days일 안에 '받고 있음'을 남긴 서로 다른 사용자 수 (서명이 맞는 것만)"""
    now = time.time() if now is None else now
    users = set()
    for rec in records or []:
        if not isinstance(rec, dict) or rec.get("kind") != KIND_SUB or rec.get("user_id") == me:
            continue
        p = verify(fid, rec)
        if p and now - days * 86400 <= p["ts"] <= now + FUTURE_SKEW:
            users.add(rec.get("user_id"))
    return len(users)


def parse_shares(raw):
    """설정 SHARES: '라이브러리ID|공유링크' 또는 'adult:라이브러리ID|공유링크'를 ; 나 줄바꿈으로 여러 개.
    반환: [{"db_type", "library_id", "folder_id", "line"}] (틀린 줄은 errors로)"""
    shares, errors = [], []
    for line in re.split(r"[\n;]", str(raw or "").replace("\r", "")):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        left, sep, link = line.partition("|")
        db_type, _, lib = left.strip().rpartition(":")
        db_type = (db_type or "general").strip().lower()
        fid = folder_id(link) if sep else None
        if db_type not in ("general", "adult") or not lib.strip().isdigit() or not fid:
            errors.append(line[:120])
            continue
        shares.append({"db_type": db_type, "library_id": int(lib), "folder_id": fid, "line": line})
    return shares, errors


ADULT_PREFIXES = ("adult:", "성인:")


def parse_share_slot(library, link):
    """설정의 '공유 N' 칸 한 쌍. library: 라이브러리 ID 또는 이름 (성인 서재는 앞에 'adult:' 또는 '성인:').
    반환: (None, None) 둘 다 비었음 / (None, 오류문) / ({"db_type", "library", "folder_id"}, None)
    library는 숫자면 int, 아니면 이름 문자열 (이름은 플러그인이 DB에서 찾는다)."""
    lib = str(library or "").strip()
    link = str(link or "").strip()
    if not lib and not link:
        return None, None
    db_type = "general"
    for prefix in ADULT_PREFIXES:
        if lib.lower().startswith(prefix):
            db_type, lib = "adult", lib[len(prefix):].strip()
            break
    if not lib:
        return None, "라이브러리를 적으세요"
    fid = folder_id(link)
    if not fid:
        return None, "구글 드라이브 폴더 공유 링크가 아닙니다" if link else "공유 링크를 적으세요"
    return {"db_type": db_type, "library": int(lib) if lib.isdigit() else lib, "folder_id": fid}, None


# ── 중계 서버 ──
class RelayError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class Relay:
    """plugin_data_relay 클라이언트 (urllib만 써서 추가 패키지가 필요 없다)"""

    def __init__(self, base_url, user_id, token, opener=None):
        self.base = str(base_url or DEFAULT_RELAY_URL).rstrip("/")
        if not self.base.startswith("https://") and not self.base.startswith("http://127.0.0.1") \
                and not self.base.startswith("http://localhost"):
            raise RelayError("중계 서버 주소는 https:// 로 시작해야 합니다.")
        self.user_id, self.token = user_id, token
        self._open = opener or urllib.request.urlopen

    def _url(self, path, query=None):
        url = "%s/api/%s%s" % (self.base, PLUGIN_ID, path)
        return url + ("?" + urllib.parse.urlencode(query) if query else "")

    def _call(self, method, url, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", "Accept": "application/json",
                                              "User-Agent": "BookOasis-%s/1" % PLUGIN_ID})
        try:
            with self._open(req, timeout=HTTP_TIMEOUT) as r:
                status, raw = r.status, r.read(2 * 1024 * 1024)
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read(64 * 1024) if hasattr(e, "read") else b""
        except Exception as e:  # noqa: BLE001 - 연결 실패·시간 초과
            raise RelayError("중계 서버에 연결하지 못했습니다: %s" % e) from None
        try:
            res = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            res = {}
        if status >= 400 or not res.get("success"):
            raise RelayError(res.get("message") or "중계 서버 응답 HTTP %s" % status, status)
        return res

    def _auth(self):
        return {"user_id": self.user_id, "secret_token": self.token}

    def verify(self):
        return self._call("POST", self._url("/verify"), self._auth())

    def _with_reverify(self, fn):
        """401이면 한 번 다시 등록(/verify)하고 다시 한다 - 중계 서버가 토큰을 잃었거나 바뀌었을 때"""
        try:
            return fn()
        except RelayError as e:
            if e.status != 401:
                raise
            self.verify()
            return fn()

    def add(self, values, unique_by=None):
        body = dict(self._auth(), values=values)
        if unique_by:
            body["unique_by"] = list(unique_by)
        return self._with_reverify(lambda: self._call("POST", self._url("/records"), body))["record"]

    def records(self, key, limit=30):
        q = dict(self._auth(), filter_field="share_key", filter_value=key, order_by="id", order_dir="desc",
                 limit=str(limit))
        return self._with_reverify(lambda: self._call("GET", self._url("/records", q)))["records"]

    def delete(self, record_id):
        return self._with_reverify(lambda: self._call("DELETE", self._url("/records/%d" % int(record_id)),
                                                      self._auth()))
