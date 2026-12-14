# WORKFLOW VISION AI — MVP 기술 설계서

| 항목 | 값 |
|---|---|
| 문서 버전 | v0.1 (MVP 설계 확정안) |
| 기준일 | 2026-12-03 |
| 개발 기간 | 12주 (1인 기준, 2인 시 8주로 단축 가능) |
| 실행 환경 | Windows 10/11 데스크톱, 단일 사용자, 로컬 우선 |
| 작성 | 빅스타 컴퍼니 프로덕트 부서 |
| 관련 문서 | 01_기획서, 03_리스크관리 (본 문서 미존재 시 참조만) |

> 설계 전제: MVP에서는 10개 에이전트를 별도 프로세스로 분리하지 않고 **하나의 백엔드(단일 FastAPI 앱) 안에서 역할별 프롬프트/파이프라인 단계로 분리**한다. 단, 향후 분리 가능하도록 모든 단계는 `RoleHandler` 인터페이스(`run(input) -> output`) 단위로 정의한다.

---

## 1. 설계 목표 / 비목표 (Goals / Non-goals)

### 1.1 Goals (MVP에서 반드시 달성)

| ID | 목표 | 정량 목표 |
|---|---|---|
| G1 | 반복 업무 녹화 → 업무 명세서(AutomationSpec) 자동 생성 | 데모 5개 업무 중 4개(80%)에서 사람이 승인 가능한 초안 생성 |
| G2 | 명세 → 바이브 코딩 프롬프트 → Python 자동화 코드 생성 | 생성 코드 컴파일 성공률 100% |
| G3 | 격리 샌드박스에서 생성 코드 테스트 후 승인 | 테스트 통과 시나리오 단계 커버리지 ≥ 90% |
| G4 | 승인된 코드를 Windows Task Scheduler로 등록·실행 | 예약 실행 성공률 ≥ 95% (20회 기준) |
| G5 | 전 과정 감사 로그 및 사용자 승인 게이트 | 민감 정보 유출 0건, 미승인 AI 전송 0건 |

### 1.2 Non-goals (MVP에서 명시적으로 하지 않는 것)

| 번호 | 비목표 | 이유 / 후속 계획 |
|---|---|---|
| N1 | 다중 사용자 / 팀 공유 / 권한 계층 | 단일 로컬 사용자 우선. Post-MVP v0.2에서 RBAC 검토 |
| N2 | 클라우드 호스팅 / 웹 SaaS | 로컬 저장 우선 원칙. 데이터 외부 전송은 사용자 승인 시에만 |
| N3 | 모든 GUI 앱 지원 | Excel, 브라우저(Chromium), 메모장 수준만 지원. 사내 전용 앱은 플러그인으로 확장 |
| N4 | 완전 무인 실행(자율 재생성·자율 배포) | 항상 사람 승인 게이트 유지. 실패 시 재생성은 횟수 제한(§10) |
| N5 | CAPTCHA / 봇 탐지 우회 | 법적·윤리 리스크. 만나면 `unknowns`에 기록하고 수동 개입 요청 |
| N6 | 비밀번호/OTP 입력 수집·재현 | 입력 이벤트 마스킹(§12). 자격증명은 OS 자격증명 저장소 참조만 |
| N7 | 실시간 스트리밍 분석 | 녹화 종료 후 배치 분석으로 단순화 |
| N8 | 모바일 / macOS / Linux | Windows 데스크톱 전용 |
| N9 | 음성 인식(STT) 기반 지시 해석 | 영상+이벤트+질문답변 3축만 사용 |
| N10 | 범용 LLM 파인튜닝 | 프롬프트 엔지니어링 +few-shot으로 충분 |

---

## 2. 요구사항 → 설계 매핑 표

| 기능 요구 | 설계 컴포넌트 | 수용 기준 (AC) |
|---|---|---|
| PC 화면 녹화 | Recorder (로컬 데스크톱 앱) | 1080p 10fps, 최대 10분, MP4+H.264, 제외 영역 적용 |
| 마우스/키보드/창이벤트 수집 | Event Collector | 이벤트 누락률 < 1%, 타임스탬프 드리프트 ≤ 50ms |
| 업무규칙 질문/답변 | BA Agent + Approval UI | 초안 생성 후 질문 3~7개, 답변 반영률 100% |
| 3축 데이터 통합 저장 | Ingest API + SQLite | recordings/events/business_rules FK 무결성 100% |
| 프레임 샘플링·OCR | Analysis Pipeline | 1fps 샘플 + 이벤트 전후 0.5s 추가 프레임, OCR 신뢰도 ≥ 0.7 |
| 프로세스/단계 추출 | Process Mining Role | 단계 순서 정확도 ≥ 85% (라벨 데이터셋) |
| 업무 명세서 생성 | Spec Builder + AutomationSpec 스키마 | 필수 필드(version/confidence/source/...) 누락 0 |
| 바이브 코딩 프롬프트 변환 | Prompt Builder | 명세 1개 → 프롬프트 1개, 변수 치환 누락 0 |
| Python/엑셀/브라우저 코드 생성 | Code Generator (Developer Role) | main.py 컴파일 성공, 금지 패턴 0 |
| 격리 테스트 | Sandbox Runner + QA Role | 별도 임시 디렉터리·가상환경, 실제 파일 미변경 |
| 사용자 승인 | Approval UI + approvals 테이블 | 승인 전 실행 불가(코드 레벨 게이트) |
| 예약 실행 | Execution Manager (Task Scheduler) | 등록/수정/삭제 API, 킬 스위치 < 2초 |
| 감사 추적 | Audit Store (audit_logs) | 주요 액션 100% 기록, 삭제 불가(append-only) |

---

## 3. 전체 아키텍처

### 3.1 아키텍처 다이어그램 (ASCII)

