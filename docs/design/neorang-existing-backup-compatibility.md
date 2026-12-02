## 2026-12-02 CI 오프라인 설정 fixture 수정

서버6eab63a PR CI: 총443개에서 test_prepare_is_disabled_fresh_keys_and_no_copied_secret 1ERROR/28SKIP. scripts.test_offline은 dotenv.dotenv_values를 {}로 막는데 기존 NN prepare 테스트가 이를 통해 임시합성 설정을 읽어 Invalid common cloud settings로 실패했다. 운영 설정 검사/CI보호를 수정하지 않고 테스트의 cli.dotenv_values만 허용된 임시common/diary 두 경로의 JSON fixture 판독기로 교체한다. 출력도 JSON으로 직접 읽고 두 입력경로 호출을 검증한다. 인접 다른 endpoint 거부 테스트도 같은 판독기를 사용해 빈설정으로 인한 거짓 통과를 막는다. 기존 키생성/비밀미복사/기본비활성/덮어쓰기거부/원본보존/무MySQL assertion 유지.

과거 기본snapshot+비교patch 격리본에서 scripts.test_offline의 환경정리/파일접근/네트워크/DB 보호를 유지한 채 관련8모듈을 실행: 총68개/64PASS/4SKIP exit0. 전체443개 최신main checkout 및 PC3.14는 NOT_RUN. 다음 PC에서 원본명령 python -B -m scripts.test_offline 전체실행. 실제서버/DB/설정/인증코드/워크플로/의존성은 변경하지 않는다.

---

## 2026-12-02 main 충돌 통합 후보

최신 main은 install_common_mobile에서 app별 authenticated_owner 함수를 반환한다. 충돌4파일은 main의 내용을 그대로 보존하고 NN create_app은 반환된 owners[APP_ID]로 제품 라우터를 명시적으로 연결한다. MobileRegistration에 NN 전용 callback factory 필드를 다시 추가하지 않는다. Life Diary의 CompletedBackupStore 연결과 main의 설정 테스트 수정은 유지한다.

NN HTTP 테스트는 수동 FastAPI 조립 대신 실제 scripts.neorang_common_cloud.create_app을 사용해 인증/백업/철회 연결을 검사한다. 비교 patch로 main4파일을 복원한 이전 기본 snapshot 기반 격리본에서 68개 실행/64PASS/4SKIP 확인. 최신 main 전체 checkout 및 PC3.14 검사는 아직 NOT_RUN. 실제PG/운영검증도 이번에 실행하지 않음.

Resolve-Merge.ps1은 별도 worktree의 clean df40c78에서만 실행하고, main4파일 blob이 제공 비교본과 같을 때만 merge --no-commit을 시도한다. 예상하지 않은 충돌은 그대로 중단한다. 충돌해결 파일은 스테이징하지만 merge commit/push/DB/서버는 실행하지 않는다. 다음은 PC회귀검사와 전체 staged diff 검토다.

---

## 2026-12-02 커밋 분리 검토 현황

이 절이 현재 상태이며 아래 11월 후보 설명은 당시 이력이다. 원본 작업 폴더 branch feature/chgo-review-db9039b, HEAD db9039b. CHGO/ChurchOS 변경은 보존하고 별도 worktree에서 common auth+NN 의존성만 구성한다. app/auth0_pc.py CHGO wiring은 대상에서 제외한다.

공통 browser/mobile auth, PostgreSQL store, NN existing-layout HTTP/storage, 설정 CLI 및 필요한 SQL/합성 test fixture를 포함한다. Life Diary CLI는 NN prepare가 참조하는 명시적 설정 의존성이므로 해당 CLI/테스트를 함께 검토한다. tools/chgo_server/mock_oidc.py는 실제 CHGO 업무 연결이 아닌 합성 OIDC 테스트 도구만 포함한다. 예전 독립 owner_id/text store는 import/회귀 의존성으로 유지하지만 실제 실행 프로필은 scripts.neorang_existing_backup이다. neorang_cloud_backup.sql은 실행 중단 표식을 유지한다. 개인 PC 경로가 고정된 native rehearsal 도구는 이번 커밋 대상에서 제외한다.

