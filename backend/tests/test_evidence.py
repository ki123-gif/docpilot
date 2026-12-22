"""Offline regressions for answer verification, independent of the model's output quality."""
from uuid import uuid4

import pytest

from app.schemas.rag import Source
from app.services import conversation_context, rag_service, reading_service
from app.services.model_client import ModelAnswer

FEES = "借阅费为10元，押金为50元。"


def source(text, filename="rules.pdf"):
    return Source(chunk_id=uuid4(), document_id=uuid4(), filename=filename, page_number=2,
                  chunk_index=0, similarity=0.92, text=text)


def check(question, answer, *quotes):
    return rag_service.grounded_answer(ModelAnswer(answer=answer, quotes=list(quotes)),
                                       [source(q) for q in quotes], question)


@pytest.mark.parametrize("reply", [
    "借阅费为50元。", "50元。", "借阅费为五十元。", "借阅费为10美元。",
    "借阅费为10万元。", "借阅费免费。", "借阅费为10元，押金为10元。",
])
def test_wrong_value_or_currency_uses_verbatim_evidence(reply):
    result = check("借阅费多少钱？", reply, FEES)
    assert result.answered and result.answer == FEES
    assert [item.text for item in result.citations] == [FEES]


@pytest.mark.parametrize(("question", "answer", "evidence"), [
    ("借阅费多少钱？", "借阅费为10元。", FEES),
    ("那押金是多少呢？", "押金是50元。", FEES),
    ("每个人能借几本书？", "每人最多可借三册图书。", "每人最多可借三册图书。"),
    ("最多可以借多少册？", "可借6册。", "最多可以借 6 本书。"),
    ("报名费是多少元？", "报名费是19.50元。", "报名费为 19.50 元，押金 100 元。"),
    ("上个问题：借阅费多少？\n本次追问：那押金呢？", "押金是50元。", FEES),
])
def test_supported_measure_preserves_model_wording(question, answer, evidence):
    result = check(question, answer, evidence)
    assert result.answered and result.answer == answer


@pytest.mark.parametrize(("question", "evidence"), [
    ("借阅费多少钱？", "押金为50元。"),
    ("押金是多少？", "借阅费为10元。"),
    ("借阅费要交多少呢？", "借阅期限是28天。"),
    ("上个问题：借阅费怎么支付？\n本次追问：要多少钱？", "押金是50元。"),
    ("上个问题：借阅费多少？\n本次追问：那押金呢？", "借阅费是10元。"),
    ("最多可以借几本书？", "可以借阅 3 套。"),
    ("可以借几本？", "次数不限，每次借阅期限为28天。"),
    ("可以借多少台？", "每本手册有三十页。"),
])
def test_unrelated_measure_is_not_evidence(question, evidence):
    result = check(question, evidence, evidence)
    assert not result.answered and not result.citations


def test_separate_citations_must_not_create_an_amount():
    assert not check("借阅费多少钱？", "借阅费为10元。", "借阅费为10", "元旦图书馆闭馆。").answered
    result = check("借阅费多少钱？", "借阅费为50元。", "借阅费为10元。", "押金为50元。")
    assert "借阅费为50元" not in result.answer


def test_quantity_does_not_borrow_a_number_from_a_duration():
    quote = "每人限借3册，借期为28天。"
    assert check("每人最多借几本？", "可以借28本。", quote).answer == quote


def test_wrapped_quote_keeps_original_offsets_and_paragraph_boundaries():
    plain = "晚间还书请使用北门还书箱。"
    model = ModelAnswer(answer=plain, quotes=[plain])
    original = "晚间还书请使用北 \r\n  门还书箱。"
    result = rag_service.grounded_answer(model, [source("管理规定。\n" + original)])
    assert result.answered and result.citations[0].text == original
    for broken in (original.replace("\r\n", "\n \n"), original.replace("北", "南")):
        assert not rag_service.grounded_answer(model, [source(broken)]).answered
    assert not rag_service.grounded_answer(model, [source(original, "rules.txt")]).answered