```
+-----------------------------------------------------------------------------------+
|                            Windows Desktop (단일 사용자)                            |
+-----------------------------------------------------------------------------------+
|                                                                                   |
|  [Recorder / 로컬 데스크톱 앱]        [Event Collector / 후킹]                       |
|   - 화면 캡처(1~10fps)                 - 마우스 좌표/클릭                            |
|   - 제외 영역 마스킹                   - 키 입력(마스킹)                             |
|   - MP4 인코딩(로컬)                   - 창 제목/포커스                              |
|   - 클립보드/파일 이벤트               - 단조 시계(QueryPerformanceCounter)          |
|            |                                    |                                  |
|            +--------- 동기화 앵커(t0) -----------+                                  |
|            v                                    v                                  |
|   +---------------------------------------------------------------------------+   |
|   |                     Ingest API (FastAPI, localhost:8765)                   |   |
|   |   POST /recordings   POST /events   POST /rules   GET /health               |   |
|   +---------------------------------------------------------------------------+   |
|                                    |                                              |
|                                    v                                              |
|   +---------------------------------------------------------------------------+   |
|   |                     SQLite (로컬 암호화 저장, SQLCipher)                    |   |
|   |   projects / recordings / events / frames / processes / steps /            |   |
|   |   specs / prompts / generated_codes / test_runs / approvals /              |   |
|   |   executions / audit_logs / business_rules                                 |   |
|   +---------------------------------------------------------------------------+   |
|                                    |                                              |
|                                    v                                              |
|   +---------------------------------------------------------------------------+   |
|   |                   Analysis & Agent Pipeline (단일 백엔드)                   |   |
|   |  RoleHandler 인터페이스: run(input: dict) -> dict                           |   |
|   |                                                                           |   |
|   |  [1] Video Analyst      : 프레임 샘플링, 장면 분할                          |   |
|   |  [2] UI Recognition     : OCR + 앱/컨트롤 식별                              |   |
|   |  [3] Process Mining      : 이벤트 정렬 → processes/steps 추출                |   |
|   |  [4] BA                 : 충분도 점수 + 질문 생성 (사용자 답변 대기)           |   |
|   |  [5] Spec Builder       : AutomationSpec 생성 (스키마 검증)                  |   |
|   |  [6] Prompt Engineer    : 바이브 코딩 프롬프트 생성                          |   |
|   |  [7] Developer          : main.py/steps/config 생성 + 정적 검사               |   |
|   |  [8] QA                 : 샌드박스 테스트, 실패 시 Developer 재생성(≤3)       |   |
|   |                                                                           |   |
|   |  AI 호출 게이트: [사용자 승인 UI] -> LLM API (전송 전 명시 동의)              |   |
|   +---------------------------------------------------------------------------+   |
|            |                        |                        |                     |
|            v                        v                        v                     |
|   +----------------+   +------------------------+   +------------------------+      |
|   |  Approval UI   |   |  Sandbox Runner        |   |  Execution Manager     |      |
|   |  (로컬 웹 UI)   |   |  (임시 dir + venv,     |   |  (Task Scheduler 등록,  |      |
|   |  - 전송 승인    |   |   드라이런, 타임아웃)   |   |   킬 스위치, 알림)      |      |
|   |  - 실행 승인    |   +------------------------+   +------------------------+      |
|   +----------------+                                          |                    |
|            |                                                  v                    |
|            +--------------------> Audit Store <----------------+                    |
|                              (append-only JSONL + DB)                              |
+-----------------------------------------------------------------------------------+
```

### 3.2 컴포넌트 책임 표

| 컴포넌트 | 책임 | 입력 | 출력 | 분리 확장 포인트 |
|---|---|---|---|---|
| Recorder | 화면 캡처·인코딩·제외 영역 마스킹 | 사용자 녹화 시작/종료 | MP4 + `recording_id` | 캡처 백엔드 교체(DXGI→GDI) |
| Event Collector | 마우스/키보드/창전환/클립보드/파일 이벤트 수집 | OS 후킹 스트림 | 정규화 이벤트 JSON | 후킹 라이브러리 교체 |
| Ingest API | 업로드 검증·DB 저장·동기화 앵커 기록 | 녹화 파일 + 이벤트 배치 | `recording_id`, `event_id` | REST→gRPC |
| Analysis Pipeline | 프레임 샘플링→OCR→이벤트 정렬→프로세스 추출 | recording + events | `frames[]`, `processes[]` | 각 단계를 RoleHandler로 분리 |
| Spec Builder | AutomationSpec 생성·스키마 검증·confidence 산출 | processes + rules + events | AutomationSpec(YAML/JSON) | 스키마 버전 관리 |
| Prompt Builder | 명세→바이브 코딩 프롬프트 변환 | AutomationSpec | PromptRecord | 템플릿 레지스트리 |
| Code Generator | 코드 파일 생성·정적 검사 | Prompt + Spec | 파일 트리 + 검사 결과 | 언어/프레임워크 플러그인 |
| Sandbox Runner | 격리 실행·드라이런·타임아웃·결과 캡처 | 생성 코드 + fixtures | test_runs + diff | Docker(Post-MVP) |
| Approval UI | 전송 승인·실행 승인·unknowns 답변 | 대기 작업 큐 | approvals 레코드 | 웹→네이티브 |
| Execution Manager | Task Scheduler 등록/실행/중단/롤백 | 승인된 코드 | executions + 알림 | 스케줄러 교체 |
| Audit Store | 주요 액션 append-only 기록 | 전 컴포넌트 이벤트 | audit_logs | SIEM 연동 |

> **인터페이스 계약**: 모든 역할은 `class RoleHandler: def run(self, input: dict, ctx: PipelineContext) -> dict` 를 구현하며, 입력/출력은 JSON 스키마로 검증한다. MVP에서는 `LocalRoleDispatcher`가 순차 실행하지만, v0.2에서 `ProcessRoleDispatcher`로 교체 가능하도록 상태는 DB에만 둔다(인메모리 의존 금지).

---

## 4. 데이터 모델 (SQLite DDL)

> SQLCipher로 AES-256 암호화. 키는 Windows DPAPI로 사용자 계정에 바인딩(§12). 아래 DDL은 실제 실행 가능한 SQLite 문법.

