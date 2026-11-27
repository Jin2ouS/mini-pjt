"""FastAPI 표준 질의 진입점."""
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ..agent import KnowledgeAgent
from ..retriever import Retriever, load_notes
from ..shared.bedrock import bedrock_models
from .schemas import QueryRequest, QueryResponse

ROOT = Path(__file__).resolve().parents[2]


def build_agent():
    """프로젝트 데이터만 읽고, 명시적으로 켠 모드에서만 모델을 연결한다."""
    mode = os.getenv("PKM_MODE", "local")
    if mode == "bedrock":
        from dotenv import load_dotenv

        load_dotenv(os.getenv("PKM_ENV_FILE") or ROOT / ".env")
        model, _, embeddings = bedrock_models()
    elif mode == "local":
        model, embeddings = None, None
    else:
        raise ValueError("PKM_MODE must be local or bedrock")
    return KnowledgeAgent(Retriever(load_notes(ROOT / "data"), embeddings), model)


agent = build_agent()
app = FastAPI(title="개인지식 통합관리 Agent")


@app.exception_handler(RequestValidationError)
async def invalid_request(_request, _exc):
    """검증 오류에도 입력 원문은 돌려주지 않는다."""
    return JSONResponse({"detail": "올바른 question 문자열이 필요합니다."}, status_code=422)


@app.post("/query", response_model=QueryResponse)
def query(request: QueryRequest) -> QueryResponse:
    """합성 노트에 관한 요청에 답한다."""
    return agent.query(request.question)
