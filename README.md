# WORKFLOW VISION AI

> AI가 업무를 보고, 이해하고, 자동화 프로그램까지 만들어주는 플랫폼
>
> **Show → Understand → Convert → Build → Execute**

## 한 줄 요약

사용자가 PC에서 반복 업무를 **동영상으로 촬영**하면, AI가 영상 + 클릭/키 입력 + 업무 규칙 답변을 분석해 **업무 명세서 → 바이브 코딩 프롬프트 → Python 자동화 코드**를 생성하고, 테스트·승인 후 실행한다.

## 문서 인덱스

| 문서 | 내용 | 상태 |
|---|---|---|
| [`docs/00_기획서_완성본.md`](docs/00_기획서_완성본.md) | 정리·보강된 최종 기획서 (14장 + 부록) | 완료 |
| [`docs/01_기획검토_보완.md`](docs/01_기획검토_보완.md) | 초안 비판적 검토·보완 메모 (12개 문제 P0/P1/P2) | 완료 |
| [`docs/02_MVP기술설계.md`](docs/02_MVP기술설계.md) | 12주 MVP 기술 설계(스키마/DDL/프롬프트/DoD) | 완료 |
| [`src/README.md`](src/README.md) | MVP 파이프라인 코드 실행 안내 | 완료 |
| [`docs/03_2단계_구현계획.md`](docs/03_2단계_구현계획.md) | 2-A + T1~T8 구현 보고 (MVP 전체) | 완료 |
| [`cases/pilot_excel_web/`](cases/pilot_excel_web/) | 파일럿 케이스(엑셀→웹) 실행기와 골드셋 | 완료 |

## 검증 결과

| 항목 | 결과 (1차 / 2-A) |
|---|---|
| `python -m compileall -q src` | 통과 |
| `python -m pytest -q tests/` | **8 → 17 → 27 → 35 → 44 → 50 passed** |
| `python -m cases.pilot_excel_web.run_pilot` | `passed: true` (커버리지·QA·샌드박스·감사 체인 6개 체크 통과) |
| `python -m src --sample --out out` | `status: success`, 오류 0 |
| `python -m src --sample --video demo/sample_work.avi --frames --out demo_out` | `status: success`, 프레임 15장 저장 / 민감 3장 마스킹, 단계 9개 유지 |
| 산출물 | `spec.yaml`, `observations.json`, `questions.json`, `prompts.json`, `generated/*`, `test_report.json`, `pipeline_summary.json` |
| 정적 검사 | 금지 패턴 0, `main.py` 안전 요소(--dry-run/--approve/logging) 통과 |
| 마스킹 | 로그인 키 입력 `***` + 민감 프레임 이미지 미저장 확인 |
| 실제 LLM | `LLM_API_KEY` 설정 후 `--llm openai` (키 없으면 auto→stub 폴백) |
| 생성 품질(T1) | JSON 모드(`--json-mode`), 오류 되먹임 재생성(`--max-attempts 3`) |
| OCR(T2) | `--ocr` — pytesseract 래퍼 설치됨, **Tesseract 엔진 미설치로 `available=false`** (설치 후 실측) |
| Vision(T3) | `--vision` — API 키 없으면 `heuristic` 모드로 동작 |
| 녹화(T4) | `python -m src.record --seconds 10 --confirm --out demo` (명시적 확인 필수) |
| 승인(T5) | `python -m src.approve --out out --create` → `--serve --port 8765` (미승인 실행 차단) |
| 저장(T6) | `python -m src --sample --out out --db out/workflow.db` (13 테이블 + 감사 체인) |
| QA·샌드박스(T7) | `--qa --sandbox --approvals out/approvals/decisions.jsonl` |
| 파일럿(T8) | `python -m cases.pilot_excel_web.run_pilot` |

## 핵심 구조

```text
Show      사용자가 업무 화면을 녹화 (영상 + 마우스/키보드 이벤트)
   ↓
Understand  AI가 화면·UI·행동·반복 패턴 분석
   ↓
Convert     업무 명세서(AutomationSpec) + BA Agent 질문 보완
   ↓
Build       바이브 코딩 프롬프트 → Python 자동화 코드 생성
   ↓
Execute     격리 테스트 → 사용자 승인 → 예약/수동 실행 + 감사 로그
```

## 데이터 3축 (핵심 설계 원칙)

| 축 | 내용 | 왜 필요한가 |
|---|---|---|
| Video Data | 화면 맥락·순서 | 사람이 무엇을 했는지 |
| Interaction Data | 클릭·키 입력·창 전환·시각 | 실제 동작과 좌표/단축키 |
| Business Rule Data | AI 질문에 대한 사용자 답변 | 영상으로 안 보이는 조건·예외 |

## 자동화 기술 선택 우선순위

1. 공식 API
2. 프로그램 접근성 정보 / UI Automation
3. 브라우저 DOM (Playwright)
4. 이미지 인식 / 좌표 기반

## MVP 범위

- **대상 업무**: 엑셀 반복 작업 + 웹사이트 데이터 입력 (우선)
- **기간**: 12주 (2인 기준, 1인은 +2주)
- **산출물**: 녹화 → 분석 → 명세 → 프롬프트 → 코드 → 정적검사 → 테스트 리포트까지 로컬 실행 파이프라인
- **제외**: 다중 사용자, 클라우드, 전 GUI 앱 지원, 완전 무인 실행, CAPTCHA 우회

## 빠른 시작 (코드 스캐폴드)

```bash
# 샘플 이벤트 생성 후 전체 파이프라인 실행
python -m src --sample --out out

# 직접 수집한 이벤트로 실행
python -m src --events samples/events.jsonl --out out

# 테스트
pytest -q tests/test_pipeline.py
```

> 현재 스캐폴드는 LLM/실제 영상 디코딩 없이도 동작하는 **규칙 기반 Stub**이다. 실제 멀티모달 AI·Coding Agent 연동은 `docs/02_MVP기술설계.md`의 인터페이스에 따라 단계적으로 연결한다.

## 주요 의사결정 (요약)

| 항목 | 결정 |
|---|---|
| 제품 형태 | Windows 데스크톱 중심 |
| 개발 언어 | Python 중심 |
| AI 구조 | Orchestrator + 역할별 에이전트 (MVP는 단일 프로세스 내 역할 분리) |
| 데이터 저장 | 로컬 우선 |
| 실행 | 사용자 승인 후 실행 |
| 핵심 경쟁력 | 영상 분석이 아니라 **행동 → 실행 코드로의 변환 연결 기술** |

## 착수 전 확정 필요

Competition 재조사, 개인정보 컴플라이언스 자문, 승인 UI 범위(1회/기간/조건부), KPI 기준선 측정을 위한 라벨 데이터 10건 — 자세히는 기획서 14-6 체크리스트 참조.
