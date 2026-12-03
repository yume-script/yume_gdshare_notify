# -*- coding: utf-8 -*-
"""yume_gdshare_notify 시험 - python3 -m unittest discover -s tests

BookOasis 코어 없이 돈다: plugins.metadata.base(베이스 클래스)·DB 게이트웨이·스캔 대기열은 가짜로,
중계 서버는 plugin_data_relay와 같은 규칙의 메모리 가짜로.
"""
import json
import os
import sys
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # 저장소 루트 = 플러그인 폴더

# ── 가짜 코어 ──
_base = types.ModuleType("plugins.metadata.base")


class BaseMetadataProvider:
    id = "base"

    def get_db_gateway(self, db_type):
        return FAKE_DB[db_type]

    def get_plugin_config(self, db_type, default=None):
        raw = FAKE_DB["general"].settings.get("PLUGIN_CONFIG_yume_gdshare_notify")
        return json.loads(raw) if raw else default

    def dispatch_webhook(self, event, payload=None, channels=None):
        WEBHOOKS.append((event, payload))

    def report_problem(self, code, **kw):
        PROBLEMS[code] = kw

    def resolve_problem(self, code, **kw):
        PROBLEMS.pop(code, None)


_base.BaseMetadataProvider = BaseMetadataProvider
sys.modules["plugins.metadata.base"] = _base

_queue_mod = types.ModuleType("services.scanner_queue")
_db_mod = types.ModuleType("database")
SCANS = []


class _Queue:
    def enqueue(self, task_type, **kw):
        SCANS.append((task_type, kw["db_type"], kw["library_id"]))
        return True


_queue_mod.scanner_queue = _Queue()
_db_mod.get_db_path = lambda db_type: "/db/%s" % db_type
sys.modules.setdefault("services", types.ModuleType("services"))
sys.modules["services.scanner_queue"] = _queue_mod
sys.modules["database"] = _db_mod


class FakeGateway:
    def __init__(self):
        self.settings, self.libraries = {}, []

    def get_setting(self, key, default=None):
        return self.settings.get(key, default)

    def set_setting(self, key, value):
        self.settings[key] = value

    def fetch_all(self, query, params=()):
        return list(self.libraries)


FAKE_DB, WEBHOOKS, PROBLEMS = {}, [], {}

# 저장소 루트를 BookOasis가 부르는 이름(plugins.metadata.yume_gdshare_notify)의 패키지로 불러온다
import importlib.util  # noqa: E402
for _name in ("plugins", "plugins.metadata"):
    if _name not in sys.modules:
        _pkg = types.ModuleType(_name)
        _pkg.__path__ = []
        sys.modules[_name] = _pkg
_spec = importlib.util.spec_from_file_location("plugins.metadata.yume_gdshare_notify", os.path.join(ROOT, "__init__.py"),
                                               submodule_search_locations=[ROOT])
_mod = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _mod
_spec.loader.exec_module(_mod)

from plugins.metadata.yume_gdshare_notify import gdsn  # noqa: E402
from plugins.metadata.yume_gdshare_notify.yume_gdshare_notify import YumeGdshareNotifyProvider  # noqa: E402


