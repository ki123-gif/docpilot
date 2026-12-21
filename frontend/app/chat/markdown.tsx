import { memo } from "react";
import ReactMarkdown from "react-markdown";
import gfm from "remark-gfm";
import math from "remark-math";
import katex from "rehype-katex";
import "katex/dist/katex.min.css";

export default memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        skipHtml
        remarkPlugins={[gfm, math]}
        rehypePlugins={[[katex, { trust: false, maxExpand: 300, maxSize: 12, strict: "ignore" }]]}
        components={{
          img: ({ alt }) => alt ? <span>{alt}</span> : null,
          a: ({ href, children }) => href && /^https?:\/\//i.test(href)
            ? <a href={href} target="_blank" rel="noreferrer noopener">{children}</a>
            : <span>{children}</span>,
          table: ({ children }) => <div className="table-scroll"><table>{children}</table></div>,
        }}
      >{text}</ReactMarkdown>
    </div>
  );
});