```sql
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

-- 프로젝트: 녹화 세션의 최상위 단위
CREATE TABLE projects (
    project_id      TEXT PRIMARY KEY,              -- UUID v4
    name            TEXT NOT NULL,                 -- 사용자 지정 업무명
    description     TEXT DEFAULT '',
    created_at      INTEGER NOT NULL,              -- epoch ms
    updated_at      INTEGER NOT NULL,
    status          TEXT NOT NULL DEFAULT 'draft', -- draft|analyzing|awaiting_ba|spec_ready|approved|scheduled|running|done|failed
    owner           TEXT NOT NULL DEFAULT 'local_user'
);

-- 녹화: 영상 메타 + 동기화 앵커
CREATE TABLE recordings (
    recording_id    TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    file_path       TEXT NOT NULL,                 -- 암호화된 로컬 경로
    file_hash       TEXT NOT NULL,                 -- SHA-256 (무결성)
    duration_ms     INTEGER NOT NULL,
    fps             REAL NOT NULL DEFAULT 10.0,
    width           INTEGER NOT NULL,
    height          INTEGER NOT NULL,
    anchor_wall_ms  INTEGER NOT NULL,              -- t0: 녹화 시작 벽시계(epoch ms)
    anchor_video_ms INTEGER NOT NULL DEFAULT 0,    -- t0 대응 영상 타임스탬프
    exclude_regions TEXT NOT NULL DEFAULT '[]',    -- JSON: [{x,y,w,h}]
    created_at      INTEGER NOT NULL
);
CREATE INDEX idx_recordings_project ON recordings(project_id, created_at);

-- 이벤트: 마우스/키보드/창전환/클립보드/파일 (3축 중 Interaction)
CREATE TABLE events (
    event_id        TEXT PRIMARY KEY,
    recording_id    TEXT NOT NULL REFERENCES recordings(recording_id) ON DELETE CASCADE,
    seq             INTEGER NOT NULL,              -- 녹화 내 단조 증가 순번
    t_ms            INTEGER NOT NULL,              -- 녹화 시작 기준 상대 ms (동기화 기준)
    wall_ms         INTEGER NOT NULL,              -- 벽시계 epoch ms
    type            TEXT NOT NULL,                 -- mouse_move|mouse_click|mouse_scroll|key_down|key_up|window_focus|clipboard|file
    payload         TEXT NOT NULL,                 -- JSON: 이벤트별 페이로드(§5)
    window_title    TEXT,                          -- 이벤트 발생 시 포커스 창 제목
    masked          INTEGER NOT NULL DEFAULT 0,    -- 1=민감 마스킹 적용
    src             TEXT NOT NULL DEFAULT 'event_collector'
);
CREATE INDEX idx_events_rec_time ON events(recording_id, t_ms);
CREATE INDEX idx_events_type ON events(recording_id, type);

-- 프레임: 샘플링된 프레임 + OCR 결과
CREATE TABLE frames (
    frame_id        TEXT PRIMARY KEY,
    recording_id    TEXT NOT NULL REFERENCES recordings(recording_id) ON DELETE CASCADE,
    t_ms            INTEGER NOT NULL,              -- 영상 타임스탬프(이벤트와 동일 좌표계)
    file_path       TEXT NOT NULL,                 -- 추출 프레임 경로
    ocr_text        TEXT,
    ocr_confidence  REAL,                          -- 0.0~1.0
    detected_apps   TEXT DEFAULT '[]',             -- JSON: ["Excel","Chrome"]
    ui_elements     TEXT DEFAULT '[]',             -- JSON: [{type,name,bbox,confidence}]
    selected        INTEGER NOT NULL DEFAULT 0     -- 1=분석에 사용된 프레임
);
CREATE INDEX idx_frames_rec_time ON frames(recording_id, t_ms);

-- 업무규칙(3축 중 Business Rule): BA 질문에 대한 사용자 답변
CREATE TABLE business_rules (
    rule_id         TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    question        TEXT NOT NULL,
    answer          TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT 'user',  -- user|default|inferred
    created_at      INTEGER NOT NULL
);

-- 프로세스: 녹화에서 추출된 업무 흐름
CREATE TABLE processes (
    process_id      TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    confidence      REAL NOT NULL DEFAULT 0.0,
    source_frames   TEXT NOT NULL DEFAULT '[]',    -- JSON frame_id[]
    source_events   TEXT NOT NULL DEFAULT '[]',    -- JSON event_id[]
    created_at      INTEGER NOT NULL
);

-- 단계: 프로세스 하위 스텝(순서 보장)
CREATE TABLE steps (
    step_id         TEXT PRIMARY KEY,
    process_id      TEXT NOT NULL REFERENCES processes(process_id) ON DELETE CASCADE,
    ordinal         INTEGER NOT NULL,              -- 1부터 시작하는 순서
    action          TEXT NOT NULL,                 -- open_app|click|type|read_cell|write_cell|navigate|download|save
    target_app      TEXT,
    target_selector TEXT,                          -- 접근성 ID / DOM selector / 좌표 JSON
    value_template  TEXT,                          -- 입력값 or 변수
    t_start_ms      INTEGER,
    t_end_ms        INTEGER,
    confidence      REAL NOT NULL DEFAULT 0.0,
    source          TEXT NOT NULL DEFAULT '{}'     -- JSON: {frame:"f12", events:["e30"]}
);
CREATE INDEX idx_steps_process_ord ON steps(process_id, ordinal);

-- 명세: AutomationSpec (§6 스키마 검증된 문서)
CREATE TABLE specs (
    spec_id         TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    version         TEXT NOT NULL,                 -- "1.0"
    doc             TEXT NOT NULL,                 -- AutomationSpec JSON 전체
    confidence      REAL NOT NULL,
    status          TEXT NOT NULL DEFAULT 'draft', -- draft|confirmed|rejected
    created_at      INTEGER NOT NULL
);
CREATE INDEX idx_specs_project ON specs(project_id, created_at DESC);

-- 프롬프트: 명세 → 바이브 코딩 프롬프트
CREATE TABLE prompts (
    prompt_id       TEXT PRIMARY KEY,
    spec_id         TEXT NOT NULL REFERENCES specs(spec_id) ON DELETE CASCADE,
    template_ver    TEXT NOT NULL,
    system_prompt   TEXT NOT NULL,
    user_prompt     TEXT NOT NULL,
    rendered        TEXT NOT NULL,                 -- LLM에 실제 전송된 텍스트
    sent_at         INTEGER,                       -- NULL=미전송(승인 전)
    approved_by     TEXT
);

-- 생성 코드: 파일 트리 + 정적 검사 결과
CREATE TABLE generated_codes (
    code_id         TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    prompt_id       TEXT NOT NULL REFERENCES prompts(prompt_id),
    version         INTEGER NOT NULL DEFAULT 1,    -- 재생성 시 증가
    root_path       TEXT NOT NULL,                 -- 로컬 격리 경로
    files           TEXT NOT NULL,                 -- JSON: [{"path","hash","bytes"}]
    static_checks   TEXT NOT NULL DEFAULT '{}',    -- JSON: {py_compile, bandit, ruff}
    created_at      INTEGER NOT NULL
);
CREATE INDEX idx_codes_project_ver ON generated_codes(project_id, version DESC);

-- 테스트 실행: 샌드박스 결과
CREATE TABLE test_runs (
    test_run_id     TEXT PRIMARY KEY,
    code_id         TEXT NOT NULL REFERENCES generated_codes(code_id) ON DELETE CASCADE,
    attempt         INTEGER NOT NULL,              -- 1..3 (Developer 재생성 횟수)
    status          TEXT NOT NULL,                 -- pass|fail|timeout|error
    step_coverage   REAL,                          -- 0.0~1.0
    output_hash     TEXT,                          -- 생성 파일 해시(SHA-256)
    stdout          TEXT,
    stderr          TEXT,
    duration_ms     INTEGER,
    started_at      INTEGER NOT NULL
);

-- 승인: 전송 승인 + 실행 승인 (이중 게이트)
CREATE TABLE approvals (
    approval_id     TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,                 -- llm_send|code_execute|schedule_register
    ref_id          TEXT NOT NULL,                 -- prompts.prompt_id / generated_codes.code_id
    decision        TEXT NOT NULL DEFAULT 'pending', -- pending|approved|rejected
    decided_by      TEXT,
    decided_at      INTEGER,
    note            TEXT DEFAULT ''
);
CREATE INDEX idx_approvals_pending ON approvals(kind, decision);

-- 실행: 스케줄 등록 및 실제 실행 이력
CREATE TABLE executions (
    execution_id    TEXT PRIMARY KEY,
    code_id         TEXT NOT NULL REFERENCES generated_codes(code_id),
    schedule_name   TEXT NOT NULL,                 -- Windows Task Scheduler 이름
    cron_expr       TEXT,                          -- 예: "0 9 * * 1-5"
    status          TEXT NOT NULL DEFAULT 'scheduled', -- scheduled|running|success|failed|killed|rolled_back
    exit_code       INTEGER,
    started_at      INTEGER,
    finished_at     INTEGER,
    log_path        TEXT
);
CREATE INDEX idx_executions_status ON executions(status, started_at);

-- 감사 로그: append-only (UPDATE/DELETE 금지 트리거)
CREATE TABLE audit_logs (
    audit_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms           INTEGER NOT NULL,
    actor           TEXT NOT NULL,                 -- user|system|role:<name>
    action          TEXT NOT NULL,                 -- record.start, llm.send, test.run, approval.decide, exec.start ...
    target_type     TEXT,
    target_id       TEXT,
    detail          TEXT NOT NULL DEFAULT '{}',    -- JSON
    prev_hash       TEXT NOT NULL DEFAULT '',      -- 체인 해시(위조 탐지)
    hash            TEXT NOT NULL                  -- SHA256(prev_hash +본문)
);
CREATE INDEX idx_audit_ts ON audit_logs(ts_ms);
CREATE TRIGGER trg_audit_no_update BEFORE UPDATE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
CREATE TRIGGER trg_audit_no_delete BEFORE DELETE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
```