class FakeRelay:
    """plugin_data_relay와 같은 규칙: 승인된 plugin_id, verify가 토큰을 (다시) 등록, 모든 사용자의 기록을 읽음"""

    def __init__(self):
        self.users, self.rows, self.next_id, self.approved = {}, [], 1, True

    def handle(self, method, path, query, body):
        if not self.approved:
            return 403, {"success": False, "message": "관리자 승인 대기 중인 플러그인입니다."}
        auth = body if method != "GET" else query
        uid, tok = auth.get("user_id"), auth.get("secret_token")
        if path.endswith("/verify"):
            self.users[uid] = tok
            return 200, {"success": True, "message": "인증 및 등록이 완료되었습니다."}
        if self.users.get(uid) != tok:
            return 401, {"success": False, "message": "인증 실패"}
        if path.endswith("/records") and method == "POST":
            v = body["values"]
            old = next((r for r in self.rows if r["user_id"] == uid and body.get("unique_by")
                        and all(r.get(k) == v.get(k) for k in body["unique_by"])), None)
            if old:
                old.update(v)
                return 200, {"success": True, "record": dict(old)}
            rec = dict(v, id=self.next_id, user_id=uid)
            self.next_id += 1
            self.rows.append(rec)
            return 200, {"success": True, "record": dict(rec)}
        if path.endswith("/records") and method == "GET":
            rows = [r for r in self.rows if r.get(query["filter_field"]) == query["filter_value"]]
            return 200, {"success": True, "records": sorted(rows, key=lambda r: -r["id"])[:int(query["limit"])]}
        if method == "DELETE":
            rid = int(path.rsplit("/", 1)[1])
            self.rows = [r for r in self.rows if not (r["id"] == rid and r["user_id"] == uid)]
            return 200, {"success": True}
        return 404, {"success": False}

    def opener(self, req, timeout=None):
        from urllib.parse import urlparse, parse_qsl
        import io
        import urllib.error
        u = urlparse(req.full_url)
        body = json.loads(req.data.decode()) if req.data else {}
        status, res = self.handle(req.get_method(), u.path, dict(parse_qsl(u.query)), body)
        raw = json.dumps(res).encode()
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "x", {}, io.BytesIO(raw))
        return _Resp(raw, status)


class _Resp:
    def __init__(self, raw, status):
        self.raw, self.status = raw, status

    def read(self, n=-1):
        return self.raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


LINK = "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz012345?usp=sharing"
FID = "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"


