# 구드공 새 책 알림 (`yume_gdshare_notify`)

내 구글 드라이브 공유 링크(구드공)로 만든 라이브러리에 새 책이 오르면, 그 링크로 라이브러리를 만들어 둔 다른
BookOasis 서재에 알리고 **자동으로 스캔**하게 하는 플러그인입니다. 중계는 [plugin_data_relay](https://github.com/leeyj/BookOasis_stable/tree/main/plugin_data_relay)(`https://bo-plugin-relay.fly.dev`)가 맡습니다.

## 버전 및 호환 정보

| 항목 | 값 |
|---|---|
| 플러그인 버전 | `1.2.0` |
| 플러그인 ID | `yume_gdshare_notify` (= 저장소 이름 = 설치 폴더 이름) |
| 표시 이름 | 구드공 새 책 알림 |
| 클래스 | `YumeGdshareNotifyProvider` |
| 모듈 | `plugins.metadata.yume_gdshare_notify.yume_gdshare_notify` |
| 유형 | 카테고리 풀페이지 탭(관리자 전용) + 스캔 훅 + 백그라운드 확인 |
| 외부 의존성 | 없음 (표준 라이브러리만) |

## 설치

- **플러그인게시판(plugin_board)**: 목록의 카드에서 [설치], 또는 Git 저장소 URL 설치에
  `https://github.com/yume-script/yume_gdshare_notify`. 업데이트도 플러그인게시판에서 됩니다(변경 내용은 [HISTORY.md](HISTORY.md)).
- **직접**: 이 저장소를 BookOasis의 `plugins/metadata/yume_gdshare_notify/`로 받고 BookOasis를 다시 시작합니다.

  ```bash
  git clone https://github.com/yume-script/yume_gdshare_notify <BookOasis 폴더>/plugins/metadata/yume_gdshare_notify
  ```

그 뒤 설정 > 플러그인에서 **구드공 새 책 알림**을 켭니다. 저장소 루트가 곧 플러그인 폴더입니다(plugin_board와 같은 구조).

## 어떻게 동작하나

```
[올리는 서재]  내 드라이브에 새 책 → 스캔이 새 책 발견 → 중계 서버에 "새 책 N권" 소식 (암호화·서명)
[받는 서재]    N분마다 중계 서버 확인 → 내 구드공 라이브러리와 같은 링크의 새 소식 → 그 라이브러리 스캔
               → 코어 알림센터에 "새 책 N권" (웹훅을 켜면 텔레그램·디스코드로도)
```

- **구독 신청이 따로 없습니다.** 공유 링크로 라이브러리를 만들어 둔 것이 곧 구독입니다. 플러그인만 켜 두면 됩니다.
- 처음 보는 공유는 기준점만 잡습니다(설치하자마자 모두 스캔하지 않음). 그 뒤에 온 소식부터 스캔합니다.
- 같은 라이브러리는 최소 간격(기본 30분)보다 자주 스캔하지 않고, 밀린 소식은 간격이 지나면 반영합니다.

## 설정 (설정 > 플러그인 > 구드공 새 책 알림)

| 칸 | 기본 | 설명 |
|---|---|---|
| 중계 서버 주소 | `https://bo-plugin-relay.fly.dev` | 비우면 기본값 |
| 받기 | 켬 | 내 서재의 구드공 라이브러리 새 책 확인 |
| 확인 간격(분) | 15 | 5~720 |
| 스캔 최소 간격(분) | 30 | 같은 라이브러리를 이보다 자주 스캔하지 않음 |
| 올리기 | 끔 | 내 공유 라이브러리 새 책 알리기 |
| 공유 1~10 - 내 라이브러리 | | 내 서재의 라이브러리 ID 또는 이름. 성인 서재는 앞에 `성인:` (예: `12`, `웹소설`, `성인:3`) |
| 공유 1~10 - 남에게 준 공유 링크 | | `https://drive.google.com/drive/folders/...` |
| 공유 더 넣기 | | 11개 이상일 때만. `라이브러리ID\|공유링크`를 `;`로 여러 개 (성인 서재는 `adult:ID\|링크`) |
| 웹훅으로도 알리기 | 끔 | 설정의 웹훅 대상으로 `plugin.yume_gdshare_notify.received` |

**올리는 사람**은 "공유 1"부터 칸마다 *내 서재의* 라이브러리와 *남에게 준* 공유 링크를 짝지어 적습니다.
라이브러리 ID는 사이드바 화면의 "내 라이브러리 ID 보기"에 있고, 이름으로 적어도 됩니다(같은 이름이 둘이면 ID로).
잘못 적은 칸은 사이드바 화면에 "설정 확인: 공유 N: …"으로 표시됩니다.
내 라이브러리가 로컬·rclone 경로여도 됩니다 - 그 라이브러리 스캔에서 새 책이 나오면 그 링크를 받은 서재들에 알립니다.

사이드바 **구드공 새 책 알림** 화면에서 받는 공유·알리는 공유(받는 서재 수)·받은/보낸 소식을 보고,
[중계 서버 연결 확인] · [지금 확인] · 공유마다 [지금 알리기]를 쓸 수 있습니다. 관리자에게만 보입니다(`admin_only`).

## 보안·개인정보

- **링크 원문은 중계 서버에 올리지 않습니다.** 폴더 ID의 해시(`share_key`)만 올라가고, 링크를 아는 서재만 같은 값을 계산해 찾습니다.
- **소식 내용(라이브러리 이름·책 제목)은 암호화**합니다. 중계 서버는 필터 없이도 모든 기록을 읽게 해 주므로,
  폴더 ID에서 나온 키로 암호화(HMAC-SHA256 카운터 모드)해 링크를 아는 서재만 읽습니다.
- **소식마다 서명**합니다. 중계 서버의 사용자 인증은 믿지 않습니다 - `/api/<plugin>/verify`가 이미 있는 사용자의 토큰을
  새 값으로 바꿔 주기 때문입니다. 링크를 모르는 사람은 진짜처럼 보이는 소식을 만들 수 없고, 예전 소식을 다시 올리는 것도 걸러냅니다.
- 링크를 아는 다른 구독자가 가짜 소식을 올려도 생기는 일은 스캔 한 번뿐이며, 스캔 최소 간격이 막습니다.
- 중계 서버 아이디는 서재마다 무작위(`gdsn_xxxxxxxxxxxx`)로 만들어 BookOasis 계정과 무관합니다.

## 필요한 것·한계

- **받는 서재**: 구드공 라이브러리는 BookOasis에서 아직 클로즈 베타라 `.env`에 `GDRIVE_LINK_BETA=true`가 있어야 합니다
  (`GDRIVE_API_KEY`가 없으면 큰 폴더의 목록을 다 못 읽을 수 있음 - 코어 경고).
- **올리는 서재**: 알림은 내 서재 스캔이 새 책을 찾을 때 나갑니다. 정기 스캔을 켜 두거나, 드라이브 변경 감시(BOA 등)가 스캔을 넘겨 주게 하세요.
- 즉시 알림이 아니라 확인 간격만큼 늦게 압니다.
- 스캔 등록은 코어 내부 `services.scanner_queue`를 씁니다(`rss_epub_news` 샘플과 같은 방식, 공식 계약 아님).
  등록에 실패하면 관리자 알림에 문제 카드가 뜹니다.

## 중계 서버 기록 형식 (plugin_data_relay 필드 4개)

| 필드 | 형식 | 내용 |
|---|---|---|
| `share_key` | TEXT | sha256("gdsn-share:" + 폴더ID) 앞 40자 |
| `kind` | TEXT | `event`(새 책 소식) / `sub`(받고 있음, 하루 한 번 갱신·사용자당 공유마다 한 줄) |
| `payload` | TEXT | `e1:` + base64(nonce + 암호문). 평문은 `{"v":1,"ts":…,"name":…,"count":…,"titles":[…]}` |
| `sig` | TEXT | HMAC-SHA256(sha256("gdsn-sign:" + 폴더ID), "1\n" + share_key + "\n" + kind + "\n" + payload) |

올리는 쪽은 공유마다 자기 소식을 최근 5개만 남기고 지웁니다.

## 중계 서버 등록 (개발자가 한 번)

`bo-plugin-relay.fly.dev`(leeyj님 plugin_data_relay)에 이 플러그인을 등록하고 **관리자 승인**을 받아야 동작합니다.
승인 전에는 모든 요청이 403("관리자 승인 대기 중")이고, 플러그인 화면과 관리자 알림에 그렇게 표시됩니다.

1. 개발자 계정 만들기 - 응답의 `developer_secret`은 이때만 보이니 따로 보관하세요.

   ```bash
   curl -X POST https://bo-plugin-relay.fly.dev/regi_user -H 'Content-Type: application/json' -d '{"developer_id":"<내 개발자 아이디>"}'
   ```

2. 플러그인 필드 등록 (필드 4개, 사용자당 하루 쓰기 200건) - 응답의 `plugin_secret`도 따로 보관하세요.

   ```bash
   curl -X POST https://bo-plugin-relay.fly.dev/register -H 'Content-Type: application/json' -d '{
     "developer_id": "<내 개발자 아이디>", "developer_secret": "<1번의 developer_secret>",
     "plugin_id": "yume_gdshare_notify", "daily_write_limit": 200,
     "fields": [{"name":"share_key","type":"TEXT"}, {"name":"kind","type":"TEXT"},
                {"name":"payload","type":"TEXT"}, {"name":"sig","type":"TEXT"}]}'
   ```

   웹 화면(`https://bo-plugin-relay.fly.dev/regi_user`, `/register`)으로 해도 됩니다.

3. leeyj님께 `yume_gdshare_notify` 승인을 요청합니다 (관리자 대시보드 `/admin`에서 승인).

필드는 등록 뒤 바꿀 수 없으니 위 4개 그대로 등록하세요.

## 시험

```bash
python3 -m unittest discover -s tests
```

BookOasis 코어 없이 돕니다(베이스 클래스·DB·스캔 대기열·중계 서버를 가짜로). 실제 plugin_data_relay 코드를 로컬에서 띄우고
BookOasis의 진짜 `plugin_framework` 베이스 클래스로 두 서재(올리기·받기)를 돌려 보는 확인도 했습니다.

## 라이선스

BookOasis 코어는 AGPLv3이고 플러그인도 오픈소스 공개를 전제로 합니다(코어 플러그인 가이드). 공개할 때 라이선스 파일을 더하세요.
