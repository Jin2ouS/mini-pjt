from pydantic import BaseModel


class Judgment(BaseModel):
    """LLM 심사기의 판정과 이유."""
    passed: bool
    reason: str