class GdsnTest(unittest.TestCase):
    def test_folder_id_and_library_paths(self):
        self.assertEqual(gdsn.folder_id(LINK), FID)
        self.assertEqual(gdsn.folder_id("https://drive.google.com/drive/u/0/folders/%s" % FID), FID)
        self.assertEqual(gdsn.folder_id("https://drive.google.com/open?id=%s" % FID), FID)
        self.assertEqual(gdsn.folder_id(FID), FID)
        self.assertIsNone(gdsn.folder_id("/mnt/books"))
        self.assertEqual(gdsn.library_folder_ids("/mnt/books\n%s\n%s" % (LINK, LINK)), [FID])

    def test_share_key_hides_link(self):
        key = gdsn.share_key(FID)
        self.assertNotIn(FID, key)
        self.assertEqual(len(key), 40)
        rec = gdsn.make_record(FID, gdsn.KIND_EVENT, gdsn.event_payload("내 책장", 3, ["가", "나"], ts=100))
        self.assertNotIn(FID, json.dumps(rec))                 # 링크·폴더 ID는 중계 서버에 안 올라간다

    def test_signature(self):
        rec = dict(gdsn.make_record(FID, gdsn.KIND_EVENT, gdsn.event_payload("책장", 2, ["가"], ts=100)), user_id="u1")
        self.assertEqual(gdsn.verify(FID, rec)["count"], 2)
        self.assertIsNone(gdsn.verify("1OtherFolderIdXXXXXXXXXXXXXXXX", rec))   # 다른 폴더
        self.assertNotIn("책장", rec["payload"])                 # 내용은 암호화되어 링크를 모르면 못 읽는다
        self.assertTrue(rec["payload"].startswith("e1:"))
        flipped = rec["payload"][:-4] + ("AAAA" if not rec["payload"].endswith("AAAA") else "BBBB")
        self.assertIsNone(gdsn.verify(FID, dict(rec, payload=flipped)))   # 내용을 바꾸면 서명이 안 맞음
        self.assertEqual(gdsn.unseal(FID, gdsn.seal(FID, "가나 abc")), "가나 abc")
        self.assertNotEqual(gdsn.seal(FID, "x"), gdsn.seal(FID, "x"))     # 매번 다른 nonce
        self.assertIsNone(gdsn.verify(FID, dict(rec, kind=gdsn.KIND_SUB)))

    def test_newest_event_filters(self):
        now = 10_000

        def ev(uid, ts, fid=FID):
            return dict(gdsn.make_record(fid, gdsn.KIND_EVENT, gdsn.event_payload("x", 1, [], ts=ts)), user_id=uid)
        recs = [dict(ev("me", 9000), id=5), dict(ev("a", 5000), id=1), dict(ev("b", 8000), id=2),
                dict(ev("c", now + 99999), id=6), dict(ev("d", 9500), sig="0" * 64, id=7)]
        p, rec = gdsn.newest_event(FID, recs, me="me", now=now)
        self.assertEqual((p["ts"], rec["user_id"]), (8000, "b"))     # 내 것·먼 미래·서명 틀린 것 제외
        self.assertEqual(gdsn.newest_event(FID, recs, me="me", after_id=2, now=now), (None, None))  # 이미 본 번호
        # 예전 소식을 새 기록으로 다시 올려도(재전송) 받은 소식보다 오래된 시각이면 무시
        replay = dict(recs[2], id=9, user_id="evil")
        self.assertEqual(gdsn.newest_event(FID, recs + [replay], me="me", after_id=7, after_ts=8001, now=now),
                         (None, None))
        same = dict(recs[2], id=10, user_id="evil")                 # 마지막에 받은 것과 똑같은 소식
        self.assertEqual(gdsn.newest_event(FID, [same], after_id=7, after_ts=8000, last_sig=recs[2]["sig"], now=now),
                         (None, None))
        self.assertEqual(gdsn.max_record_id(recs), 7)

    def test_parse_share_slot(self):
        self.assertEqual(gdsn.parse_share_slot("", ""), (None, None))
        self.assertEqual(gdsn.parse_share_slot(" 12 ", LINK)[0]["library"], 12)
        share, _ = gdsn.parse_share_slot("성인: 3", LINK)
        self.assertEqual((share["db_type"], share["library"]), ("adult", 3))
        self.assertEqual(gdsn.parse_share_slot("adult:웹툰", LINK)[0]["library"], "웹툰")
        self.assertIsNotNone(gdsn.parse_share_slot("12", "")[1])
        self.assertIsNotNone(gdsn.parse_share_slot("12", "/mnt/x")[1])
        self.assertIsNotNone(gdsn.parse_share_slot("", LINK)[1])

    def test_parse_shares(self):
        shares, errors = gdsn.parse_shares("12|%s ; adult:7|%s ; 3|/mnt/x ; nope" % (LINK, LINK))
        self.assertEqual([(s["db_type"], s["library_id"]) for s in shares], [("general", 12), ("adult", 7)])
        self.assertEqual(len(errors), 2)

    def test_relay_url_must_be_https(self):
        with self.assertRaises(gdsn.RelayError):
            gdsn.Relay("http://example.com", "u", "t")


