# 개인지식 통합관리 Agent

업무 메일과 교육 자료에서 사실을 찾아 원문 근거와 함께 답합니다. 명시적으로 요청하면 텍스트 노트를 세션에 적재하거나 Notion 게시 미리보기를 반환합니다. 시연 데이터는 합성입니다.

## 구조와 핵심 결정

1. 검색 순위와 답변 가능 여부를 나눕니다. 후보에 문서가 있어도 질문의 각 속성을 뒷받침하는 구절이 없으면, 생성 호출 전에 코드가 검색을 종료합니다.
2. 도구는 한 에이전트에서 실행합니다. 실제 모델 모드에서는 ReAct가 도구를 선택하고 요청 정책이 부작용 가능 작업을 제한합니다. 게시 단계는 미리보기입니다.

`POST /query` → 입력 검사 → 도구 선택 → 검색 및 근거 판정 / 적재 / 게시 미리보기 → 출력 검사 → `answer`, `contexts`, `trace`

| Day | 적용 패턴과 코드 위치 |
|---|---|
| 1 | Pydantic API 계약과 LCEL 구조화 답변 · `src/query/api.py`, `src/query/agent.py`의 `_answer`, `src/query/schemas.py`의 `QueryResponse`와 `GroundedAnswer` |
| 2 | RAG: BM25, Bedrock 모드의 Titan·Chroma 순위 결합, 속성별 근거 검사 · `src/notes/retriever.py`의 `rank`, `evidence` |
| 3 | 단일 `create_agent`의 ReAct 도구 선택 · `src/query/agent.py`의 `_invoke_tool` |
| 4 | 검색·적재·게시 미리보기 도구 · `src/notes/tools.py` |
| 5 | 입력·출력 가드레일과 문서 지시 필터 · `src/guardrails/policy.py`, `src/query/agent.py`의 `query` |
| 7 | Trace, RAGAS, LLM-as-Judge · `TraceStep`, `query`, `src/evaluation/run_eval.py`의 `llm_verdict`, `ragas_scores` |

## 제출 디렉터리

제출 디렉터리명은 `mini-pjt_본인이름/` 형식입니다. `src/agent.py`, `src/tools.py`, `src/retriever.py`에서 에이전트, 도구, 검색 구현을 가져올 수 있습니다. `evaluation/test_queries.csv`는 자체 평가와 최종 채점의 공통 입력이며, Day 9·10 결과는 같은 폴더의 평가 리포트에 있습니다.

## 실행

Python 3.14로 검수했습니다. 아래 명령은 `requirements.txt`가 있는 프로젝트 루트에서 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn src.query.api:app --host 127.0.0.1 --port 8000
```

다른 PowerShell에서 질의합니다.

```powershell
$body = @{question='오로라 랩은 언제 어디서 시작해?'} | ConvertTo-Json -Compress
$response = Invoke-WebRequest -UseBasicParsing -Uri http://127.0.0.1:8000/query -Method Post -ContentType 'application/json' -Body ([Text.Encoding]::UTF8.GetBytes($body))
[Text.Encoding]::UTF8.GetString($response.RawContentStream.ToArray()) | ConvertFrom-Json
```

기본 `local`은 규칙 라우팅·BM25·발췌 답변을 쓰며 외부 모델 호출이 없습니다. 실제 모델은 AWS 설정을 제공하고 `PKM_MODE=bedrock`을 지정합니다. `PKM_ENV_FILE`로 로컬 환경 파일을 지정할 수 있습니다. 외부 입력을 연결하기 전에는 합성 자료로 검수합니다.

```powershell
$env:PKM_MODE = 'bedrock'
$env:PKM_ENV_FILE = '../.env'
.\.venv\Scripts\python.exe -m uvicorn src.query.api:app --host 127.0.0.1 --port 8000
```

적재는 붙여넣은 본문을 세션 메모리에 반영합니다. 자료 시작 로딩은 EML·MD를 지원합니다. 파일 첨부와 실제 Gmail·Notion 연동은 후속 범위입니다.

## 평가와 회고

평가 실행기는 루프백 HTTP 서버를 새로 띄웁니다. `--output`에는 아직 없는 경로를 지정합니다.

```powershell
.\.venv\Scripts\python.exe -B -m src.evaluation.run_eval --mode local --output evaluation/local_check.md
.\.venv\Scripts\python.exe -B -m src.evaluation.run_eval --mode bedrock --env-file ../.env --skip-ragas --output evaluation/bedrock_check.md
.\.venv\Scripts\python.exe -B -m src.evaluation.run_eval --mode bedrock --env-file ../.env --ragas-only --output evaluation/ragas_check.md --details evaluation/ragas_details.json
```

- `context_recall`은 필요한 근거를 얼마나 찾았는지, `context_precision`은 유효 근거가 순위 앞쪽에 배치됐는지 평가합니다.
- `faithfulness`는 답변의 주장이 반환 근거로 뒷받침되는지, `answer_relevancy`는 답변이 질문에 관한 것인지 평가합니다. [RAGAS 지표](https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/)
- 1차 Bedrock 검색 11문항의 실측값은 `context_recall` 1.0000, `context_precision` 0.7273, `faithfulness` 0.9091, `answer_relevancy` 0.3537입니다.
- 같은 모델·심사 기준으로 Bedrock은 19/20 → 19/20, 로컬은 16/20 → 20/20이었습니다. 실행마다 서버를 새로 띄워 세션에 적재된 노트를 초기화했습니다. [1차 평가 리포트](evaluation/round1_report.md) · [2차 평가 리포트](evaluation/round2_report.md)
- 근거가 부족하면 답변 생성 전에 종료하고 확인하지 못한 항목을 표시합니다. 적재 응답은 본문을 비우고 `ingest_result`에 ID와 상태를 남깁니다. 후속 검색에서 같은 ID를 확인했으며 기존 Haiku는 빈 `contexts`를 이유로 16번을 계속 실패 처리했습니다.
- 2차 검색 지표는 네 값 모두 1차와 소수점 넷째 자리까지 동일했습니다. 2차 문항별 답변과 측정값, 기준 발췌 대조는 리포트에 있습니다.
- 새 Python 3.14.8 가상환경에 `requirements.txt`를 설치해 로컬 `POST /query` 20문항을 검증했습니다. [합성 데이터 시연 캡처](day10-demo.png)
