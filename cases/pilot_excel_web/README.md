# 파일럿: 엑셀 → 웹 데이터 입력 → 엑셀 저장

T1~T7 파이프라인을 한 시나리오로 검증하는 1차 파일럿 케이스입니다.

## 시나리오

사용자가 매일 수행하는 다음 업무를 녹화했다고 가정합니다.

1. 엑셀 파일(`상품관리.xlsx`)을 연다.
2. 데이터 범위를 복사한다.
3. 거래처 웹사이트에 로그인한다(비밀번호 입력은 마스킹).
4. 검색 조건을 입력하고 조회한다.
5. 조회 결과를 복사한다.
6. 엑셀에 붙여넣는다.
7. `Ctrl+S`로 저장한다.

수동 기준 시간: **약 30분/일**.

## 실행

```bash
python -m cases.pilot_excel_web.run_pilot
# 또는 출력 위치 지정
python -m cases.pilot_excel_web.run_pilot --out C:/tmp/pilot_out
```

`src`를 import하므로 프로젝트 루트에서 실행하세요.

## 산출물

| 파일 | 내용 |
|---|---|
| `out/spec.yaml` | 추출된 업무 명세 |
| `out/questions.json` / BA 답변 반영 | 입력/출력 경로, 예외 처리 |
| `out/prompts.json` | 바이브 코딩 프롬프트 |
| `out/generated/*` | 생성 자동화 코드 |
| `out/qa_report.json` | 단계 커버리지·안전 검증 |
| `out/sandbox_result.json` | 격리 dry-run 결과 |
| `out/pilot_report.json` | 골드셋 대비 커버리지 + 합격 판정 |
| `out/pilot.db` | SQLite 저장(13 테이블 + 감사 로그) |
| `out/approvals/*` | 승인 요청/결정 이력 |

## 합격 기준

- 파이프라인 `status == success`
- 골드셋 단계 커버리지 ≥ 70%
- 정적 검사 통과
- QA P0 이슈 0건
- 감사 체인 유효

## 현재 한계 (파일럿 범위)

- LLM은 Stub(실제 API 키 없음), 코드는 dry-run만 수행한다.
- 실제 엑셀/브라우저 조작은 하지 않는다(이벤트/합성 영상 기반).
- `window_focus` 이벤트는 아직 단계로 변환하지 않아 "엑셀 열기/로그인"은 단계에 포함되지 않는다.
- 승인 없이는 샌드박스 실행이 `blocked`가 된다(의도된 동작).
