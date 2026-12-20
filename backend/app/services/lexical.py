"""Bounded lexical evidence shared by document retrieval and reading suggestions."""
from dataclasses import dataclass
import re


# Keep this in sync with translate() in the PostgreSQL search. Never modify source text.
SPACING = " \n\r\t\u3000\u00a0"
_REMOVE_SPACING = str.maketrans("", "", SPACING)
_QUOTED = re.compile(r'[“「『《"]([^”」』》"\n]{1,160})[”」』》"]')
_GENERIC = {
    "文中", "原文", "文档", "文章", "资料", "内容", "主要", "介绍", "如何", "描述",
    "什么", "哪些", "多少", "多久", "关于", "要求", "限制", "具体", "信息", "分别",
    "问题", "有关", "包括", "请问", "是否", "the", "what", "how", "when", "where",
}
_END = re.compile(r"(?:包括哪些内容|是多久|是多少|是什么|有哪些|有哪些要点|是指什么)$")


def normalize(text: str) -> str:
    return text.lower().translate(_REMOVE_SPACING)


def terms(text: str):
    for word in re.findall(r"[\u3400-\u9fff]{2,}|[a-z0-9]{2,}", text.lower()):
        if word.isascii():
            yield word
        else:
            for i in range(len(word) - 1):
                yield word[i:i + 2]


def _specific(phrase: str) -> bool:
    # Neither a question word nor a bare year should override the vector threshold.
    if normalize(phrase) in {"综上所述", "总而言之", "由此可见", "主要内容", "具体信息", "注意事项"}:
        return False
    distinct = {t for t in terms(phrase) if t not in _GENERIC and not t.isdigit()}
    return len(distinct) >= 2 or any(t.isascii() and len(t) >= 4 for t in distinct)


@dataclass(frozen=True)
class LexicalQuery:
    phrases: tuple[str, ...]
    terms: tuple[str, ...]

    def exact_in(self, text: str) -> bool:
        normalized = normalize(text)
        return any(p in normalized for p in self.phrases)


def analyze(question: str) -> LexicalQuery:
    # Quoted words in the previous turn are context, not new exact-match requests.
    current = question.rsplit("\n本次追问：", 1)[-1].strip(" \t\n。?？!")
    quoted = _QUOTED.findall(current)
    subject = _END.sub("", re.sub(r"^(?:请问|请介绍一下|请介绍|关于)", "", current))
    phrases = tuple(dict.fromkeys(
        normalize(part) for part in (quoted or [subject]) if _specific(part)
    ))[:3]
    # Bound the number of substring checks even for a 600-character question.
    keywords = tuple(dict.fromkeys(
        t for t in terms(" ".join(quoted) if quoted else subject)
        if t not in _GENERIC and not t.isdigit()
    ))
    if len(keywords) > 12:
        keywords = tuple(keywords[i * (len(keywords) - 1) // 11] for i in range(12))
    return LexicalQuery(phrases, keywords)