class PluginFlowTest(unittest.TestCase):
    """올리는 서재 A -> 중계 서버 -> 받는 서재 B 스캔"""

    def setUp(self):
        self.relay = FakeRelay()
        relay = self.relay
        orig = gdsn.Relay.__init__

        def init(this, base_url, user_id, token, opener=None):
            orig(this, base_url, user_id, token, opener=relay.opener)
        self._orig_init = orig
        gdsn.Relay.__init__ = init
        SCANS.clear()
        WEBHOOKS.clear()
        PROBLEMS.clear()
        self.a_db = {"general": FakeGateway(), "adult": FakeGateway()}
        self.b_db = {"general": FakeGateway(), "adult": FakeGateway()}
        self.a_db["general"].settings["PLUGIN_CONFIG_yume_gdshare_notify"] = json.dumps(
            {"PUBLISH_ENABLED": True, "SHARE_1_LIBRARY": "12", "SHARE_1_LINK": LINK, "SUBSCRIBE_ENABLED": False})
        self.a_db["general"].libraries = [{"id": 12, "name": "내 웹소설", "physical_path": "/mnt/novel"}]
        self.b_db["general"].settings["PLUGIN_CONFIG_yume_gdshare_notify"] = json.dumps(
            {"SUBSCRIBE_ENABLED": True, "MIN_SCAN_GAP_MINUTES": 30, "WEBHOOK_NOTIFY": True})
        self.b_db["general"].libraries = [{"id": 5, "name": "친구 서재", "physical_path": LINK},
                                          {"id": 6, "name": "로컬", "physical_path": "/mnt/books"}]
        self.a, self.b = YumeGdshareNotifyProvider(), YumeGdshareNotifyProvider()
        self._use("a")
        self.a._relay().verify()
        self._use("b")
        self.b._relay().verify()

    def tearDown(self):
        gdsn.Relay.__init__ = self._orig_init

    def _use(self, who):
        FAKE_DB.clear()
        FAKE_DB.update(self.a_db if who == "a" else self.b_db)

    def _scan_detected(self, count=2, lib=12, db="general"):
        self._use("a")
        return self.a.on_scan_new_books_detected(db, {"db_type": db, "library_id": lib, "library_name": "내 책장",
                                                      "new_books_count": count, "sample_titles": ["새책1", "새책2"]})

    def test_end_to_end(self):
        self._use("b")
        t0 = time.time()
        first = self.b.poll_once(now=t0)
        self.assertEqual((first["checked"], first["found"], SCANS), (1, 0, []))   # 처음엔 기준점만
        res = self._scan_detected()
        self.assertEqual(res["sent"], 1)
        self.assertEqual(self._scan_detected(lib=99)["skipped"], True)              # 공유가 아닌 라이브러리
        self._use("b")
        got = self.b.poll_once(now=t0 + 60)
        self.assertEqual((got["found"], got["scanned"]), (1, 1))
        self.assertEqual(SCANS, [("library_scan", "general", 5)])                   # 로컬 라이브러리(6)는 아님
        self.assertEqual(WEBHOOKS[0][0], "received")
        self.assertEqual(self.b.overview()["received_log"][0]["count"], 2)
        # 같은 소식은 다시 스캔하지 않는다
        self.assertEqual(self.b.poll_once(now=t0 + 120)["found"], 0)
        # 새 소식이 와도 최소 간격 안이면 미뤘다가, 간격이 지나면 스캔
        self._scan_detected(count=1)
        self._use("b")
        late = self.b.poll_once(now=time.time() + 60)
        self.assertEqual((late["found"], late["scanned"]), (1, 0))
        self.assertEqual(self.b.poll_once(now=time.time() + 31 * 60)["scanned"], 1)
        self.assertEqual(len(SCANS), 2)
        # 받는 서재는 '받고 있음'을 남기고, 올리는 쪽은 받는 서재 수를 본다
        self.assertEqual(len([r for r in self.relay.rows if r["kind"] == gdsn.KIND_SUB]), 1)
        self.assertEqual(gdsn.subscriber_count(FID, self.relay.rows, me="x"), 1)
        self._use("a")
        YumeGdshareNotifyProvider._is_admin = staticmethod(lambda: True)
        try:
            self.assertEqual(self.a.run_context_menu_action("general", "overview", {})["shares"][0]["subscribers"], 1)
        finally:
            YumeGdshareNotifyProvider._is_admin = staticmethod(lambda: False)

    def test_forged_event_ignored(self):
        self._use("b")
        t0 = time.time()
        self.b.poll_once(now=t0)
        # 링크를 모르는 사람이 share_key만 알고 올린 가짜 소식
        self.relay.users["evil"] = "t"
        bad = gdsn.make_record("1WrongFolderIdXXXXXXXXXXXXXXX", gdsn.KIND_EVENT, gdsn.event_payload("x", 1, []))
        bad["share_key"] = gdsn.share_key(FID)
        self.relay.rows.append(dict(bad, id=999, user_id="evil"))
        self.assertEqual(self.b.poll_once(now=t0 + 60)["found"], 0)
        self.assertEqual(SCANS, [])

    def test_own_events_trimmed_and_reverify(self):
        for _ in range(gdsn_keep() + 3):
            self._scan_detected()
        mine = [r for r in self.relay.rows if r["kind"] == gdsn.KIND_EVENT]
        self.assertEqual(len(mine), gdsn_keep())                    # 오래된 내 소식은 지운다
        self.relay.users.clear()                                    # 중계 서버가 계정을 잃음 -> 다시 등록 후 성공
        self.assertEqual(self._scan_detected()["sent"], 1)

    def test_pending_relay_reports_problem(self):
        self.relay.approved = False
        self._use("b")
        res = self.b.poll_once()
        self.assertTrue(res["errors"])
        self.assertIn("relay_unreachable", PROBLEMS)
        self.assertEqual(self._scan_detected()["sent"], 0)          # 승인 전에는 올리기도 실패 (스캔은 막지 않음)
        self.assertIn("publish_failed", PROBLEMS)

    def test_share_slots(self):
        self._use("a")
        other = "https://drive.google.com/drive/folders/1BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
        self.a_db["general"].libraries.append({"id": 13, "name": "같은이름", "physical_path": "/a"})
        self.a_db["general"].libraries.append({"id": 14, "name": "같은이름", "physical_path": "/b"})
        self.a_db["adult"].libraries = [{"id": 3, "name": "성인 서재", "physical_path": "/c"}]
        self.a_db["general"].settings["PLUGIN_CONFIG_yume_gdshare_notify"] = json.dumps({
            "PUBLISH_ENABLED": True,
            "SHARE_1_LIBRARY": "내 웹소설", "SHARE_1_LINK": LINK,      # 이름 -> 12
            "SHARE_2_LIBRARY": "성인:3", "SHARE_2_LINK": other,
            "SHARE_3_LIBRARY": "같은이름", "SHARE_3_LINK": other,      # 이름이 둘 -> 오류
            "SHARE_4_LIBRARY": "없는 서재", "SHARE_4_LINK": other,     # 없음 -> 오류
            "SHARE_10_LIBRARY": "9",                                   # 링크 없음 -> 오류
            "SHARES": "20|%s" % other})                                # 예전 형식도 같이
        cfg = self.a._cfg()
        self.assertEqual([(s["db_type"], s["library_id"], s["line"]) for s in cfg["shares"]],
                         [("general", 12, "공유 1"), ("adult", 3, "공유 2"), ("general", 20, "20|%s" % other)])
        self.assertEqual(len(cfg["share_errors"]), 3)
        self.assertTrue(all(e.startswith("공유 ") for e in cfg["share_errors"]))
        res = self.a.on_scan_new_books_detected("adult", {"library_id": 3, "db_type": "adult",
                                                          "library_name": "성인 서재", "new_books_count": 1})
        self.assertEqual(res.get("sent"), 1)

    def test_actions_need_admin(self):
        self._use("b")
        self.assertFalse(self.b.run_context_menu_action("general", "overview", {})["success"])
        YumeGdshareNotifyProvider._is_admin = staticmethod(lambda: True)
        try:
            ov = self.b.run_context_menu_action("general", "overview", {})
            self.assertTrue(ov["success"])
            self.assertEqual(ov["subscriptions"][0]["libraries"][0]["id"], 5)
            self.assertTrue(self.b.run_context_menu_action("general", "verify", {})["success"])
        finally:
            YumeGdshareNotifyProvider._is_admin = staticmethod(lambda: False)


def gdsn_keep():
    from plugins.metadata.yume_gdshare_notify import yume_gdshare_notify as m
    return m.KEEP_OWN_EVENTS


if __name__ == "__main__":
    unittest.main()
