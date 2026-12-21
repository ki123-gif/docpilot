"""Conservative checks for explicit fees and quantities in verbatim citations."""
from collections.abc import Sequence
from dataclasses import dataclass
import re

# Only interchangeable units are folded. No currency conversion or arithmetic.
_UNITS = {"册": "本", "块钱": "元", "人民币": "元", "￥": "元", "¥": "元", "$": "美元", "€": "欧元"}
_COUNT = "本册台件套次张份辆"
_NUMBER = r"(?:\d+(?:\.\d+)?[万亿]?|[零〇一二三四五六七八九十百千万亿两]+)"
_MEASURE = re.compile(
    rf"(?P<symbol>[￥¥$€])\s*(?P<price>{_NUMBER})|"
    rf"(?P<value>{_NUMBER})\s*(?P<unit>[美欧港日]?元|块钱|人民币|[{_COUNT}])|"
    r"(?P<free>免费|免收|不收费|无需付费)"
)
_ASK_AMOUNT = re.compile(
    r"多少钱|多少(?:万?元|块钱|美元|欧元|人民币)|"
    r"(?:单价|价格|售价|费用|收费|费|金额|预算|押金|保证金|定金|租金|罚款|违约金)"
    r"(?:分别|各)?(?:是|为|要|需|需要)?(?:缴纳|支付|交|付)?多少(?:呢|啊|吗)?(?:[？?。，,]|$)"
)
_ASK_COUNT = re.compile(rf"(?:多少|几)\s*([{_COUNT}])")
# Keep a named charge with its value. Never borrow a label from a different quote.
_CHARGE = re.compile(r"押金|保证金|定金|租金|罚款|违约金|单价|总价|[\u3400-\u9fff]{1,6}?费")
_GENERIC = {"收费", "免费", "付费", "缴费", "消费", "花费", "费用"}


def _charges(text: str) -> set[str]:
    labels = set()
    for match in _CHARGE.finditer(text):
        name = re.split(r"[的和与及、]|请问|那么|^那", match[0])[-1]
        if len(name) >= 2 and name not in _GENERIC:
            labels.add(name)
    return labels


def _same_charge(left: str, right: str) -> bool:
    return left.endswith(right) or right.endswith(left)


@dataclass(frozen=True)
class Measure:
    value: str
    unit: str
    labels: frozenset[str]

    @property
    def money(self) -> bool:
        return self.unit not in _COUNT

    def matches(self, label: str) -> bool:
        return any(_same_charge(label, other) for other in self.labels)


def _measures(text: str):
    start = 0
    for match in _MEASURE.finditer(text):
        prefix = re.split(r"[，,。；;！？\n]", text[start:match.start()])[-1]
        start = match.end()
        if match["free"] == "免收":
            # In “免收押金” the name follows the waiver.
            prefix += re.split(r"[，,。；;！？\n]", text[start:start + 12])[0]
        unit = match["unit"] or match["symbol"] or "免费"
        yield Measure(match["value"] or match["price"] or "0", _UNITS.get(unit, unit),
                      frozenset(_charges(prefix)))


def _requested_charge(question: str) -> tuple[bool, set[str]]:
    history, _, current = question.rpartition("\n本次追问：")
    labels = _charges(current)
    previous = history.split(" / ")[-1]
    # A bare price follow-up inherits the subject, never the previous answer.
    if _ASK_AMOUNT.search(current):
        if not labels and re.fullmatch(r"(?:那|那么)?(?:要|需要|得)?多少钱[呢啊？?]*", current):
            labels = _charges(previous)
        return True, labels
    if labels and current.rstrip("？?").endswith("呢") and _ASK_AMOUNT.search(previous):
        return True, labels
    return False, set()


def _unlimited(text: str, unit: str) -> bool:
    units = "本册" if unit == "本" else unit
    return bool(re.search(rf"(?:不限|不限制)[{units}]|[{units}](?:数|量)?(?:不限|不设上限)|"
                          r"没有数量限制|数量(?:不限|不设上限)|^(?:不限|不设上限)[。！]?$", text))


def checked_answer(question: str, answer: str, quotes: Sequence[str]) -> str | None:
    """Reject missing evidence. For an unsupported paraphrase keep the verified text."""
    current = question.rsplit("\n本次追问：", 1)[-1]
    amounts, labels = _requested_charge(question)
    units = {_UNITS.get(unit, unit) for unit in _ASK_COUNT.findall(current)}
    claims = list(_measures(answer))
    if not amounts and not units and not claims:
        return answer
    evidence = " ".join(quotes)
    facts = [fact for quote in quotes for fact in _measures(quote)]
    prices = [fact for fact in facts if fact.money]
    if amounts:
        if not prices:
            return None
        for label in labels:
            if not any(fact.matches(label) or (not fact.labels and fact.unit == "免费") for fact in prices):
                return None
    for unit in units:
        if not any(fact.unit == unit for fact in facts) and not any(_unlimited(q, unit) for q in quotes):
            return None

    # A number elsewhere in the same citation is not proof of a different claim.
    for claim in claims:
        candidates = [f for f in facts if (f.value, f.unit) == (claim.value, claim.unit)]
        if claim.money:
            names = claim.labels or labels
            # Grouped prices need an ordering we cannot verify from a set of numbers.
            if len(names) > 1 or any(not any(f.matches(name) for f in candidates) for name in names):
                return evidence
        if not candidates:
            return evidence
    if amounts and not any(c.money and (not c.labels or not labels or any(c.matches(k) for k in labels))
                           for c in claims):
        return evidence
    if any(not any(c.unit == unit for c in claims) for unit in units):
        return evidence
    return answer


def supports_measure(question: str, evidence: str) -> bool:
    return checked_answer(question, evidence, [evidence]) is not None
