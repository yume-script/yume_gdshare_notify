# yume_gdshare_notify

BookOasis 플러그인 **구드공 새 책 알림** - 내 구글 드라이브 공유 링크 라이브러리에 새 책이 오르면,
그 링크로 라이브러리를 만들어 둔 다른 서재에 알리고 자동으로 스캔하게 합니다.
기능·설정·보안 설명은 [plugins/metadata/yume_gdshare_notify/README.md](plugins/metadata/yume_gdshare_notify/README.md).

## 설치

BookOasis의 `plugins/metadata/` 아래에 플러그인 폴더를 그대로 복사하고 BookOasis를 다시 시작한 뒤,
설정 > 플러그인에서 **구드공 새 책 알림**을 켭니다.

```bash
cp -r plugins/metadata/yume_gdshare_notify <BookOasis 폴더>/plugins/metadata/
```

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
