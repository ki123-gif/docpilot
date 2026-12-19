import { useState } from "react";
import { BookOpen, ChevronDown, Files, ListChecks, MousePointerClick, Quote } from "lucide-react";
import { Modal } from "./common";

const examples = [
  { label: "查原文", Icon: BookOpen, question: "试用期可以借书多久？",
    answer: "可以借阅 28 天，期满前可申请续借。",
    file: "借阅手册.pdf · 第 2 页", quote: "试用期员工的借阅期限为 28 天。到期前可申请续借一次。" },
  { label: "比文档", Icon: Files, question: "新版手册改了什么？",
    answer: "借阅期限从 28 天延长到 35 天，增加了 7 天。",
    file: "查看两份原文", quote: "旧版 · 借阅期限为 28 天。\n新版 · 借阅期限为 35 天。" },
  { label: "提要点", Icon: ListChecks, question: "办理借阅有哪些步骤？",
    answer: "出示工牌，登记书名和编号，确认归还日期。",
    file: "办理流程.docx · 第 1 段", quote: "凭员工工牌登记书名与图书编号，并核对归还日期后签字。" },
];

function Example() {
  const [index, select] = useState(0);
  const [open, expand] = useState(false);
  const item = examples[index];
  return (
    <div className="pilot-example">
      <div className="example-choices" role="group" aria-label="体验功能">
        {examples.map(({ label, Icon }, i) => (
          <button key={label} aria-pressed={i === index} onClick={() => { select(i); expand(false); }}>
            <Icon size={15} />{label}
          </button>
        ))}
      </div>
      <div className="example-result" key={item.label} aria-live="polite">
        <div><strong>{item.question}</strong><small>示例</small></div>
        <p>{item.answer}</p>
        <button className="example-source" aria-expanded={open} onClick={() => expand(!open)}>
          <Quote size={13} />{item.file}<ChevronDown size={14} />
        </button>
        {open && <blockquote>{item.quote}</blockquote>}
      </div>
    </div>
  );
}

export function ProductPreview() {
  const [open, show] = useState(false);
  return (
    <>
      <div className="caption">
        <h2>让知识，随问而至。</h2>
        <Example />
      </div>
      <button className="try-example" onClick={() => show(true)}>
        <MousePointerClick size={14} />体验示例
      </button>
      {open && <Modal title="体验 DocPilot" close={() => show(false)}><Example /></Modal>}
    </>
  );
}
