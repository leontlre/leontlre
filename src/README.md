# WORKFLOW VISION AI MVP Pipeline

"동영상/이벤트 -> 업무 명세서(AutomationSpec) -> 바이브 코딩 프롬프트 -> 자동화 코드 초안 -> 정적 검사 -> 테스트 리포트"까지 로컬에서 실제 실행 가능한 최소 파이프라인.

## 실행 방법

```bash
# 샘플 이벤트 생성 후 전체 파이프라인 실행
python -m src --sample --out out

# 직접 이벤트 JSONL 지정 후 실행
python -m src --events samples/events.jsonl --out out

# 비즈니스 분석가 답변 파일 지정 후 실행
python -m src --events samples/events.jsonl --answers answers.json --out out

# 실제 LLM 연동 (키 없으면 자동으로 stub 폴백)
python -m src --sample --llm openai --out out

# 실제 영상 프레임 분석 (민감 구간은 마스킹되어 이미지 미저장)
python -m src.samples.make_sample_video --out demo
python -m src --sample --video demo/sample_work.avi --frames --out out

# 전체 옵션 (JSON 모드 + 재생성 + OCR + Vision)
python -m src --sample --video demo/sample_work.avi --frames --ocr --vision \
  --json-mode --max-attempts 3 --out out

# 실제 화면 녹화 (명시적 확인 필요)
python -m src.record --seconds 10 --confirm --out demo --exclude 0,0,300,200

# SQLite 저장 + 승인 게이트
python -m src --sample --out out --db out/workflow.db
python -m src.approve --out out --create
python -m src.approve --out out --serve --port 8765
```

## 아키텍처

- `src/models.py`: 데이터 모델 (Event, FrameObservation, SpecStep, AutomationSpec, PromptBundle, GeneratedCode, TestReport, Question). to_dict/from_dict JSON 직렬화 지원.
- `src/event_collector.py`: 이벤트 수집 (mouse/key/window_focus/clipboard), JSONL 저장/로드, 시간순 정렬, 비밀번호 휴리스틱 (window_title 키워드 포함 시 key 마스킹 + sensitive 플래그).
- `src/llm_client.py`: LLM 클라이언트 프로토콜, OpenAI 호환 실제 클라이언트(환경변수, 재시도, 키 마스킹, JSON 모드 + 400 폴백), Stub 폴백 팩토리.
- `src/ocr_agent.py`: OCR/UI 인식 에이전트 — 언어팩 감지, Tesseract 엔진 확인, 단어/UI 요소(btn/input/label) 추출, graceful fallback.
- `src/vision_agent.py`: 멀티모달 Vision 분석 — API 모드(base64 이미지 + JSON 행동 라벨) / 규칙 기반 폴백.
- `src/recorder.py`, `src/record.py`: 데스크톱 녹화 + pynput 이벤트 훅, 제외 영역 마스킹, `--confirm` 안전장치.
- `src/approval.py`, `src/approve.py`: 승인 게이트(1회/조건부/영구), 로컬 웹 승인 UI, diff/위험 스캔.
- `src/storage/db.py`: SQLite 13개 테이블 + append-only 감사 로그(체인 해시).
- `src/qa_agent.py`: 단계 커버리지·안전요소·금지패턴 검증, 재생성 오류 되먹임.
- `src/sandbox.py`: 임시 디렉터리 격리 dry-run, 민감 env 제거, 타임아웃·킬 스위치, 승인 게이트.
- `src/code_generator.py`: 다중 파일 파싱(JSON/헤더/펜스) + 정적 검사 오류 되먹임 재생성 루프.
- `src/video_analyzer.py`: 이벤트 관찰 + `--frames` 시 cv2 실제 프레임 샘플링(OCR/diff/정렬 이벤트, 민감 구간 이미지 미저장).
- `src/process_miner.py`: 영상 관찰을 별도 단계가 아닌 `video_context`로 병합, 마스킹 프레임 제외.
- `src/process_miner.py`: 이벤트/관찰을 업무 단계로 그룹화, 반복 패턴(동일 액션 3회 이상) repeat 감지, source/confidence 부여.
- `src/business_analyst.py`: 미확인 항목(입력/출력 경로, 반복 횟수, 예외 처리)에 대한 질문 생성(P0/P1/P2) 및 답변 반영.
- `src/prompt_builder.py`: 안전 규칙(사용자 승인 게이트, dry-run, 타임아웃, 최소권한, 로그) 포함 시스템 프롬프트 + 명세 YAML 기반 유저 프롬프트 + 체크리스트.
- `src/code_generator.py`: LLMClient 프로토콜 + StubLLMClient 기본 구현, 생성 코드 파일(main.py, steps.py, config.yaml, requirements.txt, README.md) 산출.
- `src/static_check.py`: 생성 코드 정적 검사 (compile, 금지 패턴, 필수 안전 요소) -> TestReport.
- `src/pipeline.py`: 파이프라인 오케스트레이션 및 산출물 저장 (spec.yaml, questions.json, prompts.json, generated/, test_report.json, pipeline_summary.json).
- `src/__main__.py`: CLI 진입점.
- `src/samples/make_sample.py`: 샘플 이벤트 JSONL 생성기.

## 산출물

`out/` 디렉터리:

- `spec.yaml`: JSON 호환 YAML 형식의 자동화 명세
- `observations.json`: 이벤트 + 영상 관찰(프레임 메타 포함)
- `questions.json`: 비즈니스 분석가 질문 목록
- `prompts.json`: 생성된 프롬프트 번들
- `generated/`: 자동화 코드 초안 파일들
- `test_report.json`: 정적 검사 결과
- `pipeline_summary.json`: 파이프라인 실행 요약

## 한계

- LLM은 OpenAI 호환 `/chat/completions`만 지원(키 필요, 없으면 Stub 폴백). JSON 모드는 모델이 미지원하면 자동 폴백.
- OCR은 pytesseract **+ Tesseract 바이너리**가 모두 있어야 동작. 현재 래퍼만 설치되어 `ocr_status.available=false`. 한글 언어팩(`tesseract-ocr-kor`)도 별도 설치 필요.
- 민감 프레임은 분석 대상에서 제외되므로 로그인 화면의 UI 단서는 이벤트에서만 얻는다.
- 자동화 코드는 생성·정적검사까지만 하고 실제 실행은 하지 않는다(승인 게이트 미연결).

## 다음 단계

자세한 WBS는 [`../docs/03_2단계_구현계획.md`](../docs/03_2단계_구현계획.md) 참조.

- ✅ T1 생성 품질, ✅ T2 OCR·UI, ✅ T3 Vision, ✅ T4 녹화 훅, ✅ T5 승인, ✅ T6 SQLite
- ✅ T7 QA·샌드박스, ✅ T8 파일럿(엑셀→웹) — MVP 파이프라인 전체 완료
- 다음: 실제 키/엔진 실측, 실화면 녹화, 실데이터 파일럿
