from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    """공통 과제 요청 계약."""
    question: str = Field(min_length=1, max_length=12000)


class Context(BaseModel):
    """답변에 사용한 짧은 원문."""
    doc_id: str
    text: str


class TraceStep(BaseModel):
    """정제된 실행 단계."""
    step: str
    input: str
    output: str


class QueryResponse(BaseModel):
    """표준 응답 계약."""
    answer: str
    contexts: list[Context]
    trace: list[TraceStep]


class GroundedAnswer(BaseModel):
    """근거에 포함된 사실만 담는 모델 출력."""
    answer: str
