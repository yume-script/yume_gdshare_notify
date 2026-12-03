# -*- coding: utf-8 -*-
"""
yume_gdshare_notify - 구글 드라이브 공유 링크 새 책 알림·자동 스캔 (BookOasis 플러그인)

하는 일
- 올리는 사람: 내 라이브러리(설정의 '공유 N' 칸에 라이브러리와 공유 링크를 짝지어 적은 것)에서 스캔이 새 책을 찾으면
  (on_scan_new_books_detected) 중계 서버(plugin_data_relay)에 "새 책 N권" 소식을 올린다.
- 받는 사람: 내 서재의 '구글 드라이브 공유 링크' 라이브러리를 모아, 몇 분마다 중계 서버에서 그 링크의 새 소식을
  찾고, 있으면 그 라이브러리를 스캔 대기열에 넣는다. 스캔이 공유 폴더를 다시 읽어 새 책을 등록하고,
  코어 알림센터에 "새 책 N권"이 뜬다 (웹훅을 켜면 텔레그램·디스코드 등으로도).
  따로 구독 신청할 필요 없이, 그 공유 링크로 라이브러리를 만들어 둔 것이 곧 구독이다.

보안
- 중계 서버에는 링크 원문이 아니라 폴더 ID의 해시(share_key)만 올린다 (gdsn.py).
- 소식마다 폴더 ID에서 나온 키로 서명한다 - 중계 서버의 사용자 인증은 믿지 않는다(토큰을 다시 등록하면 바뀜).
- 링크를 아는 구독자가 가짜 소식을 올려도 생기는 일은 스캔 한 번뿐이고, 라이브러리마다 최소 간격을 둔다.

주의(코어 내부 사용)
- 스캔 등록은 rss_epub_news 샘플처럼 services.scanner_queue를 직접 부른다(공식 계약이 아님 - 코어가 바뀌면
  영향받을 수 있다). 실패하면 관리자 알림 문제 카드로 알린다.
"""
import json
import os
import secrets
import tempfile
import threading
import time
from datetime import datetime

try:
    from flask import session
except Exception:  # pragma: no cover - 시험 환경
    session = None

from plugins.metadata.base import BaseMetadataProvider

from . import gdsn

IDENTITY_KEY = "PLUGIN_yume_gdshare_notify_IDENTITY"   # 중계 서버 계정 (처음 쓸 때 자동으로 만든다)
STATE_KEY = "PLUGIN_yume_gdshare_notify_STATE"         # 받는 쪽 상태 (웹 프로세스의 확인 스레드만 쓴다)
PUBLOG_KEY = "PLUGIN_yume_gdshare_notify_PUBLOG"       # 올린 기록 (스캐너 프로세스의 훅이 쓴다)
DB_TYPES = ("general", "adult")
LOG_KEEP = 40
KEEP_OWN_EVENTS = 5        # 공유마다 중계 서버에 남겨 둘 내 소식 수 (오래된 것은 지운다)
SUB_REFRESH_SEC = 86400    # '받고 있음' 표시를 다시 남기는 간격
LOOP_TICK = 30
SHARE_SLOTS = 10         # 설정 화면의 '공유 N' 칸 수 (config_schema의 SHARE_N_* 칸과 맞출 것)


def _now_text(ts=None):
    return datetime.fromtimestamp(ts or time.time()).strftime("%Y-%m-%d %H:%M")


