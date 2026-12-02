# 너랑나랑 공통 PostgreSQL 개발 로그인 후보

기준: API main db9039b와 사용자가 제공한 CommonAuth-Source-20261123-063534.zip의 현재 공통 인증 구현. 생명일기 Android 로그인·로그아웃·재로그인은 2026-11-23 사용자 수동 보고로 확인됐다. 서버 응답 전체·운영 서비스 검증으로 확대하지 않는다.

## 구성

- 새 CLI: `python -B -m scripts.neorang_common_cloud prepare|check|build-plan|probe|serve`.
- 전용 설정: `.env.neorang-common-cloud/settings.env`, 기본 비활성. 기존 common browser / Life Diary 설정을 검증하고 공개 endpoint와 두 앱의 공개 Client ID 참조만 복사한다. 새 Auth0 Client ID/Secret은 빈칸이며 새 암호화/HMAC 키를 생성한다. 소스 프로필과 기존 대상 파일을 덮어쓰지 않는다.
- 전용 Auth0 개발 앱 이름 제안/설정 계약: `jl-neorang-narang-dev`, confidential server broker이므로 Regular Web Application. Client Secret은 서버에만 저장한다. 기존 앱 등록을 삭제/변환하지 않는다. 사용자가 보유한 기존 등록 이름과 다르면 먼저 비교 검토한다.
- callback: `http://127.0.0.1:8000/api/v1/auth/callback/android`.
- API: `/api/v1/mobile/neorang-narang`, 앱 반환 URI `jesuslife-poc://auth/complete/android`.
- scope는 기존 공통 라우터의 `openid`뿐이다. 로그인은 업로드·교회·CHGO·다른 앱 연결 동의가 아니다.
- 공통 사용자 ID는 유지하고 세션/쿠키/등록은 app_id로 분리한다. 다른 앱 세션을 복사하지 않는다. MySQL connector fallback이 없다. 기존 공통 store의 라이브러리 의존성과 filesystem ACL utility 재사용은 남아 있다.

## 계획과 검증 경계

`build-plan`은 기존 모바일 schema에 너랑나랑 app binding 한 건만 추가하는 `provision-neorang-binding.sql`을 준비한다. 실행하지 않는다. 기존 app binding이 다르면 차단하고 다른 앱이 사용하는 Client ID도 차단한다. 테이블/역할/계정 재생성·수정, 권한/RLS 변경이 없다. 동시 binding 쓰기는 table lock으로 직렬화한다. 동일 binding의 재실행은 no-op이다. 공통 모바일 schema 존재와 FORCE RLS를 검사한다. 내부 schema version/readiness는 runtime `probe`가 검사하며 FORCE RLS가 걸린 version/readiness를 owner로 읽어 실패하는 경로를 만들지 않는다.

SQL 적용 전 계정/생명일기 binding 보존 및 충돌 rollback을 disposable native PostgreSQL에서 검증해야 한다. 이번 환경에는 psycopg/PyMySQL가 없고 의존성 설치가 자동 승인 검토에서 클라우드 메타데이터 접근 사유로 차단되어, Python unit/DB/HTTP 실행 검증은 NOT_RUN이다. 문법 검사와 patch 정합성만 확인했다. Supabase SQL은 이번 단계에서 실행하지 않는다. PGlite를 사용하지 않았다.

## Windows의 첫 단계

```powershell
Set-Location 'D:\CHGO-VibeCodeing\JesusLife-One-API'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_neorang_common_cloud.py' -v
```

9개 offline unit 검사를 준비했다. 이 검사는 실제 Auth0/DB 연결·SQL 실행을 검증하지 않는다. 테스트 통과 뒤 `prepare`로 disabled 설정을 만들고 dedicated Auth0 등록을 확인한다. 이후 check → SQL 계획 검토/격리 DB 검증 → 승인된 dev DB binding → enabled 전환/probe → emulator 순서로 진행한다. 생명일기 서버와 NN 서버는 같은 8000 포트를 쓰므로 동시에 띄우지 않는다. 기존 실행 창에서 Ctrl+C 후 필요한 서버만 선택한다.

앱 쪽 후보는 별도 Flutter 패치에 있다. SQLite/기존 MobileSync/큐/삭제 의도는 변경하지 않으며, 전용 entrypoint를 일반 앱 배포로 취급하지 않는다. 민감 설정/토큰/계정 원문을 리뷰 자료에 넣지 않는다. 커밋·push·DB 변경·배포를 수행하지 않았다.