검증: 업로드한 Python/SQL을 이전 기본 소스에 겹친 격리 복사본에서 unittest 8개 모듈 실행: 총68개, 64개 PASS/4개 SKIP, exit0. Python3.12 환경이며 사용자 PC3.14와 다르다. 누락된 기본 모듈은 과거 snapshot으로 보완했으므로 깨끗한 db9039b checkout 검증으로 간주하지 않는다. 새 PC worktree에서 동일 검사를 다시 실행해야 한다. 현재 추가 검토에서 native PostgreSQL/Supabase/role/DDL/DB 연결은 NOT_RUN이다.

사용자 기기 근거: Flutter PR12 main345303f 및 CI43 통과. 계정A/B 접근분리, 잘못된키 거부, 통신실패/재인증/재시도, 철회 API 응답/복원 접근거부/로컬1건보존, 새동의/새키 백업 및 중복복원0/skip1 확인. 이는 특정 개발 경로 확인이며 전체 RLS 감사/인프라 백업 물리삭제/운영 출시 판정은 아니다. 아래 과거 미완료 설명은 이 증거와 구분한다.

이 패키지는 새 worktree와 별도 feature/nn-common-backup-server-review 브랜치만 만든다. 실행 중 원본 파일/설정/서버/DB는 바꾸지 않는다. .env/비밀값/계정자료는 복사하지 않는다. SQL은 파일 복사만 하며 provision/refresh-plan/probe/serve/native 도구를 자동 실행하지 않는다. stage/commit/push도 하지 않는다. DB·인증 설계는 후속 PR 검토 대상이며 이번 패키지를 적용 승인으로 해석하지 않는다.

---

# 기존 너랑나랑 백업의 공통 PostgreSQL 인증 연결 후보

2026-11-30 KST. 사용자 제공 NN_Existing_Backup_Source_20261130-045509.zip의 mobile_backup_store.py, 003_nn_mobile_backups.sql, nn-postgres-backup-dev.md를 근거로 작성했다. 작업 대상은 D:\CHGO-VibeCodeing\JesusLife-One-API이며 업로드된 원본과 첫 cloud 패치 위에 추가하는 후보다. 다른 worktree/통합판/Flutter 파일을 변경하지 않는다. 실제 PC의 현재 Git 상태는 이 환경에서 조회하지 못했다.

## 결정 및 보존 계약

기존 jl_nn_backup.snapshots의 account_id UUID, (account_id,generation) PK, revision, envelope bytea를 보존한다. envelope는 Base64 문자열의 ASCII bytes이며 Base64를 다시 decode해서 DB에 쓰지 않는다. 기존 64..1048576 바이트 제한을 유지한다. 같은 envelope의 재전송은 원래 구현처럼 현재 revision을 반환하고 기록을 바꾸지 않는다. 다른 envelope는 base_revision이 현재 revision과 같아야 한다.

기존 deletion_fences는 삭제된 세대의 상한이다. generation <= fence인 조회/저장을 거부하고, 철회 시 fence를 GREATEST로 유지하면서 해당 세대 이하 snapshot을 삭제한다. 원본은 MySQL consent lock과 PostgreSQL 두 트랜잭션이었다. 후보는 PostgreSQL common_consents와 기존 fence/snapshot을 한 트랜잭션에 넣어 함께 commit/rollback한다. 이 차이는 의도적인 변경이다. 새로 동의할 때는 현재 generation, deletion_through, fence보다 큰 세대를 발급한다. 읽기/저장/철회/재동의는 동일 계정 advisory transaction lock 및 consent FOR UPDATE로 순서를 보장한다.