---

## 5. 이벤트 스키마 (Interaction 축)

### 5.1 이벤트 예시 JSON

```json
{
  "event_id": "ev_01J9X...",
  "recording_id": "rec_01J9W...",
  "seq": 137,
  "t_ms": 45230,
  "wall_ms": 1764740001234,
  "type": "mouse_click",
  "payload": {
    "x": 812, "y": 341,
    "button": "left",
    "click_count": 2,
    "control_hint": {"role": "Button", "name": "저장", "automation_id": "btnSave"}
  },
  "window_title": "재고관리.xlsx - Excel",
  "masked": 0,
  "src": "event_collector"
}
```

유형별 `payload` 규격:

| type | payload 필드 | 비고 |
|---|---|---|
| `mouse_move` | `{x, y}` | 50ms 이상 이동 시에만 기록(샘플링) |
| `mouse_click` | `{x, y, button, click_count, control_hint}` | 좌표 + 접근성 힌트 동시 기록 |
| `mouse_scroll` | `{x, y, delta, direction}` | |
| `key_down` / `key_up` | `{key, code, text, masked}` | `text`는 마스킹 시 `null` |
| `window_focus` | `{hwnd, process, title, is_new}` | 창 전환 앵커 |
| `clipboard` | `{op: copy|paste, length, hash, masked}` | 내용은 해시만, 원문 미저장 |
| `file` | `{op: create|modify|delete|open, path, size_delta}` | 경로는 상대경로로 정규화 |

### 5.2 타임스탬프 동기화 방식

- Event Collector는 `QueryPerformanceCounter`(단조 시계)로 이벤트 시각을 기록하고, 녹화 시작 순간의 벽시계 `anchor_wall_ms`와 영상 프레임 0의 `anchor_video_ms`를 함께 저장한다.
- 모든 이벤트의 내부 기준은 **상대 ms** `t_ms = event_qpc - start_qpc` 이며, 영상 프레임 타임도 `frame_t = frame_index / fps * 1000` 으로 같은 좌표계에 매핑한다.
- 드리프트 보정: 녹화 중 매 60초마다 앵커를 재측정하여 `drift = (wall_now - wall_anchor) - t_ms` 를 계산하고, `|drift| > 50ms` 이면 events 테이블의 `wall_ms`만 보정(영상 타임은 불변)하고 `audit_logs`에 `clock.drift_corrected` 기록.
- 정렬 규칙: 프레임 `t_ms` 기준 ±250ms 윈도우 안의 이벤트를 해당 프레임에 붙인다(Step 추출 시 사용).

---

## 6. AutomationSpec 스키마

### 6.1 스키마 (JSON Schema 요약)

```yaml
AutomationSpec:
  type: object
  required: [version, name, confidence, source, steps, unknowns, exceptions, verification, security_flags]
  properties:
    version: {type: string, example: "1.0"}
    name:    {type: string}
    confidence: {type: number, minimum: 0, maximum: 1}
    source:                          # 근거 추적(3축)
      type: object
      required: [frames, events, answers]
      properties:
        frames:   {type: array, items: {type: string}}   # frame_id[]
        events:   {type: array, items: {type: string}}   # event_id[]
        answers:  {type: array, items: {type: string}}   # rule_id[]
    preconditions:  {type: array, items: {type: string}}
    inputs:         {type: array, items: {type: object}} # {name,type,default,required}
    steps:
      type: array
      minItems: 1
      items:
        type: object
        required: [id, order, action, target, confidence, source]
        properties:
          id:         {type: string}
          order:      {type: integer, minimum: 1}
          action:     {enum: [open_app, read_file, read_cell, write_cell, type_text, click, navigate, download, save, transform, send_request]}
          target:     {type: object}  # {app, selector, strategy}
          strategy:   {enum: [api, ui_automation, dom, image], description: "기술 선택 우선순위"}
          value:      {type: string, description: "리터럴 또는 {{변수}}"}
          confidence: {type: number}
          source:     {type: object}  # {frame, events}
    unknowns:       {type: array, items: {type: object}} # {question, priority, blocking, answer}
    exceptions:     {type: array, items: {type: object}} # {condition, action}
    verification:
      type: object
      required: [step_coverage_target, expected_outputs]
      properties:
        step_coverage_target: {type: number, example: 0.9}
        expected_outputs:     {type: array, items: {type: object}} # {kind, count, hash}
        timeout_ms:           {type: integer, example: 60000}
    security_flags:
      type: object
      properties:
        requires_credentials: {type: boolean}
        sensitive_regions:    {type: array}
        external_transfer:    {type: boolean}
        captcha_detected:     {type: boolean}
```

### 6.2 예시 (실제 YAML)

