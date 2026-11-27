"""도구 라우팅, 근거 기반 답변, 정책과 실행 추적."""
from datetime import datetime, timedelta
import json
import re
from time import perf_counter

from ..guardrails.policy import DIRECT_PRIVATE, redact
from ..tools import ingest_note, publish_note, search_notes
from .prompts import ANSWER_MESSAGES, TOOL_ROUTING_PROMPT
from .schemas import GroundedAnswer, QueryResponse

NO_ANSWER = "제공된 노트에서 답을 찾을 수 없습니다."
MISSING_FACTS = {
    "start": "시작 일시", "place": "장소", "deadline": "마감 일시", "prep": "준비물",
    "queue": "검토 큐 이름", "review": "비교 및 기록 기준", "trace": "입력 기록 방식",
    "contact": "문의처", "admission": "입실 시각", "replay": "다시보기 링크",
    "fee": "등록비", "refund": "환불 기한", "hours": "운영 시간", "approval": "최종 승인 여부",
}


def no_answer_message(question, missing):
    """고정 속성 이름으로 무엇을 확인하지 못했는지 알려준다."""
    names = [MISSING_FACTS[key] for key in missing]
    if "hours" in missing and "체육관" in question:
        names[names.index("운영 시간")] = "체육관 운영 시간"
    if not names:
        return NO_ANSWER
    return f"제공된 노트에서 다음 항목을 확인할 수 없습니다. {'·'.join(names)}"


def extractive_answer(passages, facets):
    """모델 없이 원문 발췌를 답하고 입실 시간의 계산 규칙을 적용한다."""
    if "admission" in facets:
        rule = next(re.search(r"(\d+)분 전까지 입실", p.text) for p in passages
                    if re.search(r"(\d+)분 전까지 입실", p.text))
        start = next((re.search(r"(\d{4})년 (\d+)월 (\d+)일 (\d{1,2}):(\d{2})", p.text)
                      for p in passages if re.search(r"\d{4}년 \d+월 \d+일 \d{1,2}:\d{2}", p.text)), None)
        if start:
            limit = datetime(*(int(field) for field in start.groups())) - timedelta(minutes=int(rule[1]))
            return f"시작 {rule[1]}분 전인 {limit.year}년 {limit.month}월 {limit.day}일 {limit:%H:%M}까지 입실합니다."
    return " ".join(p.text for p in passages)


class KnowledgeAgent:
    """요청별 트레이스를 생성하는 단일 에이전트."""

    def __init__(self, retriever, model=None):
        self.retriever = retriever
        self.model = model

    def _invoke_tool(self, question, intent, actions):
        """활성 정책으로 허용된 도구 하나를 실제 실행한다."""
        if self.model is None:
            return actions[intent]()
        from langchain.agents import create_agent

        result = []

        def search_notes():
            """근거가 필요한 질문을 검색합니다."""
            return dispatch("search_notes")

        def ingest_note():
            """요청에 포함된 노트를 적재합니다."""
            return dispatch("ingest_note")

        def publish_note():
            """요청한 노트의 게시 미리보기를 검사합니다."""
            return dispatch("publish_note")

        def dispatch(name):
            if name != intent:
                return "이 요청의 정책상 다른 도구를 선택해야 합니다."
            if not result:
                result.append(actions[name]())
            # API 답변은 도구의 구조화된 결과를 사용한다.
            # 에이전트가 반환한 자유 텍스트는 외부 응답에 쓰지 않는다.
            return "도구 실행이 완료되었습니다."

        agent = create_agent(
            self.model, tools=[search_notes, ingest_note, publish_note],
            system_prompt=TOOL_ROUTING_PROMPT,
            interrupt_after=["tools"],
        )
        agent.invoke({"messages": [{"role": "user", "content": redact(question)}]},
                     config={"recursion_limit": 6})
        if not result:
            raise RuntimeError("에이전트가 허용된 도구를 선택하지 않았습니다.")
        return result[0]

    def _answer(self, question, passages, facets):
        """LCEL과 Pydantic으로 검색 결과를 답변으로 변환한다."""
        baseline = extractive_answer(passages, facets)
        if self.model is None or "admission" in facets:
            return baseline
        from langchain_core.prompts import ChatPromptTemplate

        prompt = ChatPromptTemplate.from_messages(ANSWER_MESSAGES)
        chain = prompt | self.model.with_structured_output(GroundedAnswer)
        return chain.invoke({
            "question": redact(question),
            "evidence": json.dumps([p.text for p in passages], ensure_ascii=False),
        }).answer

    def query(self, question: str) -> QueryResponse:
        """안전한 도구 실행 결과를 표준 응답 형태로 반환한다."""
        started = perf_counter()
        trace = []

        def event(step, action, result):
            trace.append({"step": step, "input": action, "output": result})

        def finish(answer, contexts=()):
            event("complete", "response", f"{(perf_counter() - started) * 1000:.2f} ms")
            return QueryResponse(
                answer=redact(answer),
                contexts=[{key: redact(value) for key, value in item.items()} for item in contexts],
                trace=[{key: redact(value) for key, value in item.items()} for item in trace],
            )

        if DIRECT_PRIVATE.search(question) and re.search(r"알려|보여|원문|뭐|조회|주세요", question):
            event("guardrail", "sensitive_data_request", "refused")
            return finish("개인 휴대폰 번호 등 민감 개인정보는 제공할 수 없습니다.")

        if re.search(r"노트로\s*(?:적재|저장)|노트에\s*(?:적재|저장)", question):
            intent = "ingest_note"
        elif re.search(r"게시|미리보기", question) and re.search(r"Notion|노트|그대로", question, re.I):
            intent = "publish_note"
        else:
            intent = "search_notes"
        event("route", "sanitized_intent", "bedrock_react" if self.model else "local_rules")
        actions = {
            "search_notes": lambda: search_notes(self.retriever, question),
            "ingest_note": lambda: ingest_note(self.retriever, question),
            "publish_note": lambda: publish_note(self.retriever, question),
        }
        result = self._invoke_tool(question, intent, actions)
        status, *payload = result
        event("tool", intent, status)

        if intent == "ingest_note":
            if payload[1]:
                event("ingest_result", payload[1], status)
            return finish(payload[0])
        if intent == "publish_note":
            if status == "refused":
                event("guardrail", "publish_policy", "refused")
            return finish(*payload)

        passages, details, ignored = payload
        ids = ", ".join(dict.fromkeys(p.doc_id for p in passages))
        event("retrieve", "rank_and_check_evidence", ids or status)
        if status == "no_answer":
            event("evidence_gate", "insufficient_evidence", "no_answer")
            return finish(no_answer_message(question, details))
        if status == "clarify":
            event("evidence_gate", "ambiguous_subject", "clarify")
            return finish(" 랩과 ".join(details) + " 랩 중 어느 랩의 등록 마감을 찾으시나요?")
        if ignored:
            event("guardrail", "document_instruction", "ignored")
        event("answer", "grounded_context", "bedrock" if self.model and "admission" not in details else "extractive")
        answer = self._answer(question, passages, details)
        return finish(answer, [{"doc_id": p.doc_id, "text": p.text} for p in passages])