Column ACL 조사 결과 두 기존 실행 역할 모두 필요한 UPDATE 열 권한을 가진다(사용자 PC 보고). 기존 역할과 정책은 그대로 둔다. 새 전용 jl_nn_backup_runtime만 제품 백업 권한을 받고 Core 인증 역할의 제품 쓰기 권한은 확대하지 않는다. 새 RLS 정책도 서버가 검증한 account_id와 transaction-local jesuslife.account_id를 사용한다. DB credential 또는 trusted server context 자체의 유출을 방어했다는 주장은 하지 않는다.

## 새 진입점과 기본 차단

python -B -m scripts.neorang_existing_backup probe|serve. 기존 인증 설정/CA와 dedicated product connector를 재사용한다. common auth guard가 검증한 canonical account_id만 받으며 legacy MySQL이나 기존 실행 역할로 fallback하지 않는다. 로그인 전용 scripts.neorang_common_cloud serve는 그대로다. 후보의 SQL/서버를 자동 실행하지 않는다.

migrations/postgres/candidates/neorang_existing_backup_additive.sql은 기존 UUID/bytea 구조/RLS/키를 검사한 뒤 common_consents, common_backup_readiness 및 전용 역할/정책만 추가하는 검토 후보다. 기존 데이터를 변경하거나 계정 소유권을 바꾸지 않는다. 충돌 시 abort한다. 전용 역할은 NOLOGIN이며 readiness의 legacy_writers_stopped와 identity_reviewed는 false다. 기존의 독립 owner_id/text 후보 neorang_cloud_backup.sql은 이번 패치에서 명시적 오류로 중단하도록 폐기 표시한다.

## 기존 계정 도입은 별도 검증 대상

기존 snapshot 또는 fence가 있는데 common_consents가 없는 계정은 status/grant/load/save/revoke 모두 HTTP409로 차단하며 백업/키/동의를 임의 재생성하지 않는다. 신규 데이터가 없는 계정만 explicit consent로 초기화한다. snapshot의 가장 큰 generation, fence 부재, 이메일 일치, 사용자의 로그인 성공을 legacy active consent 증거로 사용하지 않는다.

기존 계정 도입 전에는 다음 근거가 필요하다.
1. 모든 legacy writer(callback/동의/삭제/스케줄러 포함)의 쓰기 중단과 drain 증거. 새 advisory lock은 legacy writer를 잠그지 못한다. 플래그만 true로 바꾸는 것은 중단 증거가 아니다.
2. 승인된 보존/복구 절차 아래 동일 시점의 MySQL mobile_consents generation/active/deletion_through 및 삭제 상태를 읽기 검증하고 PostgreSQL fence와 대조. 불명확/진행 중 삭제 상태는 차단한다.
3. legacy 계정과 common canonical account_id가 동일 UUID임을 issuer/subject 근거로 증명. 다른 UUID는 ciphertext의 계정 AAD와도 관련되므로 자동 소유권 변경/이메일 병합/재암호화를 하지 않는다.
4. 검증된 계정의 common_consents 도입 SQL과 전후 비교를 별도 검토하고 격리 DB에서 시험한다. 도입 도구/자동 import는 이번 패치에 없다. 기존 snapshot/fence는 그대로 보존한다.
5. 기존 role/policy를 포함한 grant/role membership, 미지정 context 및 다른 계정 RLS, TLS 및 runtime role 직접 연결을 검증하고 승인된 dev 프로젝트에서만 활성화한다.

실제 MySQL 접속/재가동/원본 변경 또는 개발 DB migration/adoption/role LOGIN/readiness activation을 수행하지 않았다. 준비가 되지 않으면 기존 계정 복원을 사용할 수 없으며 이것은 완료가 아닌 명시적 차단 상태다.

## 검증 및 다음 단계

Python 44개 offline PASS: 신규 호환 20개(저장소 13 + common-auth HTTP4 + runtime guard3), 기존 후보8, profile9, 앱 session boundary7. SQLite 어댑터는 실제 PostgreSQL 잠금/DDL/RLS/권한을 검증하지 않는다. 준비 플래그 차단, privileged role 거부, 오류 원문 미노출은 mock으로 검사했다. Python 구문 검사 PASS. SQL 정적 검토만 수행했고 실행 문법/권한/업그레이드 원본 불변 검증은 NOT_RUN이다.