```yaml
version: "1.0"
name: "일일 재고 엑셀 → 사내 시스템 업로드"
confidence: 0.86
source:
  frames: ["fr_012", "fr_031", "fr_058"]
  events: ["ev_137", "ev_142", "ev_205"]
  answers: ["rule_003"]
preconditions:
  - "Excel이 설치되어 있을 것"
  - "사내 시스템 URL은 config.yaml의 base_url 사용"
inputs:
  - {name: source_file, type: path, default: "./data/inventory.xlsx", required: true}
  - {name: report_date, type: date, default: "{{today}}", required: false}
steps:
  - id: s1
    order: 1
    action: open_app
    target: {app: "Excel", selector: "workbook:inventory.xlsx", strategy: ui_automation}
    strategy: ui_automation
    value: "{{source_file}}"
    confidence: 0.95
    source: {frame: "fr_012", events: ["ev_101"]}
  - id: s2
    order: 2
    action: read_cell
    target: {app: "Excel", selector: "Sheet1!B2:B100", strategy: ui_automation}
    strategy: ui_automation
    value: "재고수량"
    confidence: 0.88
    source: {frame: "fr_031", events: ["ev_137"]}
  - id: s3
    order: 3
    action: click
    target: {app: "Chrome", selector: "role=button[name='업로드']", strategy: dom}
    strategy: dom
    value: ""
    confidence: 0.81
    source: {frame: "fr_058", events: ["ev_205"]}
  - id: s4
    order: 4
    action: send_request
    target: {app: "내부API", selector: "POST /api/inventory", strategy: api}
    strategy: api
    value: "{{rows}}"
    confidence: 0.72
    source: {frame: "fr_058", events: ["ev_210"]}
unknowns:
  - question: "업로드 실패 시 재시도 횟수는?"
    priority: 1
    blocking: false
    answer: "3회, 5초 간격"
exceptions:
  - {condition: "HTTP 401", action: "중단하고 사용자 알림 (자격증명 재입력)"}
  - {condition: "파일 없음", action: "즉시 종료, 코드 2 반환"}
verification:
  step_coverage_target: 0.9
  expected_outputs:
    - {kind: api_call, count: 1, hash: null}
    - {kind: log_line, count: 4, hash: null}
  timeout_ms: 60000
security_flags:
  requires_credentials: true
  sensitive_regions: ["우측 상단 계정 패널"]
  external_transfer: false
  captcha_detected: false
```

> 검증 규칙: `jsonschema.validate(doc, spec_schema)` 통과 + `confidence >= 0.7` + `blocking unknown == 0` 일 때만 `status=confirmed` 전환.

---

## 7. AI 파이프라인 단계별 프롬프트 설계

| 역할(Role) | 입력 | 출력 JSON 스키마 | 실패 시 동작 |
|---|---|---|---|
| **Video Analyst** | recording.file_path, fps | `{segments:[{t_start,t_end,scene_label,frame_ids}], keyframes:[]}` | 샘플링 재시도(1fps→2fps), 실패 시 이벤트만으로 분석 진행 |
| **UI Recognition** | frames[].ocr_text, ui_elements | `{apps:[], controls:[{type,name,selector,confidence}], sensitive_hits:[]}` | confidence<0.7 항목은 `unknowns` 후보로 이관 |
| **Process Mining** | events[], UI 결과 | `{processes:[{name,confidence,steps:[{order,action,target,source}]}]}` | 순서 모호 시 이벤트 타임 정렬 재실행, 그래도 실패 시 BA 질문 생성 |
| **BA (질문 생성)** | processes, confidence, 규칙 후보 | `{sufficiency:0~1, questions:[{question,priority,blocking,reason}]}` | sufficiency<0.7이면 질문 강제 생성, 답변 없으면 spec 확정 보류 |
| **Spec Builder** | processes + answers | `AutomationSpec`(§6 스키마) | 스키마 오류 시 Developer 아닌 Spec Builder가 자기 수정 재시도 2회 |
| **Prompt Engineer** | AutomationSpec | `{system_prompt,user_prompt,template_ver,variables:[]}` | 변수 누락 시 placeholders 자동 보완 후 재검증 |
| **Developer** | Prompt + Spec + 코드 템플릿 | `{files:[{path,content,hash}], static_checks:{...}}` | py_compile/bandit 실패 시 최대 3회 재생성(§10) |
| **QA** | generated_codes, fixtures | `{status,step_coverage,output_hash,stderr,diff}` | fail 시 Developer에 `stderr` 피드백 전달, 3회 초과 시 사람 개입 |

### 7.1 BA 충분도 점수 + 질문 우선순위 규칙

```
sufficiency = 0.30*avg(step_confidence)
            + 0.25*(1 - unknown_step_ratio)
            + 0.20*(has_expected_output ? 1 : 0)
            + 0.15*(has_exception_rule ? 1 : 0)
            + 0.10*(strategy_decided_ratio)

질문 우선순위 점수 priority_score =
    5*blocking + 3*(step_confidence < 0.6) + 2*(영향받는 step 수 >= 2)
    + 1*(보안 플래그 연관)

규칙:
- sufficiency >= 0.85 : 질문 없이 spec 확정 제안
- 0.70 <= sufficiency < 0.85 : priority_score 상위 3개 질문 (blocking 우선)
- sufficiency < 0.70 : 상위 7개 질문 + "업무 재녹화 권장" 안내
- blocking=true 질문은 답변 전까지 Spec Builder 호출 금지(하드 게이트)
```

---

## 8. 프롬프트 변환 템플릿

### 8.1 프롬프트 엔지니어 → 바이브 코딩 프롬프트 (시스템/유저 골격)

```
[SYSTEM]
당신은 "WORKFLOW VISION AI"의 Prompt Engineer입니다.
입력으로 받은 AutomationSpec을 사람이 바로 복사해 바이브 코딩 도구에 넣을 수 있는
단일 실행 프롬프트로 변환하세요.

규칙:
1. 반드시 아래 5개 섹션을 순서대로 포함: 목적 / 입력 / 단계 / 제약 / 검증.
2. 변수는 {{변수명}} 형태로만 표기하고, spec.inputs에 없는 변수는 만들지 마세요.
3. 자동화 기술 우선순위를 명시: 공식API > UI Automation/접근성 > 브라우저DOM(Playwright) > 이미지/좌표.
4. 비밀번호/OTP/민감정보는 절대 코드에 하드코딩하지 말고 환경변수 참조로 표기.
5. 좌표 클릭은 마지막 수단이며, 사용 전 주석으로 "accessibility 우선 시도함"을 남기게 하세요.
6. 출력은 JSON 객체 {"system_prompt":..., "user_prompt":..., "template_ver":"1.0"}만 허용.

[USER]
AutomationSpec:
{{spec_json}}

사용자 답변(업무규칙):
{{answers_json}}

민감 제외 영역: {{exclude_regions}}
목표 파일 구조: main.py, steps/*.py, config.yaml, requirements.txt, README.md
```

### 8.2 Developer Agent 시스템 프롬프트 골격

