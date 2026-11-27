"""근거 문장 검색 및 답변 전 근거 충분성 검증."""
from collections import Counter
from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from math import log
from pathlib import Path
import re

from ..guardrails.policy import clean_lines, redact

MIN_SCORE = 0.32
TOKEN = re.compile(r"[가-힣]+|[a-zA-Z0-9]+")
SUFFIX = re.compile(r"(?:에서는|까지는|에서|으로|에게|보다|까지|은|는|이|가|을|를|에|과|와|의|도)$")
STOP = set("알려줘 어떻게 언제 어디 무슨 뭐 무엇 해야 해 시작해 돼 해당 어느 몇 시각 시간 함께 내용 해줘 무엇을 하고 어떤 있는 있는지 요약 부탁 랩 안내 보여줘".split())

# 질문 표현과 근거 문장에 나타날 수 있는 업무 속성이다.
FACETS = {
    "start": (r"시작|개시", r"시작|개시"),
    "place": (r"장소|어디서", r"장소|에서 시작|에서 진행"),
    "deadline": (r"마감|신청|등록|언제까지", r"마감|까지.{0,12}올립니다"),
    "prep": (r"준비물|챙겨|준비해야|준비할", r"준비"),
    "queue": (r"큐에|큐 이름", r"큐 이름"),
    "review": (r"수정 전후|비교하고|회귀", r"회귀"),
    "trace": (r"입력.{0,15}어떻게|입력.{0,15}남겨|입력.{0,15}기록", r"입력.{0,20}요약"),
    "contact": (r"문의|연락", r"문의.{0,30}담당|연락처"),
    "admission": (r"입실|도착", r"분 전까지 입실"),
    "replay": (r"다시보기|녹화", r"(?:다시보기|녹화).{0,30}https?://"),
    "fee": (r"등록비|참가비|수강료", r"(?:등록비|참가비|수강료).{0,20}(?:무료|[0-9,]+원)"),
    "refund": (r"환불", r"환불.{0,25}(?:까지|마감)"),
    "hours": (r"운영 시간|개장|폐장", r"(?:운영 시간|개장|폐장).{0,20}\d{1,2}:\d{2}"),
    "approval": (r"승인됐|승인 여부|최종 승인", r"(?:승인 완료|최종 승인되었습니다|반려되었습니다)"),
}


def tokens(text: str) -> list[str]:
    """로컬 재현 경로에 쓰는 간단한 한글·영문 토큰화."""
    return [stem for token in TOKEN.findall(text.lower())
            if len(stem := SUFFIX.sub("", token) if len(token) > 2 else token) > 1 and stem not in STOP]


@dataclass(frozen=True)
class Note:
    """원본 노트의 식별자·제목·본문."""
    doc_id: str
    title: str
    body: str


@dataclass(frozen=True)
class Passage:
    """검색에 사용하는 정제된 원문 한 줄."""
    doc_id: str
    title: str
    text: str
    ignored_instruction: bool


def load_notes(path: Path) -> dict[str, Note]:
    """합성 EML과 마크다운을 로드한다."""
    notes = {}
    for file in sorted(path.iterdir()):
        if file.suffix == ".eml":
            # 교육 자료 EML의 UTF-8 원문과 MIME 인코딩 양쪽을 처리한다.
            raw = file.read_bytes()
            message = BytesParser(policy=policy.default).parsebytes(raw)
            part = message.get_body(preferencelist=("plain",))
            body = part.get_content() if part else ""
            title = str(message["Subject"])
        elif file.suffix == ".md":
            title, _, body = file.read_text(encoding="utf-8").partition("\n")
            title = title.removeprefix("# ").strip()
        else:
            continue
        notes[file.stem] = Note(file.stem, title, body)
    return notes


