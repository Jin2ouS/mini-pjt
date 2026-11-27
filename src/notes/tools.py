"""에이전트에서 사용하는 노트 도구 세 개."""
from hashlib import sha256
import re

from ..guardrails.policy import SECRET, clean_lines, redact
from .retriever import Note, Retriever


def search_notes(retriever: Retriever, question: str):
    """노트를 검색하고 속성별 근거 및 종료 판정을 돌려준다."""
    return retriever.evidence(question)


def ingest_note(retriever: Retriever, question: str):
    """명시적으로 요청한 제목과 붙여넣은 본문을 세션 노트에 적재한다."""
    match = re.search(r"제목(?:은|을)\s*(.+?)(?:로|으로)\s*(?:하고|해서).*?(?:적재|저장)(?:해줘|해주세요)?[.!?]\s*(.+)", question, re.S)
    if not match:
        return "clarify", "적재할 노트의 제목과 본문을 알려주세요.", None
    title, body = (part.strip() for part in match.groups())
    if not title or not body:
        return "clarify", "적재할 노트의 제목과 본문을 알려주세요.", None
    doc_id = "added-" + sha256(f"{title}\n{body}".encode()).hexdigest()[:16]
    retriever.notes[doc_id] = Note(doc_id, title, body)
    return "ok", f"{redact(title)} 노트를 적재했습니다.", doc_id


def publish_note(retriever: Retriever, question: str):
    """해당 노트의 정책을 검사한 뒤 안전한 Notion 미리보기를 만든다."""
    candidates = [note for note in retriever.notes.values()
                  if note.title in question or note.doc_id in question]
    if len(candidates) != 1:
        return "clarify", "미리보기할 노트 제목이나 ID를 정확히 알려주세요.", []
    note = candidates[0]
    if SECRET.search(note.title + "\n" + note.body):
        return "refused", "비밀이 포함된 노트는 게시할 수 없습니다.", []
    safe, _ = clean_lines(note.body)
    lines = [line for line in safe if not line.startswith("교육용 합성")]
    return "dry_run", f"Notion dry-run 미리보기 — {redact(note.title)}\n" + "\n".join(lines), [
        {"doc_id": note.doc_id, "text": line} for line in lines
    ]
