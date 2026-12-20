import type { Metadata } from "next";
import { Suspense } from "react";
import Workspace from "./ui/workspace";
import "./globals.css";
import "./workspace.css";
import "./chat/reader.css";
import "./chat/conversation.css";
import "./chat/multi.css";
import "./interactions.css";
import "./notebook.css";
import "./documents/tasks.css";

export const metadata: Metadata = {
  title: "DocPilot · 智能知识库",
  description: "管理 PDF、Word、TXT 和 Markdown 文档，基于原文提问并查看引用。",
};
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <Suspense fallback={<div className="splash">正在打开 DocPilot…</div>}>
          <Workspace>{children}</Workspace>
        </Suspense>
      </body>
    </html>
  );
}
