# 너랑나랑 공통 로그인 연결 백업 개발 후보

공통 인증의 기존 앱/Client/session 검증을 통과한 account_id만 제품 백업에 사용한다. Core DB 역할의 제품 쓰기 권한을 확대하지 않고 별도 PostgreSQL 역할과 FORCE RLS 제품 테이블을 사용한다. 로그인 자체는 백업 동의가 아니다. 기존 복구 키 암호화와 SQLite 복원 규칙을 유지한다.

API: /api/v1/mobile/neorang-narang/backup-consent (GET/POST/DELETE), /record-backup (GET/PUT). DELETE 동의 철회는 해당 서버 백업을 삭제한다. 현재 화면에는 별도 철회 버튼을 추가하지 않았다. PUT은 generation/revision 충돌을 거부하고 동일 요청 재시도를 허용한다. 다른 기기의 새 백업을 덮어쓰려면 기존 UI 확인을 거친다.

기본 인증 서버에는 백업을 추가하지 않는다. scripts.neorang_backup_cloud 전용 개발 진입점으로만 활성화한다. Flutter는 기존 NEORANG_DEV_LOGIN 설정과 NN_COMMON_BACKUP=true가 모두 필요하다. 앱 복귀 URI/기존 로그인 설정은 유지한다. 이전 로그인 세션으로 열린 백업 화면은 로그아웃/재로그인 이후 사용하지 못한다.

검증: Python 신규 백업 8개 + 기존 profile 9개 + 앱 세션 경계 7개, 총 24개 offline 테스트 PASS. 저장소 논리 검사는 SQLite 어댑터이며 PostgreSQL 문법/잠금/동시성/RLS 검증이 아니다. 업로드 ZIP에 tools/common_identity_audit.py가 없어 그 감사 테스트는 이 환경에서 실행할 수 없었다. 앞선 사용자 PC의 실제 감사 PASS와 구분한다. Flutter SDK 부재로 신규 Flutter 테스트/analyze/build는 NOT_RUN. 실제 PostgreSQL 적용/ACL/권한/동시성/에뮬레이터 백업 왕복은 NOT_RUN.

SQL은 migrations/postgres/candidates/neorang_cloud_backup.sql에 검토 후보로만 제공한다. 원격 DB 실행이나 계정 비밀번호 설정은 수행하지 않았다. 역할은 NOLOGIN 상태로 생성되므로 별도 승인된 자격증명 준비 전 연결할 수 없다. 적용 전 격리된 실제 PostgreSQL에서 역할/권한/FORCE RLS의 다른 owner 차단, 동시 PUT 충돌, 철회와 PUT 경합, 오류 rollback을 확인해야 한다. 공통 Core 계정/세션/기존 앱 binding을 변경하지 않는다. 이 검증 전 실제 개발 DB에 SQL을 실행하지 않는다.

후속 순서: 패치 적용 및 Python/Flutter 검사 → 실제 PostgreSQL 격리 검증 → 검토한 dev DB 적용과 전용 역할 준비 → 전용 서버 probe/serve → 동일 계정 백업/새 기기 복원/중복 복원/다른 계정 차단/로그아웃/철회 확인. 일반 사용자 배포는 별도 단계다.