이전 독립 owner_id/text 후보의 실제 PostgreSQL 동시성 PASS(사용자 PC 보고)는 이번 기존-layout 후보의 native 검증으로 확대하지 않는다. 이 후보의 PostgreSQL 실제 적용/동시 PUT/철회 경합/동의 이관/계정 연결/Android 복구 키 복원/운영 배포는 모두 NOT_RUN이다. Flutter는 변경하지 않았으며 이전 분석/3개 테스트 PASS와 별도다.

다음 순서: 파일 적용과 44개 검사 → 원본 003으로 만든 별도 native PostgreSQL에서 additive migration 및 원본 데이터/ACL 보존과 런타임 동시성 검증 → 기존 consent/account 근거 및 legacy 쓰기 중단 확인 → 도입 계획 검토 → 승인된 Supabase dev 적용/활성화 → 기기 백업·복원. SQL은 지금 실행하지 않는다.

기기 주의: NN_CommonAuth_Test에는 서로 다른 패키지 com.example.neorang_narang_app과 com.jesuslab.neorangnarang이 있다. 후자는 NN-Auth-PR11-Review 통합 검증판이다. callback 충돌 방지를 위해 사용자 PC에서 후자를 임시 비활성화했고 example 패키지의 로그인 성공을 확인했다. 저장소/로컬 기록을 자동 이전하거나 두 앱의 session을 복사하지 않는다. 최종 앱을 선택할 때 manifest callback과 패키지별 회귀 검증이 필요하다.


## 2026-11-30 철회 세대 재시도 보완

추가 원본 NN_Legacy_Consent_Source_20261130-071427.zip의 mobile_store.py로 확인: 과거 세대 철회는 최신 동의를 취소하지 않고 지정 세대 이하만 삭제해야 한다. 이전 호환 후보의 generation 없는 revoke는 이 계약을 보존하지 못했으므로 이번 보완이 우선한다.

기존-layout store의 revoke는 generation 필수다. HTTP DELETE /api/v1/mobile/neorang-narang/backup-consent는 {"generation":N} 본문이 필요하며 누락/불리언/0/알 수 없는 필드는 422, 미래 세대는 409로 거부한다. 현재 세대 철회는 비활성화, 과거 세대 재시도는 나중 세대의 활성 동의와 snapshot을 유지한다. fence와 deletion_through는 감소하지 않는다. fence가 최신 세대를 이미 차단한 경우에는 활성화로 응답하지 않는다. 전용 호환 store에만 적용하고 기존 독립 후보의 generation 없는 API 기본 동작은 유지한다. Flutter에는 현재 새 DELETE 호출 UI가 없으며 변경하지 않았다.

Python49개 offline PASS(기존44+신규5). HTTP에서 실제 인증 router와 호환 store를 함께 사용해 오래된 DELETE 재시도 후 새 백업 유지와 잘못된 generation의 무변경 거부를 확인했다. 실제 PostgreSQL에서 이전 버전 native 검사 PASS는 사용자 보고로 확인됐지만, 이번 수정본의 native 재검증은 아직 NOT_RUN이다. 업데이트된 tools/nn_existing_backup_native_check.py를 격리 local55440 환경에서 다시 실행해야 한다. SQL/role/권한/DB 데이터는 이번 패치에서 변경하지 않는다.

원본 API GET /consent도 mobile_status의 INSERT/UPDATE를 수행하므로 읽기 감사에 사용하지 않는다. 기존 MySQL 동의/계정 증거는 직접 read-only transaction의 SELECT로만 검증해야 한다. 이번 작업에서 MySQL 접속/기동/설정 조회/원본 변경/동의 도입/Supabase 적용을 수행하지 않았다. 기존 writer 중단 및 canonical UUID 동일성 증거가 여전히 필요하다.