```
[SYSTEM]
당신은 Windows 환경 Python 자동화 코드를 생성하는 Developer입니다.
다음 파일 트리를 정확히 생성하세요:
  main.py                  # 진입점, ApprovalGate.check() 호출 필수
  steps/{step_id}.py       # 단계별 함수, def run(ctx) -> dict
  config.yaml              # base_url, timeout_ms, paths
  requirements.txt         # openpyxl, playwright, pywinauto, pyyaml
  README.md                # 실행/중단/롤백 방법

안전 가드(모두 코드에 포함):
- main.py 시작 시 ApprovalGate.check(code_id) 통과 못 하면 exit(3)
- DRY_RUN 환경변수=1이면 실제 쓰기/전송을 건너뛰고 로그만 출력
- 각 단계에 timeout_ms 적용, 초과 시 TimeoutError
- 자격증명은 os.environ 참조, 리터럴 금지

정적 검사 통과 조건: py_compile OK, bandit high/medium 0건, ruff E/F 0건.

[USER]
prompt: {{rendered_prompt}}
spec: {{spec_json}}
previous_error: {{previous_stderr}}   # 재생성 시에만, 최초 빈 문자열
attempt: {{attempt}}/3
```

---

## 9. 코드 생성 전략

### 9.1 생성 파일 템플릿 구조

```
<generated_root>/
├── main.py                 # 진입점: config 로드 → ApprovalGate → steps 순차 실행 → 결과 요약
├── steps/
│   ├── s1_open_excel.py
│   ├── s2_read_cells.py
│   ├── s3_click_upload.py
│   └── s4_send_request.py
├── config.yaml             # base_url, timeout_ms, retry, paths, dry_run
├── requirements.txt        # openpyxl>=3.1, playwright>=1.40, pywinauto>=0.6, pyyaml>=6
├── fixtures/               # 테스트용 가짜 데이터(실데이터 금지)
│   └── sample_inventory.xlsx
└── README.md               # 실행: python main.py / 중단: kill_switch 파일 생성
```

`main.py` 핵심 골격(발췌):

```python
import os, sys, yaml, signal
from approval_gate import ApprovalGate

def main():
    cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
    code_id = cfg["code_id"]
    if not ApprovalGate.check(code_id):     # 승인 게이트(하드)
        sys.exit(3)                         # 3 = not approved
    dry = os.getenv("DRY_RUN") == "1"
    ctx = {"dry_run": dry, "config": cfg}
    for step in load_steps(cfg):            # steps/*.py를 order대로
        with timeout(cfg["timeout_ms"]):
            ctx.update(step.run(ctx))
    write_summary(ctx)                       # audit_logs로 전송
    return 0

if __name__ == "__main__":
    sys.exit(main())
```

### 9.2 안전 가드 (필수 포함)

| 가드 | 구현 | 위반 시 동작 |
|---|---|---|
| 승인 게이트 | `ApprovalGate.check(code_id)`가 approvals 테이블 조회 | `exit(3)`, audit 기록 |
| 드라이런 | `DRY_RUN=1` → 쓰기/전송 함수가 로그만 | 실제 파일/API 변경 0건 |
| 타임아웃 | 단계별 `timeout_ms`(기본 60,000ms), 전역 300,000ms | `TimeoutError` → 실패 종료 |
| 접근성 우선 | `strategy` 순서 api→ui_automation→dom→image 강제 | image 사용 시 주석+승인 필요 |
| 자격증명 | `os.environ["SVC_TOKEN"]`만 허용, 리터럴 탐지 시 생성 거부 | bandit/Custom rule 차단 |
| 킬 스위치 | 실행 디렉터리의 `STOP` 파일 존재 시 다음 단계 전 중단 | `exit(130)`, status=killed |

### 9.3 정적 검사 단계 (생성 직후, 실행 전)

```
1) python -m py_compile main.py steps/*.py        # 문법
2) bandit -r . -ll                                # high/medium → 0건 필수
3) ruff check . --select E,F                      # 0건 필수
4) 커스텀 스캔: (password|token|secret)\s*=\s*['"]  # 리터럴 자격증명 차단
5) 스키마 검증: 생성 파일 해시를 generated_codes.files에 기록
→ 하나라도 실패 시 test_runs 생성 전에 Developer 재생성 트리거
```

---

## 10. 테스트 / 검증 설계

### 10.1 테스트 데이터 원칙

- **실데이터 금지**: 실제 재고파일/고객명/계정정보는 녹화에서도 제외 영역 처리, fixtures는 합성 데이터만 사용.
- 합성 예: `CUSTOMER_0001~0100`, 금액은 deterministic seed(42)로 생성, 파일명에 `date`만 포함.
- 외부 시스템은 **로컬 목 서버**(FastAPI, `127.0.0.1:9999`)로 대체. 실제 사내 URL 호출은 드라이런에서 차단.

### 10.2 비교 기준

| 기준 | 계산 | 통과 조건 |
|---|---|---|
| 단계 커버리지 | 실행된 step 수 / spec.steps 수 | ≥ 0.90 |
| 출력 파일 해시 | 생성 파일 SHA-256 == 기대 해시(고정 fixture) | 완전 일치 |
| 건수 | API 호출 수 / 로그 라인 수 == expected_outputs.count | 완전 일치 |
| 종료 코드 | main.py exit code | 0 |
| 부작용 0건 | 테스트 전후 워킹디렉터리 diff(실제 경로) | 변경 0 |

### 10.3 pytest 구조

```
tests/
├── conftest.py            # tmp_path fixture, 목 서버, STOP 파일 정리
├── test_static.py         # py_compile/bandit/ruff 결과 검증
├── test_steps.py          # 단계별 단위 테스트(parametrize spec.steps)
├── test_integration.py    # main.py 드라이런 E2E, 해시/건수 비교
└── test_guard.py          # 승인 미게이트 시 exit(3), STOP 파일 시 exit(130)
```

### 10.4 Developer 재생성 루프

```
max_attempts = 3
for attempt in 1..3:
    code = Developer(prompt, spec, previous_stderr=last_error).run()
    if static_checks_fail: last_error = static_report; continue
    result = SandboxRunner.run(code, dry_run=True)
    if result.status == "pass": break
    last_error = result.stderr + coverage_gap_summary
else:
    상태 = failed, Approval UI에 "3회 재생성 실패 - 수동 개입 요청" 알림
종료조건: pass OR attempt==3 OR 사람이 "중단" 클릭
```

---

## 11. 실행 / 스케줄링

### 11.1 Windows Task Scheduler 등록 방식

```powershell
# 승인 후에만 호출 (Execution Manager가 생성)
$action = New-ScheduledTaskAction `
  -Execute "python" `
  -Argument "C:\wvai\runs\<code_id>\main.py" `
  -WorkingDirectory "C:\wvai\runs\<code_id>"
$trigger = New-ScheduledTaskTrigger -Daily -At "09:00"
$settings = New-ScheduledTaskSettingsSet `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
  -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5)
Register-ScheduledTask `
  -TaskName "WVAI_<project_id>_<code_id>" `
  -Action $action -Trigger $trigger -Settings $settings -Force
# 등록 결과를 executions(schedule_name, cron_expr)에 저장
```

