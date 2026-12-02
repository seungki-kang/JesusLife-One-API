# 공통 클라우드 인증 개발 검증

2026-11-22 KST. v2.6 저장소 기준. 기존 CHGO/Cloud Boundary/Common Auth/Identity Copy 패치 위에 적용.
현재 단계: 별도 설정·서버·전체 SQL 생성 구현. 실제 Supabase/Auth0 실행 NOT_RUN.
휴대폰 SQLite·백업·CHGO 업무 연동·일반 사용자 인증 출시를 완료한 것이 아니다.

## 1. 최초 설정 준비 (DB 접속 없음)

프로젝트 루트 PowerShell:

```powershell
.\.venv\Scripts\python.exe -B -m scripts.common_auth_cloud prepare --reuse-dev-settings
.\.venv\Scripts\python.exe -B -m scripts.common_auth_cloud check
.\.venv\Scripts\python.exe -B -m scripts.common_auth_cloud build-plan
```

`.env.common-auth-cloud/settings.env`는 전용 비공개 설정이다. 기본 enabled=0.
명시적 재사용 옵션으로 `.env.auth0-pc`의 Auth0 issuer/client ID/client secret만
복사하고, `.env.churchos-supabase-dev/settings.env`의 풀러 주소·참조·인증서 경로만
복사한다. MySQL 연결 설정·비밀번호·기존 토큰 키는 복사하지 않는다.
새 인증 키는 별도로 생성한다. 과거 세션은 이전하지 않고 재로그인한다.
인증서 경로는 원래 보호 폴더를 참조하므로 기존 인증서 파일을 삭제하지 않는다.
새 설정과 생성 SQL은 기존 파일을 덮어쓰지 않는다. 파일 내용을 채팅에 보내지 않는다.

check는 설정·인증서 형식만 확인하며 실제 DB·Auth0 검증이 아니다.
생성된 `.env.common-auth-cloud/provision.sql`은 DB에 실행하지 않은 파일이다.
생성 파일에는 등록용 client ID·콜백이 있지만 비밀번호·키·Auth0 secret은 없다.

## 2. 생성 SQL의 범위와 실행 전 조건

이후 안내에서 개발 프로젝트와 기존 인증 경로 사용 여부를 확인한 뒤 실행한다.
최종 선택된 프로젝트가 jesuslife-api-dev인지 직접 확인한다. SQL Editor의 DB 이름
postgres만으로 Supabase 프로젝트 신원이 증명되는 것은 아니다.

생성 SQL은 한 트랜잭션으로 실행한다. 실행자는 postgres/BYPASSRLS/소유자 MEMBER와
필요한 역할·스키마 생성 권한을 가져야 한다. 임의 GRANT로 오류를 우회하지 않는다.

1. 공통 스키마·실행 역할이 이미 있으면 중단한다.
2. NOLOGIN·NOINHERIT·NOBYPASSRLS 전용 인증 역할을 만든다.
3. 공통 인증 스키마와 FORCE RLS를 만들고 기존 계정/신원을 복사한다.
4. 관찰한 1계정·1신원·동의0·만료 전 세션0 조건이 바뀌면 전체 취소한다.
5. 설정의 ChurchOS/client/callback 조합과 복사 검증 마커를 등록한다.
6. 일시 관리자 권한을 회수하고 commit한다. 새 실행 역할은 NOLOGIN으로 남는다.

기존 jl_ld_auth 자료와 권한·RLS를 바꾸지 않는다. 원본 세션을 폐기하거나 이전 서버를
자동 종료하지 않는다. 기존 서버가 원본에 쓰기를 계속하면 두 저장소는 달라질 수 있다.
따라서 실제 전환 전에 사용 중인 너랑나랑·생명일기 인증 진입점과 계정 참조를 확인하고
기존 개발 서버를 정지한다. 이 스키마 조사만으로 MySQL/다른 인증 자료 조사를 대체하지 않는다.

실행 중 오류이면 전체 트랜잭션을 롤백한다. SQL Editor 세션에 실패한 트랜잭션이
남으면 ROLLBACK한 뒤 원인을 확인한다. commit 후 되돌리기는 자동 DROP이 아니라
새 서버 비활성화·새 세션 폐기·원본/대상 차이 검토를 먼저 한다. 신규 쓰기가 생긴
스키마를 자동 삭제하지 않는다. 원본을 보존한다고 전체 서비스 복구가 보장되지는 않는다.

## 3. 후속 로그인 활성화 단계 (지금 자동 실행하지 않음)

SQL 실행과 계정 동일성 확인 후 전용 runtime 역할에 별도 비밀번호와 LOGIN을 설정한다.
읽기 전용 소속 계정 jl_churchos_dev_login이나 관리자 비밀번호를 재사용하지 않는다.
새 설정의 JESUSLIFE_COMMON_AUTH_ENABLED를 1로 켠다.

```powershell
.\.venv\Scripts\python.exe -B -m scripts.common_auth_cloud probe
.\.venv\Scripts\python.exe -B -m scripts.common_auth_cloud serve
```

비밀번호는 숨김 프롬프트로만 입력한다. 파일·인자·환경 변수에 DB 비밀번호를 두지 않는다.
PG* 환경 변수가 있으면 중단한다. Session pooler 5432, runtime.PROJECT_REF 사용자명,
verify-full과 CA, 5초 연결 제한을 고정한다. TLS 완화·자동 MySQL 대체 없음.
role/schema/app binding/FORCE RLS/복사 마커를 확인한 후에만 서버를 시작한다.
probe는 인증 업무 데이터를 생성하지 않으며 트랜잭션 로컬 설정과 SELECT만 실행한다.

서버 주소: http://127.0.0.1:8000/auth/cloud/ . 포트가 사용 중이면 임의로 기존 프로세스를 종료하지 않는다.
미로그인 상태 확인 401 → 테스트 계정 로그인 → 같은 주소로 복귀 → 상태 확인 200 →
로그아웃 204 → 상태 확인 401을 확인한다. 토큰·계정 ID를 UI에 표시하지 않는다.
새 쿠키 이름을 사용하고 기존 /auth/poc와 제품 업무 라우터는 등록하지 않는다.

이 단계는 ChurchOS 개발용 브라우저 인증만 제공한다. scope는 openid이며 앱 이용 권한,
교회 소속·동의·기록 전송 권한을 부여하지 않는다. 모바일 일회 교환/갱신, 실제 소셜
로그인 수단·운영 도메인·운영 키·목적별 동의는 후속 별도 검증 대상이다.

## 4. 시험 근거

```text
python -B tools/common_auth_rehearsal.py --native-dir <native-directory> --cloud-app --identity-copy
```

임시 native PostgreSQL 18.7만 사용했다. 인증 18건, 클라우드 앱/설정 9건,
전환 9건 모두 통과. cloud 로그인은 기존 공급자 검증기의 서명·nonce·PKCE 경로를
로컬 OIDC 모의 HTTP로 실행했다. 실제 Auth0 서비스 통과 증거가 아니다.
전체 생성 SQL은 비슈퍼유저 postgres 역할로 실행해 계정 보존·NOLOGIN·마커·등록 조합·재실행 거부를 확인했다.
일반 전체 회귀 355건 실행, OK(skipped=26), 종료 코드 0.
실제 Supabase 변경, 운영 배포·커밋·push 없음. PGlite 사용 없음.
