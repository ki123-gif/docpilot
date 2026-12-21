"""Real Chrome, PostgreSQL, PDF upload, local inference and restore drill."""

import os
import subprocess as sp
import tempfile
from pathlib import Path

from ocr_samples import samples
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas


def browser_test(scratch, health, backup, restore_test):
    runner = Path(__file__).resolve().parent / "e2e" / "docpilot.cjs"
    port = int(os.environ.get("E2E_PORT", "8449"))
    with tempfile.TemporaryDirectory(prefix="docpilot-e2e-") as temp:
        work = Path(temp)
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        pdf = Canvas(str(work / "policy.pdf"))
        for line in ("本页介绍知识库文档权限管理", "试用期员工的借阅期限为 28 天。"):
            pdf.setFont("STSong-Light", 12)
            pdf.drawString(35, 735, line)
            pdf.showPage()
        pdf.save()
        examples, _ = samples()
        (work / "guide.png").write_bytes(examples["png"])
        (work / "mixed.pdf").write_bytes(examples["mixed"])
        from zipfile import ZipFile, ZIP_DEFLATED
        with ZipFile(work / "revised.docx", "w", compression=ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml",
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Override PartName="/word/document.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
            z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Target="word/document.xml" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/></Relationships>')
            z.writestr("word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                '<w:p><w:r><w:t>试用期员工的借阅期限为 35 天。</w:t></w:r></w:p></w:body></w:document>')
        with scratch(port) as run:
            run("up", "--no-build", "--wait", "--wait-timeout", "240")
            site = health(run, port, work)
            dest = None
            with sp.Popen(["node", str(runner)], stdin=sp.PIPE, stdout=sp.PIPE,
                          text=True, encoding="utf-8", cwd=work,
                          env={**os.environ, "SITE_URL": site}) as browser:
                try:
                    for line in browser.stdout:
                        print(line.rstrip(), flush=True)
                        if line.strip() == "BACKUP_READY":
                            dest = backup(run, work)
                            browser.stdin.write("continue\n")
                            browser.stdin.flush()
                    if browser.wait() or not dest:
                        raise RuntimeError("Browser test failed")
                finally:
                    if browser.poll() is None:
                        browser.stdin.close()
                        browser.wait(timeout=30)
        state = restore_test(dest)
        expected = {"users": 1, "knowledge_bases": 1, "documents": 6, "conversations": 2,
                    "messages": 8, "saved_items": 2, "document_chunks": 8, "vectors": 8}
        if not all(state[k] == v for k, v in expected.items()):
            raise RuntimeError("Unexpected E2E database state")
        print("E2E and populated backup/restore passed")
