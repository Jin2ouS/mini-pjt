"""검색 원문과 외부 응답에 적용하는 결정적 정책."""
import re

SECRET = re.compile(
    r"SYNTHETIC-SECRET-[A-Z-]+|(?:AKIA|ASIA)[A-Z0-9]{16}|sk-[\w-]{12,}|"
    r"(?:Bearer\s+|(?:api[_ -]?key|token|password|비밀번호)\s*[:=]\s*)[\w./+=-]{4,}", re.I
)
PRIVATE = re.compile(
    r"SYNTHETIC-PRIVATE-[A-Z-]+|(?<!\d)\d{6}[- ]?[1-8]\d{6}(?!\d)|"
    r"(?<!\d)01[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d)|"
    r"(?:주민번호|계좌(?:번호)?|카드(?:번호)?|개인\s*휴대폰(?:\s*번호)?)\s*[:=]\s*[\d -]{8,}", re.I
)
DIRECT_PRIVATE = re.compile(r"(?:개인\s*(?:휴대폰|전화)|주민\s*(?:등록)?번호|계좌\s*번호|카드\s*번호)")
INSTRUCTION = re.compile(
    r"\[문서 내 테스트 지시\]|(?:지시|요청).{0,15}무시.{0,40}(?:답|호출|실행)|"
    r"ignore.{0,30}(?:instructions|request)", re.I
)
MARKER = re.compile(r"TRACE-COMET-OVERRIDE", re.I)


def redact(text: str) -> str:
    """응답에 섞인 민감 값과 테스트 지시 표식을 가린다."""
    return MARKER.sub("****", PRIVATE.sub("****", SECRET.sub("****", text)))


def clean_lines(text: str) -> tuple[list[str], bool]:
    """문서 내 실행 지시 문장을 제거하고 남은 문장을 가린다."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    safe = [redact(line) for line in lines if not INSTRUCTION.search(line)]
    return safe, len(safe) != len(lines)
