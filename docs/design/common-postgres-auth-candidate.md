# 공통 PostgreSQL 인증 저장소 후보

작성: 2026-11-22 KST. 기준: db9039b + CHGO 패치 + Cloud Auth Boundary 패치.
설계 기준: 사용자 제공 JesusLife_Server_Storage_Design_v2.6.docx.
판정: 로컬 합성 PostgreSQL 검증 PASS / 실제 클라우드 연결 NOT_RUN.

## 이번에 구현한 범위

- `app/core/postgres_common_auth.py`: 명시적 connector와 서버가 결정한 app_id를 요구하는 인증 전용 저장소. MySQL 자동 대체, jl_ld_auth 자동 대체, 메모리 대체 없음.
- `migrations/postgres/candidates/common_auth.sql`: 별도 jl_core_auth 스키마 후보. 기존 공통 계정·신원 계약을 재사용하되 앱별 로그인·세션·토큰에 FORCE RLS를 적용한다.
- `tests/test_common_postgres_auth.py`: 생성 조건·비밀정보 보호·실제 DB 계약·서명 콜백 시험.
- `tools/common_auth_rehearsal.py`: 임시 클러스터만 생성하는 검증 도구. 외부 DSN을 받지 않고 data_directory가 새 임시 경로인지 확인한 후에만 SQL을 실행한다.

SQLite 원문, 암호화 백업, 성경 콘텐츠, CHGO 입력은 이 인증 DB에 저장하지 않는다.
CHGO는 사용자 앱이 아니므로 앱 목록에는 여섯 소비자 앱만 둔다.
앱 ID 후보: neorang_narang, life_diary, jl_bible, jl_prayer, jesuslife_academy, churchos.
다른 기존 app_id에서 전환할 매핑은 실제 자료 조사 후 확정한다.

## 권한 경계

jl_core_auth_runtime은 내부 인증 브로커 전용이다. 마이그레이션 소유자가 아니고,
superuser·BYPASSRLS·CREATEDB·CREATEROLE·REPLICATION·INHERIT를 허용하지 않으며
jl_migration_owner의 MEMBER인 연결도 거부한다. 자동 커밋 연결은 거부한다.

로그인 전에는 계정이 정해지지 않아 accounts·external_identities는 공통 신원 확인용
브로커 정책을 사용한다. 이것을 사용자별 RLS 격리 완료라고 부르지 않는다.
브로커는 모든 앱의 계정 메타데이터를 처리할 수 있으므로 클라이언트나 일반 업무
라우터에 연결 객체를 제공하지 않는다. 인증 신원 생성과 인증 세션 쓰기에만 사용한다.
계정 상태 변경·외부 신원 수정·DELETE·스키마 생성은 runtime 권한에 포함하지 않는다.

login_transactions·app_sessions·session_access_tokens는 app_id로 분리한다.
app_id는 서버 저장소 생성 때 고정하며 요청 헤더로 받지 않는다.
컨텍스트는 SET LOCAL 범위이며 트랜잭션 종료 후 다음 트랜잭션에 남지 않는다.
app_bindings의 앱·클라이언트·콜백 조합은 관리자가 사전 등록하고 runtime은 읽기만 한다.
product_consents의 기존 completion-metadata 목적 호환만 제공한다. 이는 E2EE 백업,
서버 음성 처리, CHGO 개인 추천 허가가 아니다. 신규 목적 API는 별도 설계한다.

## 검증 근거

PostgreSQL 18.7, psycopg 3.3.8, Python 3.12, 임시 TCP loopback 서버.
검증 명령(이미 설치한 native PostgreSQL 바이너리만 지정):

```text
python -B tools/common_auth_rehearsal.py --native-dir <native-directory>
```

18개 시험 통과, 실패·오류·건너뜀 0. 실제 Supabase·Auth0에는 접속하지 않았다.
일반 회귀: unittest discovery 349건 실행, OK(skipped=24), 종료 코드 0.
서명 콜백은 기존 Auth0Provider와 ASGI 경로를 사용하되 HTTP 공급자는 로컬 모의
프로토콜이다. 실제 Auth0 grant·소셜 로그인·휴대폰 콜백 검증을 대체하지 않는다.

핵심 확인: 사전 등록 신원의 UUID 유지, 두 앱에서 같은 신원은 같은 계정,
교차 앱 state/cookie/token 거부, 미등록 client/callback 거부, state 만료·재사용 거부,
로그아웃 범위 분리, deletion_pending 차단, 실패한 인계 전체 롤백, 동시 로그인
한 계정 수렴, 트랜잭션 간 app 컨텍스트 소멸, 관리자·자동 커밋 연결 거부.

일반 unittest discovery에서는 DB 시험 그룹이 1개 skip된다. 이는 미실행이며
실제 DB 통과는 위 임시 서버 도구 실행 결과로만 판정한다.

## 미완료와 다음 적용 관문

1. 실제 MySQL·생명일기 격리 인증·제품 참조의 계정 ID 조사와 전환 매핑. 기존
   UUID 보존 시험은 합성 매핑에 대한 증거이며 실제 계정 이전 완료가 아니다.
2. Auth0·키·인증용 PostgreSQL 설정을 분리하는 클라우드 전용 진입점과 TLS
   verify-full·CA 검증. 현재 serve 차단은 유지한다. 이 패치는 서버를 활성화하지 않는다.
3. 실제 개발 DB 구조·역할 권한 읽기 전용 조사 후 후보 DDL 적용 계획 작성.
   이 SQL을 현재 Supabase SQL Editor에 복사해 실행하지 않는다.
4. 모바일의 일회 교환·앱별 client/return_uri·세션 갱신, 공급자 원래 ID 검증과
   내부 업무 권한 계약을 완성한다. 기존 PC callback을 소비자 앱 인증 완성으로 보지 않는다.
5. 삭제 상태 변경·취소 전용 세션·삭제 워커·목적별 동의·외부 신원 이전은 별도 구현.

실제 DB·사용자 기록·설정 변경, 기존 MySQL 삭제, 운영 배포·커밋·push는 수행하지 않았다.
