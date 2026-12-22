"""Direct replies and bounded history for chat and document follow-ups."""
import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.models import Conversation, Message
from app.schemas.conversation import DocumentScope
from app.services import model_client
from app.services.lexical import wording_lookup


def direct_reply(question: str) -> str | None:
    # Match entire utterances only: a greeting followed by a PDF question needs retrieval.
    text = re.sub(r"\s+", "", question.casefold()).strip("。！!？?，,～~.")
    if re.fullmatch(r"你好[呀啊吗]?|您好|嗨|哈[喽啰]|在吗|早上好|早安|下午好|晚上好|hi|hello|hey", text):
        return "你好，我是 DocPilot。你可以问我文档里的内容，或切换到「自由聊天」聊聊其他话题。"
    if re.fullmatch(r"谢谢[你啦]?|多谢|感谢[你啦]?|thanks|thankyou", text):
        return "不客气！还有什么想了解的，随时问我。"
    text = re.sub(r"^(?:你好|您好|嗨|哈喽)[，,！!。]?", "", text).removeprefix("请问")
    if re.fullmatch(
        r"(?:你|您)?(?:现在|当前|目前)?(?:是|用的?是?|使用的?是?|基于|搭载的?是?)"
        r"(?:什么|哪[个款种])(?:大语言|大|语言|ai)?模型[呀啊呢]?|"
        r"(?:(?:你|您)(?:当前|现在)?的?|当前|现在)(?:底层|基础|生成)?模型(?:是(?:什么|哪个|哪款))?|"
        r"你是谁|介绍一下你自己|自我介绍一下|whoareyou|whatmodelareyou(?:using)?", text,
    ):
        return f"我是 DocPilot，目前使用 {model_client.model_name()} 生成回答。"
    if re.fullmatch(r"你(?:能|可以|会)(?:帮我)?做(?:些什么|什么)|你有什么功能|你能干什么|whatcanyoudo", text):
        return "我可以检索 PDF、Word、TXT、Markdown 和图片，标出原文位置，也能对比多份文档。切换到「自由聊天」后，也可以和我讨论想法、写作或翻译。"
    return None


def _recent_pairs(db: Session, record: Conversation, context_end: int):
    # Only successful replies without citations are non-document turns.
    reply = aliased(Message)
    return db.execute(
        select(Message.content, reply.content, reply.answered, reply.citations != [],
               Message.document_id, Message.scope)
        .join(reply, (reply.conversation_id == Message.conversation_id)
              & (reply.position == Message.position + 1))
        .where(
            Message.conversation_id == record.id,
            Message.role == "user",
            reply.position <= context_end,
        )
        .order_by(Message.position.desc())
        .limit(2)
    )


def chat_history(db: Session, record: Conversation, context_end: int) -> list[dict[str, str]]:
    history = []
    for question, answer, answered, citations, _, _ in _recent_pairs(db, record, context_end):
        # Never send a document question, refusal, excerpt or earlier model identity.
        if not answered or citations or direct_reply(question) is not None:
            break
        history[:0] = [
            {"role": "user", "content": question},
            {"role": "assistant", "content": answer[:1000]},
        ]
    return history


# Scope short references to this thread. Never use earlier answers as evidence.
_REFERENCE = re.compile(
    r"^(?:那|它|[他她](?!人)|这(?:个|些|项|条|种|里|是|要|有|能|怎么|[份篇](?:文档|材料|文章))|"
    r"上述|上面|上次|刚才|具体|再说|还有|(?:请)?再(?:详细|解释|说明|举例)|"
    r"(?:文中|为什么说|为什么|请问|关于|请介绍一下|请介绍)(?:提到的)?[他她它](?!人)|"
    r"能否再|能再|what about\b|how about\b|and\b|they\b|it\b)",
    re.IGNORECASE,
)
_ELLIPSIS = re.compile(
    r"(?:(?:请问)?(?:最多|最少|一次)?(?:还|能|可以|能否|是否可以|需要|要|是|有){0,2}"
    r"(?:续借|延长|延期|多少钱|多久|多长时间|几天|多少天|借阅?(?:几|多少)[本册台件套次张份辆](?:图书|书)?|"
    r"(?:再)?(?:续借|延长|延期)(?:几次|多久|几天|多少天)|(?:等|等候|等待)多久|"
    r"(?:有无|有没有)?例外|哪些(?:要求|条件|限制|例外)|为什么|怎么[办做])(?:吗|呢)?|"
    r"[^，。！？,!?]{1,12}呢|how (?:much|long)(?: is it)?|why)",
    re.IGNORECASE,
)


def _is_follow_up(question: str) -> bool:
    text = question.strip().rstrip("？?!！。")
    if not text or len(text) > 180 or wording_lookup(text):
        return False
    if _REFERENCE.search(text):
        return True
    # A complete question ending in 呢 is often a new topic, unlike “正式员工呢”.
    if text.endswith("呢") and re.search(r"什么|怎么|如何|多少|多久|哪[些里个]", text):
        text = text[:-1]
    return bool(_ELLIPSIS.fullmatch(text))


def contextualize(db: Session, record: Conversation, question: str, context_end: int,
                  document_id: UUID | None = None, scope: DocumentScope | None = None) -> str:
    if not context_end or not _is_follow_up(question):
        return question
    context = []
    expected_scope = scope.model_dump(mode="json") if scope else None
    for prior, _, answered, citations, doc, selection in _recent_pairs(db, record, context_end):
        if doc != document_id or selection != expected_scope or (answered and not citations):
            break
        context.append(prior[:180])
        if not _is_follow_up(prior):
            break
    if not context:
        return question
    return "上个问题：" + " / ".join(reversed(context)) + "\n本次追问：" + question