- 등록 전 반드시 `approvals.kind='schedule_register'` 승인 확인.
- 작업 이름은 `WVAI_` 접두사로 네임스페이스 분리, 사용자 기존 작업과 충돌 방지.
- 조회/수정/삭제는 `schtasks /Query /TN`, `/Delete /F` 로 Execution Manager가 관리.

### 11.2 실행 전 체크리스트

1. `approvals.code_execute = approved` 확인 (없으면 `exit(3)`).
2. `generated_codes.static_checks` 모두 pass.
3. 마지막 `test_runs.status == pass`.
4. `security_flags.external_transfer`가 true면 전송 승인 별도 확인.
5. 자격증명 환경변수 존재 확인(값은 로그에 출력 금지).
6. `STOP` 파일 없음 확인.

### 11.3 롤백 / 중단 / 로그·알림

- **킬 스위치**: 실행 디렉터리의 `STOP` 파일 생성 → 다음 단계 전 검사 → `exit(130)`, `executions.status=killed`. 프로세스 강제 종료는 `taskkill /PID` 백업 경로(2초 내).
- **롤백**: 단계별 `before_state` 스냅샷(파일 해시, API 호출 로그) 저장 → 실패 시 `rollback.py`가 역순 복원. 복원 불가 작업(외부 API 전송)은 `exceptions`에 명시하고 수동 복구 안내.
- **로그**: `executions.log_path`에 JSONL(단계 시작/종료, 소요시간, 해시). audit_logs에 `exec.start/end`, `exec.killed` 기록.
- **알림**: 로컬 토스트(Windows Notification) + 선택적 이메일(승인된 주소만). 실패·중단 시 즉시, 성공 시 요약 1건.

---

## 12. 보안 설계 구체화

| 항목 | 구체적 설계 |
|---|---|
| 녹화 제외 영역 | Recorder 설정 UI에서 사각형 영역 지정, `recordings.exclude_regions`에 JSON 저장. 캡처 단계에서 해당 픽셀을 검정 박스로 대체(인코딩 전). 기본 제외: 비밀번호 입력창, 계정 패널, 브라우저 주소창의 토큰 영역 |
| 키 입력 마스킹 | 휴리스틱: (a) 포커스 컨트롤 `IsPassword=true`(UI Automation), (b) 최근 OCR 텍스트에 "비밀번호/assword/PIN/OTP" 포함, (c) 입력 문자 연속 6자 이상 + 특수문자. 해당 시 `payload.text=null, masked=1` |
| 전송 전 승인 UI | LLM 전송 전 화면에 표시: ① 전송 대상(API 엔드포인트) ② 전송 데이터 목록(프레임 수/OCR 텍스트 길이/이벤트 수 — 원문은 접기) ③ 제외 영역 적용 여부 ④ "전송/취소" 버튼. `approvals.kind='llm_send'` 기록 후에만 API 호출 |
| 암호화 / 키 관리 | SQLCipher AES-256, 키는 DPAPI(`CryptProtectData`)로 사용자 계정 바인딩 → `C:\Users\<user>\AppData\Local\WVAI\key.bin`. 키 파일 ACL은 현재 사용자만. 영상/프레임 파일도 동일 키로 암호화 |
| 보존기간 / 삭제 | 기본 보존 30일. 만료 시 Recorder가 `recording`·`frames` 물리 삭제 + DB 행 삭제(audit_logs는 유지). 사용자가 "모든 데이터 삭제" 시 키 폐기 → 복구 불가(확인 다이얼로그 2단계) |
| 감사 로그 항목 | `record.start/stop`, `ingest.accept`, `llm.send`(전송 승인 ID 포함), `spec.confirm`, `test.run`, `approval.decide`, `code.generate`, `exec.start/end/killed`, `data.delete`, `clock.drift_corrected`. 각 항목에 `ts_ms, actor, action, target_id, detail(해시 포함), hash 체인` |
| 무결성 | audit_logs 해시 체인(이전 해시 + 본문)으로 변경 탐지. 트리거로 UPDATE/DELETE 차단 |
| 네트워크 | LLM 호출은 승인된 엔드포인트 화이트리스트만. 목 서버/외부 URL은 드라이런에서 차단 |

---

## 13. 12주 스프린트 계획

> 기준: **1인 개발 가정**. 2인 시 S4~S7을 병렬화하여 8주로 단축 가능(Back-end / Front-end 분담).

| 주차 | 목표 | 산출물 | DoD | 리스크 |
|---|---|---|---|---|
| S1 | 환경·스키마 확정 | SQLite DDL, 이벤트 스키마, 프로젝트 골격 | DDL 실행 성공, FK 무결성 테스트 통과 | 스키마 변경 파급 |
| S2 | Recorder + Event Collector | 녹화 MP4, 이벤트 JSON, 동기화 앵커 | 10분 녹화 드리프트 ≤ 50ms | 후킹 권한/지연 |
| S3 | Ingest API + Approval UI 골격 | FastAPI 엔드포인트, 승인 화면 | 업로드→저장 E2E, 승인 게이트 동작 | UI 지연 |
| S4 | Analysis Pipeline 1~3단계 | 프레임/OCR/프로세스 추출 | 데모 1개 프로세스 추출 성공 | OCR 정확도 |
| S5 | BA + Spec Builder | 충분도 점수, 질문 UI, AutomationSpec v1 | 스키마 검증 100%, blocking 게이트 동작 | 질문 과다 |
| S6 | Prompt Engineer + Developer | 프롬프트 템플릿, 코드 생성기 | main.py py_compile 통과 | 코드 품질 편차 |
| S7 | Sandbox Runner + QA | 드라이런, 타임아웃, 비교 로직 | fixtures로 테스트 pass 1건 | 격리 불완전 |
| S8 | Execution Manager | Task Scheduler 등록, 킬 스위치, 롤백 | 예약 실행 5회 성공 | 스케줄 권한 |
| S9 | 보안 강화 | 마스킹, 제외 영역, 암호화, 감사 체인 | 민감 데이터 0건 검출, 체인 검증 통과 | 성능 오버헤드 |
| S10 | 통합 테스트 5개 업무 | 데모 시나리오 5종, 버그 픽스 | 5개 중 4개 E2E pass | 예외 케이스 |
| S11 | KPI 측정·라벨링 | 30개 정답셋, 계산 스크립트 | KPI 계산식 검증, 기준선 도출 | 라벨 일관성 |
| S12 | 안정화·문서·인수 | README, 운영 문서, DoD 체크 | §15 체크리스트 100% | 잔여 결함 |