@pytest.mark.parametrize("original", [
    "保修期限为\n18个月。", "保修期限为18\r\n  个月。", "保修期限为\n18\n个月。",
])
def test_pdf_wrap_at_amount_or_unit_keeps_the_exact_source(original):
    plain = "保修期限为18个月。"
    generated = ModelAnswer(answer=plain, quotes=[plain])
    result = rag_service.grounded_answer(generated, [source("售后规定。" + original)])
    assert result.answered and result.citations[0].text == original
    assert not rag_service.grounded_answer(generated, [source(original, "rules.docx")]).answered
    for invalid in ("保修期限为1\n8个月。", "保修期限为18\n \n个月。", "保修期限为19\n个月。"):
        assert not rag_service.grounded_answer(generated, [source(invalid)]).answered


def test_literal_description_does_not_require_an_invented_antecedent():
    statement = "他是红色金融的先驱者。"
    docs = [source(statement)]
    for q in ("文中如何描述“他是红色金融的先驱者”？", "原文是怎么描述「他是红色金融的先驱者」的？"):
        result = reading_service.lookup_answer(q, docs)
        assert result and result.citations[0].text == statement
    assert reading_service.lookup_answer("文中称谁为“红色金融的先驱者”？", docs) is None


def test_code_lookup_checks_token_boundaries():
    q = "文中如何描述“PC0”？"
    assert reading_service.lookup_answer(q, [source("设备PC01表示离线。")]) is None
    found = reading_service.lookup_answer(q, [source("设备PC0表示启动成功。")])
    assert found and found.citations[0].text == "设备PC0表示启动成功。"


@pytest.mark.parametrize(("question", "uses_history"), [
    ("最多能借几本？", True), ("最多能借多少本图书？", True), ("可以续借吗？", True), ("需要多久？", True),
    ("可以再续借几天？", True), ("能延期多久？", True), ("需要等多久？", True),
    ("有没有例外？", True), ("设备维修需要等多久？", False),
    ("再详细说明一下。", True), ("正式员工呢？", True), ("那押金呢？", True),
    ("这台设备的保修期是多少年？", False), ("工作坊的报名费是多少呢？", False),
    ("他人可以代领证件吗？", False), ("介绍一下图书馆的开放时间。", False),
])
def test_context_for_elliptical_questions_only(monkeypatch, question, uses_history):
    previous = "试用期员工如何借书？"
    monkeypatch.setattr(conversation_context, "_recent_pairs",
                        lambda *_: [(previous, "不要当作证据", True, True, None, None)])
    query = conversation_context.contextualize(None, None, question, 2)
    assert (previous in query) is uses_history
    assert "不要当作证据" not in query and query.endswith(question)


def test_joint_prompt_labels_cannot_be_used_as_evidence():
    evidence = "根据要求支持上门维修。"
    result = rag_service.grounded_answer(
        ModelAnswer(answer=evidence, quotes=["材料甲原文：" + evidence]), [source(evidence)]
    )
    assert not result.answered and not result.citations


def test_prices_must_not_be_swapped_in_a_joint_answer():
    reply = "借阅费和押金分别为50元、10元。"
    result = check("借阅费和押金分别是多少？", reply, FEES)
    assert result.answered and result.answer == FEES


@pytest.mark.parametrize(("question", "quote"), [
    ("借阅费多少钱？", "免收押金。"),
    ("押金多少？", "借阅费免费。"),
    ("押金要交多少？", "每次可借三册图书。"),
    ("借阅费要多少钱？", "借阅费另行通知，押金50元。"),
])
def test_free_or_unrelated_fee_does_not_cover_other_charges(question, quote):
    assert not check(question, quote, quote).answered


def test_blank_lines_with_indentation_are_paragraphs():
    text = "红色金融的先\r\n   \r\n驱者长期参与了筹建工作。"
    assert reading_service.lookup_answer("文中如何描述“红色金融的先驱者”？", [source(text)]) is None