class YumeGdshareNotifyProvider(BaseMetadataProvider):
    id = "yume_gdshare_notify"   # 문자열 그대로 (plugin_board 설치 검사가 소스에서 읽는다) - 저장소·폴더 이름과 같게
    name = "구드공 새 책 알림"
    description = ("내 구글 드라이브 공유 라이브러리에 새 책이 오르면, 그 링크로 라이브러리를 만든 사람들의 서재에 "
                   "알리고 자동으로 스캔합니다 (bo-plugin-relay 중계).")
    version = "1.2.0"
    author = "yume-script"
    is_searchable = False
    admin_only = True   # 스캔을 일으키고 라이브러리 경로를 다루므로 관리자에게만

    category_tab = {"title": "구드공 새 책 알림", "icon": "fa-solid fa-satellite-dish", "order": 85}

    # 설정 > 플러그인의 [업데이트] (raw.githubusercontent.com에서 받으므로 저장소가 공개여야 동작)
    update_manifest = {
        "enabled": True,
        "provider": "github-raw",
        "raw_base_url": "https://raw.githubusercontent.com/yume-script/yume_gdshare_notify/main",
        "files": ["yume_gdshare_notify.py", "gdsn.py", "__init__.py", "VERSION", "index.html", "script.js",
                  "style.css", "README.md", "HISTORY.md"],
        "version_file": "VERSION",
        "version_key": "plugin version",
        "show_sample_update_button": True,
    }

    config_schema = [
        {"key": "RELAY_URL", "label": "중계 서버 주소", "type": "text", "default": gdsn.DEFAULT_RELAY_URL,
         "description": "plugin_data_relay 주소. 비우면 기본값(leeyj님 bo-plugin-relay)."},
        {"key": "SUBSCRIBE_ENABLED", "label": "받기: 구드공 라이브러리 새 책 확인", "type": "checkbox", "default": True,
         "description": "내 서재의 구글 드라이브 공유 링크 라이브러리에 새 책 소식이 오면 그 라이브러리를 스캔합니다."},
        {"key": "POLL_MINUTES", "label": "받기: 확인 간격(분, 5~720)", "type": "number", "default": 15},
        {"key": "MIN_SCAN_GAP_MINUTES", "label": "받기: 같은 라이브러리 스캔 최소 간격(분)", "type": "number",
         "default": 30, "description": "소식이 잦아도 이 간격보다 자주 스캔하지 않습니다 (밀린 소식은 간격이 지나면 반영)."},
        {"key": "PUBLISH_ENABLED", "label": "올리기: 내 공유 라이브러리 새 책 알리기", "type": "checkbox", "default": False},
        {"key": "SHARE_1_LIBRARY", "label": "올리기: 공유 1 - 내 라이브러리", "type": "text", "default": "",
         "description": "내 서재의 라이브러리 ID 또는 이름. 성인 서재는 앞에 '성인:' (예: 12, 웹소설, 성인:3). "
                        "ID는 사이드바 '구드공 새 책 알림' 화면에서 볼 수 있습니다."},
        {"key": "SHARE_1_LINK", "label": "올리기: 공유 1 - 남에게 준 공유 링크", "type": "text", "default": "",
         "description": "구글 드라이브 폴더 공유 링크 (https://drive.google.com/drive/folders/...)"},
        {"key": "SHARE_2_LIBRARY", "label": "올리기: 공유 2 - 내 라이브러리", "type": "text", "default": ""},
        {"key": "SHARE_2_LINK", "label": "올리기: 공유 2 - 남에게 준 공유 링크", "type": "text", "default": ""},
        {"key": "SHARE_3_LIBRARY", "label": "올리기: 공유 3 - 내 라이브러리", "type": "text", "default": ""},
        {"key": "SHARE_3_LINK", "label": "올리기: 공유 3 - 남에게 준 공유 링크", "type": "text", "default": ""},
        {"key": "SHARE_4_LIBRARY", "label": "올리기: 공유 4 - 내 라이브러리", "type": "text", "default": ""},
        {"key": "SHARE_4_LINK", "label": "올리기: 공유 4 - 남에게 준 공유 링크", "type": "text", "default": ""},
        {"key": "SHARE_5_LIBRARY", "label": "올리기: 공유 5 - 내 라이브러리", "type": "text", "default": ""},
        {"key": "SHARE_5_LINK", "label": "올리기: 공유 5 - 남에게 준 공유 링크", "type": "text", "default": ""},
        {"key": "SHARE_6_LIBRARY", "label": "올리기: 공유 6 - 내 라이브러리", "type": "text", "default": ""},
        {"key": "SHARE_6_LINK", "label": "올리기: 공유 6 - 남에게 준 공유 링크", "type": "text", "default": ""},
        {"key": "SHARE_7_LIBRARY", "label": "올리기: 공유 7 - 내 라이브러리", "type": "text", "default": ""},
        {"key": "SHARE_7_LINK", "label": "올리기: 공유 7 - 남에게 준 공유 링크", "type": "text", "default": ""},
        {"key": "SHARE_8_LIBRARY", "label": "올리기: 공유 8 - 내 라이브러리", "type": "text", "default": ""},
        {"key": "SHARE_8_LINK", "label": "올리기: 공유 8 - 남에게 준 공유 링크", "type": "text", "default": ""},
        {"key": "SHARE_9_LIBRARY", "label": "올리기: 공유 9 - 내 라이브러리", "type": "text", "default": ""},
        {"key": "SHARE_9_LINK", "label": "올리기: 공유 9 - 남에게 준 공유 링크", "type": "text", "default": ""},
        {"key": "SHARE_10_LIBRARY", "label": "올리기: 공유 10 - 내 라이브러리", "type": "text", "default": ""},
        {"key": "SHARE_10_LINK", "label": "올리기: 공유 10 - 남에게 준 공유 링크", "type": "text", "default": ""},
        {"key": "SHARES", "label": "올리기: 공유 더 넣기 (11개 이상일 때만)", "type": "text", "default": "",
         "description": "위 칸으로 모자랄 때만. '라이브러리ID|공유링크'를 ; 로 여러 개, 성인 서재는 'adult:ID|링크'."},
        {"key": "WEBHOOK_NOTIFY", "label": "받았을 때 웹훅으로도 알리기", "type": "checkbox", "default": False,
         "description": "설정의 웹훅 대상(텔레그램·디스코드 등)으로 plugin.yume_gdshare_notify.received 이벤트를 보냅니다."},
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._lock = threading.RLock()

    # ── 필수 계약 (메타데이터 검색은 하지 않음) ──
    def search(self, db_type, query):
        return []

    def apply(self, db_type, book_id, item_data):
        return False, "이 플러그인은 메타데이터 적용을 지원하지 않습니다."

    # ── 설정·저장 ──
    def _cfg(self):
        cfg = self.get_plugin_config("general", default={}) or {}

        def as_bool(v, default):
            if v is None or v == "":
                return default
            return v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "y", "yes", "on")

        def as_int(v, default, lo, hi):
            try:
                return max(lo, min(hi, int(v)))
            except (TypeError, ValueError):
                return default

        shares, errors = self._shares_from_config(cfg)
        return {
            "relay_url": str(cfg.get("RELAY_URL") or "").strip() or gdsn.DEFAULT_RELAY_URL,
            "subscribe": as_bool(cfg.get("SUBSCRIBE_ENABLED"), True),
            "poll_min": as_int(cfg.get("POLL_MINUTES"), 15, 5, 720),
            "gap_min": as_int(cfg.get("MIN_SCAN_GAP_MINUTES"), 30, 5, 1440),
            "publish": as_bool(cfg.get("PUBLISH_ENABLED"), False),
            "shares": shares, "share_errors": errors,
            "webhook": as_bool(cfg.get("WEBHOOK_NOTIFY"), False),
        }

    def _shares_from_config(self, cfg):
        """설정의 '공유 1~N' 칸 + 예전 형식(SHARES) -> ([{"db_type", "library_id", "folder_id", "line"}], [오류])"""
        shares, errors, libs = [], [], None
        for n in range(1, SHARE_SLOTS + 1):
            label = "공유 %d" % n
            share, err = gdsn.parse_share_slot(cfg.get("SHARE_%d_LIBRARY" % n), cfg.get("SHARE_%d_LINK" % n))
            if err:
                errors.append("%s: %s" % (label, err))
            if not share:
                continue
            lib = share["library"]
            if not isinstance(lib, int):   # 이름 -> ID
                if libs is None:
                    libs = self._my_libraries()
                found = [x["id"] for x in libs if x["db_type"] == share["db_type"] and x["name"] == lib]
                if len(found) != 1:
                    errors.append("%s: 라이브러리 '%s'%s" % (label, lib, "가 여럿입니다 - ID로 적으세요" if found
                                                            else "를 찾지 못했습니다"))
                    continue
                lib = found[0]
            shares.append({"db_type": share["db_type"], "library_id": lib, "folder_id": share["folder_id"],
                           "line": label})
        more, more_errors = gdsn.parse_shares(cfg.get("SHARES"))
        return shares + more, errors + more_errors

    def _my_libraries(self):
        out = []
        for db_type in DB_TYPES:
            try:
                rows = self.get_db_gateway(db_type).fetch_all("SELECT id, name FROM libraries ORDER BY id") or []
            except Exception:  # noqa: BLE001
                continue
            out += [{"db_type": db_type, "id": int(r["id"]), "name": r["name"]} for r in rows]
        return out

    def _get_json(self, key, default):
        try:
            raw = self.get_db_gateway("general").get_setting(key)
        except Exception:  # noqa: BLE001
            return default
        if isinstance(raw, dict):
            raw = raw.get("value")
        try:
            data = json.loads(raw) if raw else default
        except (TypeError, ValueError):
            return default
        return data if isinstance(data, type(default)) else default

    def _set_json(self, key, data):
        self.get_db_gateway("general").set_setting(key, json.dumps(data, ensure_ascii=False))

    def _identity(self):
        """중계 서버 계정 - 처음 쓸 때 만든다. user_id는 서재마다 무작위 (사람을 알아볼 수 없게)"""
        with self._lock:
            ident = self._get_json(IDENTITY_KEY, {})
            if not (ident.get("user_id") and ident.get("token")):
                ident = {"user_id": "gdsn_" + secrets.token_hex(6), "token": secrets.token_urlsafe(24)[:32]}
                self._set_json(IDENTITY_KEY, ident)
            return ident

    def _relay(self, cfg=None):
        cfg = cfg or self._cfg()
        ident = self._identity()
        return gdsn.Relay(cfg["relay_url"], ident["user_id"], ident["token"])

    def _log(self, key, entry):
        with self._lock:
            data = self._get_json(key, {})
            log = data.get("log") or []
            log.insert(0, dict(entry, at=_now_text()))
            data["log"] = log[:LOG_KEEP]
            self._set_json(key, data)

    # ── 올리기 (스캐너가 새 책을 찾았을 때) ──
    def on_scan_new_books_detected(self, db_type, payload):
        cfg = self._cfg()
        if not cfg["publish"]:
            return {"success": True, "skipped": True, "message": "올리기 꺼짐"}
        try:
            lib_id = int((payload or {}).get("library_id") or 0)
        except (TypeError, ValueError):
            lib_id = 0
        db = (payload or {}).get("db_type") or db_type or "general"
        matched = [s for s in cfg["shares"] if s["library_id"] == lib_id and s["db_type"] == db]
        if not matched:
            return {"success": True, "skipped": True, "message": "공유 라이브러리가 아님"}
        sent = 0
        for share in matched:
            body = gdsn.event_payload(payload.get("library_name"), payload.get("new_books_count"),
                                      payload.get("sample_titles"))
            try:
                self.publish(share["folder_id"], body, cfg=cfg)
                sent += 1
            except Exception as e:  # noqa: BLE001 - 스캔을 막지 않는다
                self._publish_failed(share, e)
        return {"success": True, "sent": sent}

    def publish(self, fid, body, cfg=None):
        """소식 하나 올리기 (+ 내 오래된 소식 정리). 실패하면 예외"""
        relay = self._relay(cfg)
        values = gdsn.make_record(fid, gdsn.KIND_EVENT, body)
        last = None
        for attempt in range(3):
            try:
                rec = relay.add(values)
                break
            except gdsn.RelayError as e:
                last = e
                if e.status in (400, 403, 404, 429):   # 잘못된 요청·승인 대기·한도 - 다시 해도 같다
                    raise
                time.sleep(2 * (attempt + 1))
        else:
            raise last
        self._log(PUBLOG_KEY, {"name": body.get("name"), "count": body.get("count"), "record": rec.get("id")})
        if hasattr(self, "resolve_problem"):
            self.resolve_problem("publish_failed", db_type="general")
        try:
            self._trim_own_events(relay, values["share_key"])
        except Exception:  # noqa: BLE001 - 정리는 덤
            pass
        return rec

    def _trim_own_events(self, relay, key):
        mine = [r for r in relay.records(key, limit=50)
                if r.get("user_id") == relay.user_id and r.get("kind") == gdsn.KIND_EVENT]
        for r in mine[KEEP_OWN_EVENTS:]:
            relay.delete(r["id"])

    def _publish_failed(self, share, e):
        print("[yume_gdshare_notify] 새 책 소식 올리기 실패 (라이브러리 %s): %s" % (share["library_id"], e))
        self._log(PUBLOG_KEY, {"error": str(e)[:200], "library_id": share["library_id"]})
        if hasattr(self, "report_problem"):
            self.report_problem("publish_failed", title="새 책 소식을 중계 서버에 올리지 못했습니다",
                                detail="라이브러리 %s: %s" % (share["library_id"], str(e)[:300]),
                                severity="notice", db_type="general", target_type="library",
                                target_id=share["library_id"])

    # ── 받기 ──
    def subscriptions(self):
        """내 서재의 구드공 라이브러리 -> {share_key: {"folder_id", "libraries": [(db_type, id, name, path)]}}
        (내가 올리는 공유와 같은 폴더도 포함 - 내 소식은 user_id로 걸러진다)"""
        subs = {}
        for db_type in DB_TYPES:
            try:
                rows = self.get_db_gateway(db_type).fetch_all(
                    "SELECT id, name, physical_path FROM libraries") or []
            except Exception:  # noqa: BLE001 - 그 세션 DB가 없거나 못 읽음
                continue
            for row in rows:
                for fid in gdsn.library_folder_ids(row["physical_path"]):
                    item = subs.setdefault(gdsn.share_key(fid), {"folder_id": fid, "libraries": []})
                    item["libraries"].append((db_type, int(row["id"]), row["name"], row["physical_path"]))
        return subs

    def poll_once(self, force=False, now=None):
        """중계 서버에서 새 소식을 찾아 스캔한다. 반환: {"checked", "found", "scanned", "errors"}"""
        now = time.time() if now is None else now
        cfg = self._cfg()
        result = {"checked": 0, "found": 0, "scanned": 0, "errors": []}
        if not cfg["subscribe"] and not force:
            return result
        with self._lock:
            state = self._get_json(STATE_KEY, {})
            seen = state.setdefault("subs", {})
            scans = state.setdefault("scan", {})
            subs = self.subscriptions()
            if subs:
                relay = self._relay(cfg)
                for key, sub in subs.items():
                    st = seen.setdefault(key, {})
                    result["checked"] += 1
                    try:
                        records = relay.records(key)
                    except gdsn.RelayError as e:
                        result["errors"].append(str(e))
                        if e.status in (403, 404):   # 승인 대기·미등록 - 공유마다 같으니 그만
                            break
                        continue
                    first = "last_id" not in st
                    ev, rec = gdsn.newest_event(sub["folder_id"], records, me=relay.user_id,
                                                after_id=int(st.get("last_id") or 0),
                                                after_ts=int(st.get("last_ts") or 0),
                                                last_sig=st.get("last_sig") or "", now=now)
                    if ev:
                        st["last_ts"], st["last_sig"] = ev["ts"], rec.get("sig") or ""
                        st["last_event"] = {"name": ev.get("name"), "count": ev.get("count"),
                                            "titles": (ev.get("titles") or [])[:5], "at": _now_text(ev["ts"])}
                        if not first:   # 처음 본 공유는 기준점만 잡는다 (설치하자마자 모두 스캔하지 않게)
                            result["found"] += 1
                            for db_type, lib_id, name, _path in sub["libraries"]:
                                scans.setdefault("%s:%d" % (db_type, lib_id), {})["pending"] = True
                            self._received(sub, ev, cfg, state)
                    st["last_id"] = max(int(st.get("last_id") or 0), gdsn.max_record_id(records))
                    st["checked_at"] = _now_text(now)
                    st["subscribers"] = gdsn.subscriber_count(sub["folder_id"], records, me=relay.user_id, now=now)
                    if now - float(st.get("sub_at") or 0) >= SUB_REFRESH_SEC:
                        try:
                            relay.add(gdsn.make_record(sub["folder_id"], gdsn.KIND_SUB, {"ts": int(now)}),
                                      unique_by=["share_key", "kind"])
                            st["sub_at"] = now
                        except gdsn.RelayError as e:
                            result["errors"].append(str(e))
            result["scanned"] = self._run_pending_scans(subs, scans, cfg, now)
            for k in [k for k in seen if k not in subs]:   # 지운 라이브러리
                seen.pop(k, None)
            state["last_poll"] = now
            state["last_error"] = "; ".join(result["errors"])[:300]
            self._set_json(STATE_KEY, state)
        if hasattr(self, "report_problem"):
            if result["errors"]:
                self.report_problem("relay_unreachable", title="중계 서버에서 새 책 소식을 확인하지 못했습니다",
                                    detail=result["errors"][0][:300], severity="notice", db_type="general")
            elif result["checked"]:
                self.resolve_problem("relay_unreachable", db_type="general")
        return result

    def _received(self, sub, ev, cfg, state):
        names = ", ".join(n for _d, _i, n, _p in sub["libraries"])
        entry = {"received": names, "count": ev.get("count"), "titles": (ev.get("titles") or [])[:5], "at": _now_text()}
        state["log"] = ([entry] + (state.get("log") or []))[:LOG_KEEP]   # (poll_once가 끝에 state를 통째로 저장)
        if cfg["webhook"]:
            try:
                self.dispatch_webhook("received", {"library_names": names, "new_books_count": ev.get("count"),
                                                   "sample_titles": ev.get("titles"),
                                                   "source_library_name": ev.get("name")})
            except Exception as e:  # noqa: BLE001
                print("[yume_gdshare_notify] 웹훅 실패: %s" % e)

    def _run_pending_scans(self, subs, scans, cfg, now):
        libs = {"%s:%d" % (d, i): (d, i, p) for sub in subs.values() for d, i, _n, p in sub["libraries"]}
        n = 0
        for key, st in list(scans.items()):
            if key not in libs:
                scans.pop(key, None)
                continue
            if not st.get("pending") or now - float(st.get("last") or 0) < cfg["gap_min"] * 60:
                continue
            db_type, lib_id, path = libs[key]
            if self._enqueue_scan(db_type, lib_id, path):
                st.update(pending=False, last=now)
                n += 1
        return n

    def _enqueue_scan(self, db_type, library_id, physical_path):
        """코어의 라이브러리 스캔 대기열에 (api의 trigger_library_scan과 같은 경로). 이미 대기 중이어도 True"""
        try:
            import database
            from services.scanner_queue import scanner_queue
            scanner_queue.enqueue("library_scan", db_type=db_type, db_path=database.get_db_path(db_type),
                                  library_id=library_id, physical_path=physical_path, force=False,
                                  force_requeue=True, trigger_type="webhook", is_cron=False)
            if hasattr(self, "resolve_problem"):
                self.resolve_problem("scan_enqueue_failed", db_type=db_type)
            return True
        except Exception as e:  # noqa: BLE001
            print("[yume_gdshare_notify] 스캔 등록 실패 (%s:%s): %s" % (db_type, library_id, e))
            if hasattr(self, "report_problem"):
                self.report_problem("scan_enqueue_failed", title="새 책 소식을 받았지만 스캔을 등록하지 못했습니다",
                                    detail=str(e)[:300], severity="action_required", db_type=db_type,
                                    target_type="library", target_id=library_id)
            return False

    # ── 백그라운드 ──
    def _claim_leader(self):
        """워커가 겹쳐 떠도(재시작 중) 확인 스레드는 하나만 - 파일 잠금. 잠금을 못 쓰는 OS면 그냥 돈다"""
        try:
            import fcntl
        except ImportError:
            return True
        path = os.path.join(tempfile.gettempdir(), "bookoasis_%s.lock" % self.id)
        try:
            self._lock_file = open(path, "w")
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _loop(self):
        while not self._claim_leader():
            time.sleep(60)
        time.sleep(60)   # 켜자마자 무겁지 않게
        while True:
            try:
                cfg = self._cfg()
                last = float(self._get_json(STATE_KEY, {}).get("last_poll") or 0)
                if cfg["subscribe"] and time.time() - last >= cfg["poll_min"] * 60:
                    self.poll_once()
            except Exception as e:  # noqa: BLE001
                print("[yume_gdshare_notify] 확인 오류: %s" % e)
            time.sleep(LOOP_TICK)

    def start_background_service(self, db_type):
        threading.Thread(target=self._loop, daemon=True, name=self.id).start()

    # ── 화면(사이드바 탭)에서 부르는 액션 ──
    @staticmethod
    def _is_admin():
        try:
            return session is not None and session.get("role") == "admin"
        except Exception:  # noqa: BLE001
            return False

    def overview(self):
        cfg = self._cfg()
        state = self._get_json(STATE_KEY, {})
        pub = self._get_json(PUBLOG_KEY, {})
        subs = self.subscriptions()
        seen = state.get("subs") or {}
        out_subs = []
        for key, sub in subs.items():
            st = seen.get(key) or {}
            out_subs.append({"libraries": [{"db_type": d, "id": i, "name": n} for d, i, n, _p in sub["libraries"]],
                             "folder_tail": sub["folder_id"][-6:], "checked_at": st.get("checked_at") or "",
                             "last_event": st.get("last_event"), "subscribers": st.get("subscribers")})
        shares = []
        relay = None
        for s in cfg["shares"]:
            item = {"db_type": s["db_type"], "library_id": s["library_id"], "folder_tail": s["folder_id"][-6:],
                    "label": s.get("line") or "", "subscribers": None}
            try:   # 받는 서재 수 - 화면을 열 때 중계 서버에서 센다
                relay = relay or self._relay(cfg)
                item["subscribers"] = gdsn.subscriber_count(
                    s["folder_id"], relay.records(gdsn.share_key(s["folder_id"]), limit=200), me=relay.user_id)
            except Exception:  # noqa: BLE001 - 중계 서버가 안 되면 수를 비워 둔다
                pass
            shares.append(item)
        last_poll = float(state.get("last_poll") or 0)
        return {"success": True, "relay_url": cfg["relay_url"], "subscribe": cfg["subscribe"],
                "publish": cfg["publish"], "poll_min": cfg["poll_min"], "gap_min": cfg["gap_min"],
                "user_id": self._identity()["user_id"], "subscriptions": out_subs, "shares": shares,
                "share_errors": cfg["share_errors"], "libraries": self._my_libraries(), "last_poll": _now_text(last_poll) if last_poll else "",
                "last_error": state.get("last_error") or "", "received_log": state.get("log") or [],
                "publish_log": pub.get("log") or []}

    def run_context_menu_action(self, db_type, action_id, context):
        if not self._is_admin():
            return {"success": False, "error": "관리자만 쓸 수 있습니다."}
        context = context or {}
        if action_id == "overview":
            return self.overview()
        if action_id == "verify":
            try:
                res = self._relay().verify()
                return {"success": True, "message": res.get("message") or "중계 서버에 연결했습니다."}
            except gdsn.RelayError as e:
                return {"success": False, "error": str(e)}
        if action_id == "poll_now":
            res = self.poll_once(force=True)
            return dict(res, success=not res["errors"] or bool(res["checked"]),
                        error="; ".join(res["errors"])[:300])
        if action_id == "announce":   # 화면의 [지금 알리기] - 스캔을 기다리지 않고 공유 하나에 소식 보내기
            cfg = self._cfg()
            try:
                idx = int(context.get("index"))
                share = cfg["shares"][idx]
            except (TypeError, ValueError, IndexError):
                return {"success": False, "error": "공유를 고르세요."}
            body = gdsn.event_payload(str(context.get("note") or "")[:gdsn.MAX_NAME_LEN] or "수동 알림",
                                      context.get("count") or 0, [])
            try:
                self.publish(share["folder_id"], body, cfg=cfg)
                return {"success": True, "message": "알렸습니다. 받는 사람들은 다음 확인 때 스캔합니다."}
            except Exception as e:  # noqa: BLE001
                return {"success": False, "error": str(e)}
        return {"success": False, "error": "알 수 없는 액션: %s" % action_id}