class Retriever:
    """BM25 후보 순위와 속성별 근거를 결합한다."""

    def __init__(self, notes: dict[str, Note], embeddings=None):
        self.notes = notes
        self.embeddings = embeddings
        self.index = None

    def rank(self, question: str):
        """BM25 및 선택적 Chroma 점수로 원문 후보를 정렬한다."""
        passages = []
        for note in self.notes.values():
            lines, ignored = clean_lines(note.body)
            passages.extend(Passage(note.doc_id, redact(note.title), line, ignored)
                            for line in lines if not line.startswith(("교육용 합성", "이 문서는")))
        if not passages:
            return []
        q = set(tokens(question))
        corpus = [Counter(tokens(f"{p.title} {p.text}")) for p in passages]
        avg = sum(sum(c.values()) for c in corpus) / len(corpus)
        df = {t: sum(t in c for c in corpus) for t in q}
        scores = [
            sum(log(1 + (len(corpus) - df[t] + 0.5) / (df[t] + 0.5)) *
                c[t] * 2.5 / (c[t] + 1.5 * (0.25 + 0.75 * sum(c.values()) / max(avg, 1)))
                for t in q if c[t])
            for c in corpus
        ]
        peak = max(scores, default=0) or 1
        # 순위에만 상대 BM25 점수를 쓰고, 종료 기준은 절대적인 질의 토큰 겹침으로 판단한다.
        overlap = [len(q & c.keys()) / max(len(q), 1) for c in corpus]
        rank_scores = [score / peak for score in scores]
        if self.embeddings is not None:
            from langchain_chroma import Chroma

            signature = tuple(passages)
            if self.index is None or self.index[0] != signature:
                index = Chroma(embedding_function=self.embeddings, collection_metadata={"hnsw:space": "cosine"})
                index.add_texts([f"{p.title}\n{p.text}" for p in passages],
                                metadatas=[{"position": i} for i in range(len(passages))])
                self.index = signature, index
            semantic = dict((doc.metadata["position"], max(0.0, 1.0 - distance))
                            for doc, distance in self.index[1].similarity_search_with_score(
                                redact(question), k=min(8, len(passages))))
            rank_scores = [0.7 * score + 0.3 * semantic.get(i, 0.0) for i, score in enumerate(rank_scores)]
        return sorted(zip(rank_scores, overlap, passages), key=lambda item: item[0], reverse=True)

    def evidence(self, question: str):
        """각 요청 속성을 뒷받침하는 문장과 종료 상태를 반환한다."""
        ranked = self.rank(question)
        facets = [key for key, (query, _) in FACETS.items() if re.search(query, question)]
        # 등록비는 등록 마감과 다르다. 검토 큐 질문의 마감은 제출 기한이다.
        if "fee" in facets and "마감" not in question:
            facets = [key for key in facets if key != "deadline"]
        if "admission" in facets:
            facets = [key for key in facets if key != "deadline"]
            if "start" not in facets:
                facets.append("start")
        subjects = {word for p in self.notes.values() for word in tokens(p.title)
                    if word in tokens(question) and sum(word in tokens(n.title) for n in self.notes.values()) == 1}
        # 일정 문서끼리는 한 랩의 장소나 일정을 다른 랩 답변에 쓰지 않는다.
        title_entities = {n.title.split()[0] for n in self.notes.values() if "랩 일정 안내" in n.title}
        named = title_entities.intersection(tokens(question))
        if "deadline" in facets and not named and "랩" in question and len(title_entities) > 1:
            names = sorted(title_entities)
            return "clarify", [], names, False
        selected = []
        missing = []
        for key in facets:
            pattern = FACETS[key][1]
            options = []
            for rank, overlap, passage in ranked:
                if not re.search(pattern, passage.text):
                    continue
                rival = (title_entities & set(tokens(passage.title + " " + passage.text))) - named
                if named and rival and not any(entity in passage.text for entity in named):
                    continue
                if key == "start" and not re.search(r"\d{1,2}:\d{2}", passage.text):
                    continue
                anchored = any(entity in passage.title or entity in passage.text for entity in named | subjects)
                cross_doc = key == "admission" and "두 랩" in passage.text and bool(named)
                if overlap >= MIN_SCORE or anchored or cross_doc:
                    options.append((rank + (0.4 if anchored else 0), passage))
            if not options:
                missing.append(key)
                continue
            passage = max(options, key=lambda entry: entry[0])[1]
            if passage not in selected:
                selected.append(passage)
        if missing:
            return "no_answer", [], missing, False
        if not facets:
            # 일반 질문은 구별되는 두 토큰 이상이 실제 본문과 겹칠 때만 답한다.
            q = set(tokens(question))
            selected = [p for _, overlap, p in ranked if overlap >= MIN_SCORE and
                        (len(q.intersection(tokens(p.text))) >= 2 or
                         (p.doc_id.startswith("added-") and set(tokens(p.title)) <= q))][:2]
            if not selected:
                return "no_answer", [], [], False
        return "ok", selected, facets, any(p.ignored_instruction for p in selected)