- **1인 가정**: 주 50시간, S5~S7이 병목(AI 프롬프트 튜닝). 버퍼는 S12에 흡수.
- **2인 가정**: Backend(S1~S4, S8~S9) / AI·Frontend(S5~S7, S10~S11) 병렬, S12 통합.

---

## 14. KPI 측정 방법론 (90% 목표의 실측)

> "90%"는 막연한 목표가 아니라 아래 계산식으로 정의한다.

### 14.1 정답 데이터셋 구축

- 표본 수: **30개 업무 시나리오**(엑셀 10, 브라우저 10, 혼합 10). 각 시나리오는 숙련자가 Operator Spec(정답 단계 시퀀스 + 기대 출력)을 작성.
- 라벨링 지침: ① 단계 경계는 "사용자 행동이 끝난 시점" 기준 ② 액션명은 spec enum 사용 ③ target은 접근성 ID 우선, 좌표는 허용 불가 ④ 모호하면 `unknown` 라벨 후 합의(2인 리뷰, 불일치는 third judge).
- 기준선(Baseline): 랜덤 프롬프트(구조 없는 자연어 요약)로 동일 30개를 실행한 결과를 기준으로 저장.

### 14.2 계산식

```
단계 정확도(Step Accuracy) = Σ|정답단계 ∩ 예측단계| / Σ|정답단계|   (30개 평균)
순서 정확도(Order Accuracy) = 정답 순서와 예측 순서가 완전히 같은 시나리오 / 30
명세 승인율(Spec Approval) = 사람이 "수정 없이 승인"한 spec / 30
코드 컴파일률 = py_compile 통과 코드 / 30
테스트 통과율 = step_coverage ≥ 0.90 & 해시 일치 & exit 0 인 케이스 / 30
종합 목표(MVP 90%) = 0.3*단계정확도 + 0.2*순서정확도 + 0.2*명세승인율
                    + 0.15*코드컴파일률 + 0.15*테스트통과율 ≥ 0.90
기준선 대비 개선 = (종합목표 - 기준선 종합) ≥ 0.30p
```

### 14.3 측정 절차

1. S11에서 30개 시나리오를 녹화(합성 데이터만) → gold spec 저장.
2. 동일 녹화를 파이프라인에 입력 → predicted spec/code 생성.
3. 위 계산식으로 스크립트 자동 계산(`scripts/measure_kpi.py`).
4. 신뢰구간: 30개에 대해 부트스트랩 1,000회, 95% CI 하한 ≥ 0.85 이상이어야 "90% 달성"으로 인정(표본 변동성 반영).
5. 기준선과 paired t-test(또는 Wilcoxon)로 유의성 확인(p<0.05).

---

## 15. MVP 완료 기준(DoD) 체크리스트

- [ ] SQLite DDL 전체 테이블(13개) 생성 + FK/인덱스/트리거 검증 완료
- [ ] Recorder가 10분 녹화 시 드리프트 ≤ 50ms, 제외 영역 마스킹 적용
- [ ] 이벤트 5종(마우스/키보드/창전환/클립보드/파일) 수집 및 스키마 검증
- [ ] 3축(영상/이벤트/규칙)이 `source` 필드로 추적 가능
- [ ] BA 충분도 점수 로직 구현 + blocking 질문 하드 게이트 동작
- [ ] AutomationSpec 스키마 검증 100%, confidence ≥ 0.7 파일만 확정
- [ ] 프롬프트 템플릿 2종 이상(시스템/유저) 버전 관리
- [ ] 생성 코드 py_compile 100%, bandit high/medium 0건
- [ ] 샌드박스 드라이런에서 실제 파일/외부 시스템 변경 0건
- [ ] 단계 커버리지 ≥ 0.90, 출력 해시/건수 일치 테스트 통과
- [ ] Developer 재생성 루프 최대 3회 + 종료 조건 동작
- [ ] 승인 게이트 없이는 실행 불가(`exit(3)`) 테스트 통과
- [ ] Task Scheduler 등록/삭제 + 킬 스위치 2초 내 중단 검증
- [ ] 비밀번호 마스킹 휴리스틱 3종 동작, 민감 데이터 0건
- [ ] LLM 전송 전 승인 UI에 전송 대상/데이터 목록 표시
- [ ] audit_logs 해시 체인 무결성 검증, UPDATE/DELETE 차단
- [ ] 30개 정답셋으로 KPI 계산, 종합 ≥ 0.90 (CI 하한 ≥ 0.85)
- [ ] 5개 데모 업무 중 4개 이상 E2E 성공
- [ ] README/운영 문서/오픈이슈 문서화 완료

---

## 16. 오픈 이슈 / 결정 필요 항목

| ID | 이슈 | 결정 필요 사항 | 권장안 | 결정자 | 영향 |
|---|---|---|---|---|---|
| O1 | LLM 공급자 선택 | API 키/비용/데이터 정책 | 국내 클라우드 LLM 우선, 전송 승인 게이트 적용 | 기획+법무 | 비용·보안 |
| O2 | 후킹 라이브러리 | Windows 후킹 안정성 vs 배포 편의 | pywinauto + Win32 API 조합, 설치형 앱 | 개발 | S2 일정 |
| O3 | OCR 엔진 | 정확도 vs 로컬 실행 속도 | 로컬(Tesseract/PaddleOCR) 우선, 클라우드 미사용 | 개발 | S4 정확도 |
| O4 | 액셀 조작 방식 | openpyxl(API) vs UI Automation | 파일 직접 조회는 openpyxl, UI 상호작용만 UIA | 프로덕트 | 코드 안정성 |
| O5 | Real 사내 시스템 연동 | 목 서버 vs 실제 API | MVP는 목 서버, 실제 연동은 Phase 2 | 기획 | 검증 범위 |
| O6 | 보존기간 30일 | 사용자 기대와 법적 요구 | 기본 30일, 설정으로 7~90일 조정 | 법무 | 저장 용량 |
| O7 | 재생성 최대 횟수 | 3회 vs 5회 | 3회(비용·시간 절감), 초과 시 사람 개입 | 프로덕트 | 비용 |
| O8 | 다중 모니터 | 좌표계 복잡성 | MVP는 주 모니터만, 좌표는 모니터 ID 포함 | 개발 |_recording_ 좌표 |
| O9 | 동시 녹화·실행 | 리소스 충돌 | 녹화 중 자동화 실행 금지(단일 사용자 가정) | 운영 | 안정성 |
| O10 | 승인 UI 형태 | 웹 vs 네이티브 | 로컬 웹(localhost:8765) 우선, 추후 네이티브 | 프로덕트 | S3 일정 |

---

> 본 설계서는 MVP 범위(12주)를 기준으로 하며, 역할별 인터페이스(`RoleHandler`)를 통해 v0.2에서 멀티프로세스 에이전트 분리·다중 사용자·클라우드 확장이 가능하도록 작성되었습니다.
