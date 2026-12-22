const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const crypto = require("node:crypto");
const { once } = require("node:events");
const site = process.env.SITE_URL;
assert(/^https:\/\/localhost:\d+$/.test(site));
// The harness has already verified this exact leaf using the stack's CA.
const leaf = new crypto.X509Certificate(fs.readFileSync("leaf.der"));
const pin = crypto
  .createHash("sha256")
  .update(leaf.publicKey.export({ type: "spki", format: "der" }))
  .digest("base64");
const email = "reader-" + Date.now() + "@example.com",
  password = crypto.randomUUID();
(async () => {
  const browser = await chromium.launch({
    channel: "chrome",
    headless: true,
    args: ["--ignore-certificate-errors-spki-list=" + pin],
  });
  const p = await browser.newPage({
    viewport: { width: 1370, height: 850 },
    locale: "zh-CN",
  });
  p.setDefaultTimeout(18000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message.slice(0, 145)));
  p.on("response", (r) => {
    if (r.status() >= 400)
      console.log("HTTP", r.status(), new URL(r.url()).pathname.slice(0, 55));
  });
  const btn = (name) => p.getByRole("button", { name, exact: true }),
    link = (name) => p.getByRole("link", { name, exact: true }),
    txt = (name) =>
      p.getByText(name, { exact: true }).filter({ visible: true }).first();
  const shot = async (name) => {
    await p.waitForTimeout(160);
    const width = await p.evaluate(() => [
      document.documentElement.scrollWidth,
      innerWidth,
    ]);
    console.log(name, width.join("/"));
    if (process.env.E2E_SHOTS === "1")
      await p.screenshot({ path: name + ".png", animations: "disabled" });
    if (process.env.DOCPILOT_READER_SHOTS && /^(reader|highlight|documents|blankchat|chat|signin|quick|dashboard|ideas|compact)/.test(name))
      await p.screenshot({ path: require("node:path").join(process.env.DOCPILOT_READER_SHOTS, name + ".png"), animations: "disabled" });
    assert(width[0] <= width[1] + 1, "overflow: " + name);
  };
  const mobile = async (name) => {
    await p.setViewportSize({ width: 390, height: 844 });
    await shot(name + "-mobile");
    await p.setViewportSize({ width: 1370, height: 850 });
  };
  const credentials = async (pass = password) => {
    await p.locator("input[name=email]:visible").fill(email);
    await p.locator("input[name=password]:visible").fill(pass);
  };
  try {
    await require("./performance.cjs")(browser, site);
    await p.goto(site + "/");
    await p.getByRole("heading", { name: "欢迎回来" }).waitFor();
    await shot("signin");
    await btn("比文档").click();
    await btn("查看两份原文").click();
    await p.locator(".example-result blockquote").filter({ hasText: "35 天" }).waitFor();
    await shot("signin-demo");
    await p.emulateMedia({ reducedMotion: "reduce" });
    assert.equal(await p.locator(".flight > path").evaluate((el) => getComputedStyle(el).animationName), "none");
    await p.emulateMedia({ reducedMotion: "no-preference" });
    await p.setViewportSize({ width: 768, height: 960 });
    await shot("signin-tablet");
    await p.setViewportSize({ width: 390, height: 844 });
    await shot("signin-mobile");
    await btn("体验示例").click();
    await btn("提要点").click();
    await p.locator("dialog .example-result").filter({ hasText: "工牌" }).waitFor();
    await shot("signin-preview-mobile");
    await p.keyboard.press("Escape");
    await p.setViewportSize({ width: 1370, height: 850 });
    await link("立即注册").click();
    await p.locator("input[name=name]:visible").fill("林知远");
    await mobile("register");
    await credentials();
    await btn("注册并登录").click();
    await txt("你好，林知远").waitFor();
    assert(
      (await p.context().cookies()).some(
        (c) =>
          c.name === "docpilot_session" &&
          c.httpOnly &&
          c.secure &&
          c.path === "/gateway" &&
          c.sameSite === "Strict",
      ),
    );
    await shot("empty");
    await p.emulateMedia({ reducedMotion: "reduce" });
    const grip = p.locator(".rail-grip");
    const checkRail = async (width) => {
      const rail = await p.locator(".rail").boundingBox();
      const toggle = await p.locator(".rail-toggle").boundingBox();
      const main = await p.locator(".work-main").boundingBox();
      assert(rail.width === width && main.x === width && toggle.x + toggle.width / 2 === width);
    };
    await checkRail(234);
    await p.mouse.move(234, 200);
    await p.mouse.down();
    await p.mouse.move(300, 200, { steps: 5 });
    await p.mouse.up();
    await checkRail(300);
    await shot("wide-rail");
    await btn("收起侧边栏").click();
    await p.reload();
    await btn("展开侧边栏").waitFor();
    await checkRail(76);
    await shot("compact");
    await p.setViewportSize({ width: 390, height: 844 });
    assert(await p.locator(".rail-toggle").isHidden());
    await btn("展开菜单").click();
    await link("工作台").waitFor();
    await shot("rail-mobile");
    await btn("收起菜单").click();
    await p.locator(".rail").waitFor({ state: "hidden" });
    await p.setViewportSize({ width: 1370, height: 850 });
    await btn("展开侧边栏").click();
    await checkRail(300);
    await grip.press("ArrowLeft");
    await checkRail(290);
    await grip.dblclick();
    await checkRail(234);
    await p.emulateMedia({ reducedMotion: "no-preference" });
    await p.keyboard.press("Control+k");
    const quick = p.getByRole("combobox", { name: "查找页面、知识库和最近内容" });
    await quick.fill("个人设置");
    await quick.press("Enter");
    await btn("保存更改").waitFor();
    await link("工作台").click();
    await txt("你好，林知远").waitFor();
    console.log("Interactive sign-in, reduced motion, rail preference and keyboard routing OK");
    await link("新建知识库").click();
    await p.locator("input[name=name]:visible").fill("手册");
    await p
      .locator("textarea[name=description]")
      .fill("公司图书馆借阅政策与办理流程");
    await btn("创建知识库").click();
    await btn("编辑 手册").click();
    await p.locator("input[name=name]:visible").fill("员工手册");
    await btn("保存更改").click();
    await txt("员工手册").waitFor();
    await p.getByRole("searchbox").fill("没有匹配");
    await txt("没有匹配的知识库").waitFor();
    await btn("清空搜索").click();
    await shot("library");
    await mobile("library");
    await link("管理文档").click();
    const file = p.locator("input[type=file]");
    await file.setInputFiles({
      name: "bad.doc",
      mimeType: "application/msword",
      buffer: Buffer.from("x"),
    });
    await txt("请将旧版 Word 文档另存为 .docx 后上传。").waitFor();
    await file.setInputFiles({
      name: "借阅手册.pdf",
      mimeType: "application/pdf",
      buffer: fs.readFileSync("policy.pdf"),
    });
    await txt("已就绪").waitFor({ timeout: 60000 });
    await p.locator(".upload-digest strong").waitFor();
    await file.setInputFiles({ name: "同一份.pdf", mimeType: "application/pdf", buffer: fs.readFileSync("policy.pdf") });
    await txt("相同内容已存在于「借阅手册.pdf」，无需重复上传。").waitFor();
    assert.equal(await p.locator(".documents .list-item").count(), 1);
    const bigFile = "进度样例.txt";
    await file.setInputFiles({ name: bigFile, mimeType: "text/plain",
      buffer: Buffer.from("本段是任务进度测试文本，用于检查后台分批索引和断点恢复。".repeat(2200)) });
    const meter = p.locator(".task-center progress");
    await meter.waitFor({ timeout: 45000 });
    await shot("documents-progress");
    await btn("取消处理 " + bigFile).click();
    await btn("恢复处理 " + bigFile).waitFor();
    await p.reload();
    await btn("恢复处理 " + bigFile).click();
    await meter.waitFor({ timeout: 45000 });
    await btn("删除 " + bigFile).click();
    await btn("确认删除").click();
    await btn("删除 " + bigFile).waitFor({state:"hidden"});
    console.log("Long upload, real progress, cancel, reload, resume and deletion during indexing OK");
    await file.setInputFiles({ name: "空白.txt", mimeType: "text/plain", buffer: Buffer.from("   ") });
    await btn("重试 空白.txt").waitFor();
    const retried = p.waitForResponse((r) => r.url().endsWith("/task?action=retry") && r.status() === 200);
    await btn("重试 空白.txt").click();
    await retried;
    await p.reload();
    await btn("重试 空白.txt").waitFor();
    await shot("documents-retry");
    await mobile("documents-retry");
    await btn("删除 空白.txt").click();
    await btn("确认删除").click();
    await btn("重试 空白.txt").waitFor({ state: "hidden" });
    console.log("Duplicate rejected, failed task persisted across refresh and manual retry OK");
    await shot("documents");
    await mobile("documents");
    await txt("借阅手册.pdf").click();
    await txt("试用期员工的借阅期限为 28 天。").waitFor();
    await btn("关闭").click();
    await btn("更新索引").click();
    await txt("当前知识库已完成索引。").waitFor({ timeout: 75000 });
    await link("去提问").click();
    await txt("想了解什么？").waitFor();
    await shot("blankchat");
    await mobile("blankchat");
    await p.setViewportSize({ width: 320, height: 640 });
    await shot("blankchat-compact");
    const draftBox = p.getByRole("textbox", { name: "向知识库提问" });
    const height = await draftBox.evaluate(el => el.offsetHeight);
    await draftBox.fill("原来的草稿");
    assert.equal(await draftBox.evaluate(el => el.offsetHeight), height, "First line shifted the composer");
    assert(await p.locator(".room .send").evaluate(el => {
      const box = el.getBoundingClientRect();
      return box.width > 0 && box.right <= innerWidth && box.bottom <= innerHeight;
    }), "Send button clipped at 320px");
    await p.setViewportSize({ width: 1370, height: 850 });
    await draftBox.press("Alt+/");
    await p.locator(".prompt-list button").first().waitFor();
    await shot("ideas");
    const chosen = await p.locator(".prompt-list button span").first().innerText();
    await p.locator(".prompt-list button").first().click();
    assert.equal(await draftBox.inputValue(), chosen);
    await btn("撤销填入").click();
    assert.equal(await draftBox.inputValue(), "原来的草稿");
    assert.equal(await p.locator(".bubble").count(), 0);
    await draftBox.fill("");
    console.log("Prompt insertion and undo without sending OK");
    await btn("阅读与总结").click();
    await p.locator(".digest-point").nth(1).waitFor();
    assert((await p.locator(".reading-questions button").count()) >= 3);
    await shot("reader");
    await btn("生成 AI 摘要").click();
    await txt("AI 摘要").waitFor({ timeout: 75000 });
    await p.setViewportSize({ width: 390, height: 844 });
    await shot("reader-mobile");
    const suggestion = p.locator(".reading-questions button").first();
    const suggested = await suggestion.innerText();
    await suggestion.click();
    assert.equal(await p.getByRole("textbox", { name: "向知识库提问" }).inputValue(), suggested);
    await btn("阅读与总结").click();
    await btn("关闭阅读器").click();
    await p.setViewportSize({ width: 1370, height: 850 });
    await txt("本地模型").waitFor();
    await p.getByRole("textbox", { name: "向知识库提问" }).fill("你是什么模型");
    await btn("发送问题").click();
    await p.locator(".assistant .answer-text").filter({ hasText: "Qwen3-0.6B" }).waitFor();
    await btn("自由聊天").click();
    const chatInput = p.getByRole("textbox", { name: "自由聊天消息" });
    const prompt = "用一个词描述春天";
    await chatInput.fill(prompt);
    // Hold only the first request. The Stop button must abort it in Chrome.
    const streamPath = "**/messages/stream";
    await p.route(streamPath, () => {}, { times: 1 });
    const [attempt] = await Promise.all([p.waitForRequest(streamPath), btn("发送问题").click()]);
    assert.deepEqual(attempt.postDataJSON(), { mode: "chat", question: prompt });
    await Promise.all([
      p.waitForEvent("requestfailed", (request) => request === attempt),
      btn("停止生成").click(),
    ]);
    await txt("已停止生成。").waitFor();
    assert.equal(await chatInput.inputValue(), prompt);
    assert.equal(await p.locator(".bubble").count(), 2);
    console.log("Stopped a pending chat turn, restored the draft and kept history intact");
    await btn("发送问题").click();
    await p.locator(".assistant .author small").nth(1).waitFor({ timeout: 75000 });
    assert.equal(await p.locator(".sources").count(), 0);
    assert.equal(await btn("自由聊天").getAttribute("aria-pressed"), "true");
    await mobile("free-chat");
    await btn("文档问答").click();
    await btn("管理对话 你是什么模型").click();
    await btn("置顶").click();
    await p.locator(".history .pin").waitFor();
    await btn("管理对话 你是什么模型").click();
    await btn("重命名").click();
    await p.getByLabel("对话标题").fill("测试收藏");
    await btn("保存标题").click();
    await btn("管理对话 测试收藏").waitFor();
    const filter = p.getByRole("searchbox", { name: "搜索对话" });
    await filter.fill("没有匹配的词");
    await txt("未找到匹配的对话。").waitFor();
    await filter.fill("春天");
    await p.locator(".history .thread-name").click();
    await p.locator(".search-hit.user").filter({ hasText: "春天" }).waitFor();
    await btn("有帮助").first().click();
    await p.locator('button[aria-label="有帮助"][aria-pressed="true"]').waitFor();
    // Capture the copy action inside this test page only. Leave the desktop clipboard untouched.
    await p.evaluate(() => Object.defineProperty(navigator, "clipboard", {
      value: { writeText: async (value) => { window.testCopied = value; } }, configurable: true,
    }));
    await btn("复制回答").first().click();
    await txt("已复制").waitFor();
    assert.match(await p.evaluate(() => window.testCopied), /Qwen3-0.6B/);
    await btn("管理对话 测试收藏").click();
    await shot("reader-conversations");
    await btn("管理对话 测试收藏").click();
    const compose = p.getByRole("textbox", { name: "向知识库提问" });
    await compose.fill("保留的草稿");
    await btn("重新生成").nth(1).click();
    await p.locator(".replay-scope").filter({ hasText: "自由聊天" }).waitFor();
    await btn("取消").click();
    await btn("重新生成").first().click();
    await p.locator(".replay-scope").filter({ hasText: "整个知识库" }).waitFor();
    await btn("确认生成").click();
    await btn("重新生成").nth(2).waitFor();
    assert.equal(await compose.inputValue(), "保留的草稿");
    await btn("编辑并重发").first().click();
    await p.getByLabel("修改问题").fill("你是什么模型？");
    await mobile("reader-replay");
    await btn("确认重发").click();
    await btn("重新生成").nth(3).waitFor();
    assert.equal(await compose.inputValue(), "保留的草稿");
    await p.reload();
    await p.locator(".history .pin").waitFor();
    await p.locator('button[aria-label="有帮助"][aria-pressed="true"]').waitFor();
    assert.equal(await btn("重新生成").count(), 4);
    assert.equal(await p.locator(".bubble.user .answer-text").first().innerText(), "你是什么模型");
    assert.equal(await p.locator(".bubble.user .answer-text").last().innerText(), "你是什么模型？");
    await btn("管理对话 测试收藏").click();
    await btn("删除对话 测试收藏").click();
    console.log("Pin, rename, message search, copy, feedback, replay and edited resend OK");
    await btn("确认删除").click();
    await txt("想了解什么？").waitFor();
    console.log("Model identity, free chat and mode switch OK");
    const ask = async (q, n) => {
      await p.getByRole("textbox", { name: "向知识库提问" }).fill(q);
      await btn("发送问题").click();
      await p
        .locator(".sources summary")
        .nth(n - 1)
        .waitFor({ timeout: 75000 });
      const answer = await p
        .locator(".assistant .answer-text:visible")
        .nth(n - 1)
        .innerText();
      assert(answer.trim().length > 0);
      assert(answer.includes("28"));
    };
    await p.evaluate(() => {
      window.fragments = new Set();
      new MutationObserver(() => {
        const text = document.querySelector(
          ".assistant .answer-text:has(i)",
        )?.innerText;
        if (text && !text.includes("检索")) window.fragments.add(text);
      }).observe(document.body, {
        characterData: true,
        subtree: true,
        childList: true,
      });
    });
    await ask("试用期员工的借阅期限是多久？", 1);
    const previews = await p.evaluate(() => window.fragments.size);
    console.log("Distinct progressive text previews in browser", previews);
    assert(previews > 1);
    await p.locator(".sources summary").first().click();
    assert(
      (await p.locator(".sources summary").first().innerText()).includes("2"),
    );
    assert((await p.locator("blockquote").first().innerText()).includes("28"));
    await p.locator(".pdf-paper canvas").waitFor();
    await p.locator(".pdf-text mark").first().waitFor();
    assert.equal(await p.getByRole("textbox", { name: "跳转页码" }).inputValue(), "2");
    const marked = await p.locator(".pdf-text mark").allTextContents();
    assert(marked.join("").includes("28"));
    await shot("highlight");
    const textLayer = await p.locator(".pdf-text").elementHandle();
    const desktopCanvas = await p.locator(".pdf-paper canvas").elementHandle();
    await p.setViewportSize({ width: 390, height: 844 });
    await p.waitForFunction(node => !node.isConnected, desktopCanvas);
    assert(await textLayer.evaluate(node => node.isConnected), "PDF text layer detached during resize");
    await p.locator(".pdf-text mark").first().waitFor();
    await shot("highlight-mobile");
    await p.locator(".pdf-text").selectText();
    await btn("划词提问").click();
    assert((await compose.inputValue()).includes("28"));
    assert.equal(await p.locator(".assistant").count(), 1);
    await compose.fill("");
    await btn("阅读与总结").click();
    console.log("Mobile PDF selection fills the draft without submitting OK");
    await btn("放大").click();
    await btn("上一页").click();
    assert.equal(await p.getByRole("textbox", { name: "跳转页码" }).inputValue(), "1");
    await btn("下一页").click();
    await btn("关闭阅读器").click();
    await p.setViewportSize({ width: 1370, height: 850 });
    console.log("Digest, mobile question, PDF page, highlighted quote and navigation OK");
    await shot("chat");
    await mobile("chat");
    await ask("具体是几天？", 2);
    await p.reload();
    await p.locator(".assistant .answer-text:visible").nth(1).waitFor();
    console.log("two turns persisted");
    // Static Markdown fixture in this browser only. Do not change stored history.
    const historyPattern = /\/messages\?latest=true&limit=40$/;
    const fakeHistory = async (route) => {
      const rows = [
        { id: "demo-q", role: "user", content: "示例", answered: null, citations: [] },
        { id: "demo-a", role: "assistant", content: "", answered: true, citations: [] },
      ];
      rows[1].content = [
        "## 读书笔记", "", "| 项目 | 期限 |", "| --- | --- |", "| 借书 | 28 天 |", "",
        "```js", "const days = 28;", "```", "", "公式 $x^2$。", "",
        "![不会加载的图片](/not-a-real-picture.png)", "<iframe></iframe>",
      ].join("\n");
      await route.fulfill({ json: rows });
    };
    await p.route(historyPattern, fakeHistory);
    await p.reload();
    const md = p.locator(".assistant .markdown").first();
    await md.locator(".katex").first().waitFor();
    assert((await md.locator("table").innerText()).includes("28 天"));
    assert((await md.locator("pre code").innerText()).includes("const days"));
    assert.equal(await md.locator("img, iframe").count(), 0);
    await p.unroute(historyPattern, fakeHistory);
    await p.reload();
    await p.locator(".assistant .answer-text:visible").nth(1).waitFor();
    console.log("Markdown table, code, math and blocked embedded media OK");

    await link("文档管理").click();
    const additions = [
      ["修订版.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", fs.readFileSync("revised.docx")],
      ["附录.txt", "text/plain", Buffer.from("试用期员工的借阅期限为 35 天。\n请按时归还。")],
      ["新规.md", "text/markdown", Buffer.from("# 图书借阅\n试用期员工的借阅期限为 42 天。\n请按时归还。")],
    ];
    // Hold a simulated failure on the first file. Stopping must prevent the second POST.
    const uploads = /\/gateway\/knowledge-bases\/[^/]+\/documents\?background=true$/;
    let release;
    const hold = new Promise((resolve) => { release = resolve; });
    let posted = 0;
    const paused = async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      posted++;
      await hold;
      await route.fulfill({ status: 415, json: { detail: "Unsupported test file" } });
    };
    await p.route(uploads, paused);
    await file.setInputFiles(additions.slice(0, 2).map(([name, mimeType, buffer]) => ({ name, mimeType, buffer })));
    try { await btn("停止后续上传").click(); } finally { release(); }
    await txt("已跳过").waitFor();
    assert.equal(posted, 1);
    await p.unroute(uploads, paused);
    await btn("收起上传队列").click();
    console.log("Stop queued uploads before the next POST OK");
    await file.setInputFiles([
      ...additions.map(([name, mimeType, buffer]) => ({ name, mimeType, buffer })),
      { name: "不支持.doc", mimeType: "application/msword", buffer: Buffer.from("invalid") },
    ]);
    await txt("已上传 3 / 4 · 1 份失败").waitFor({ timeout: 60000 });
    for (const [name] of additions) await btn("删除 " + name).waitFor();
    assert.equal(await p.locator(".file-queue progress").getAttribute("value"), "4");
    await shot("documents-batch");
    await mobile("documents-batch");
    await btn("收起上传队列").click();
    await p.reload();
    const toggleTasks = p.locator(".task-toggle");
    await toggleTasks.waitFor();
    if (await toggleTasks.getAttribute("aria-expanded") === "false") await toggleTasks.click();
    await p.locator(".documents .status.ready").nth(3).waitFor({timeout: 90000});
    if (await toggleTasks.getAttribute("aria-expanded") === "false") await toggleTasks.click();
    await p.locator(".task-center li[data-state=completed]").nth(3).waitFor();
    await shot("documents-completed");
    await mobile("documents-completed");
    console.log("Background indexing survived leaving the upload page OK");
    await p.getByLabel("文档格式").selectOption("docx");
    assert.equal(await p.locator(".documents .list-item").count(), 1);
    await p.getByRole("searchbox", { name: "搜索文档" }).fill("不存在");
    await btn("清空筛选").click();
    await p.getByLabel("文档排序").selectOption("name");
    assert.equal(await p.locator(".documents .list-item").count(), 4);
    await shot("documents-mixed");
    console.log("Batch progress, per-file errors, filtering and sort OK");
    await btn("更新索引").click();
    await txt("当前知识库已完成索引。").waitFor({ timeout: 90000 });
    await link("去提问").click();
    await btn("多文档问答与对比").click();
    const checkDoc = (name) => p.getByRole("checkbox", { name, exact: true });
    for (const name of ["借阅手册.pdf", ...additions.map((row) => row[0])]) await checkDoc(name).check();
    await shot("reader-select");
    await mobile("reader-select");
    await btn("应用选择").click();
    await txt("本地对比").waitFor();
    await btn("发送问题").click();
    const comparison = p.locator(".assistant .markdown").first();
    await comparison.locator("table").waitFor();
    assert((await comparison.innerText()).includes("有差异"));
    for (const value of ["28 天", "35 天", "42 天"]) assert((await comparison.innerText()).includes(value));
    await shot("reader-multidoc");
    await mobile("reader-multidoc");
    await p.locator(".sources summary").filter({ hasText: "修订版.docx" }).first().click();
    await p.locator(".text-viewport mark").waitFor();
    assert((await p.locator(".text-viewport mark").innerText()).includes("35 天"));
    await shot("reader-word");
    await p.locator(".text-viewport article").selectText();
    await btn("记笔记").click();
    await p.getByLabel("笔记内容", { exact: true }).fill("记录新期限");
    await btn("保存笔记").click();
    await txt("已保存到「收藏与笔记」").waitFor();
    await btn("收藏回答").first().click();
    await btn("取消收藏").waitFor();
    await btn("关闭阅读器").click();
    await p.reload();
    await txt("本地对比").waitFor();
    await btn("重新生成").first().click();
    const replay = await p.locator(".replay-scope").innerText();
    assert(replay.includes("修订版.docx") && replay.includes("新规.md") && replay.includes("本地对比"));
    await btn("取消").click();
    await btn("多文档问答与对比").click();
    await btn("联合问答").click();
    await checkDoc("附录.txt").uncheck();
    await checkDoc("新规.md").uncheck();
    await btn("应用选择").click();
    await p.getByRole("textbox", { name: "向知识库提问" }).fill("试用期员工的借阅期限分别是多少天？");
    await btn("发送问题").click();
    await btn("重新生成").nth(1).waitFor({timeout: 90000});
    const joint = p.locator(".assistant").nth(1);
    await shot("reader-joint");
    console.log("Joint answer", (await joint.locator(".answer-text").innerText()).slice(0, 140));
    assert.equal(await joint.locator(".sources summary").count(), 2);
    const reply = await joint.locator(".answer-text").innerText();
    assert(reply.includes("28") && reply.includes("35") && !reply.includes("42 天"));
    assert.equal(await joint.locator(".sources summary").filter({ hasText: /新规|附录/ }).count(), 0);
    console.log("Four formats, local comparison, original DOCX quote, saved scope and joint answer OK");
    for (const doc of ["修订版.docx", "新规.md"]) {
      await btn("快速打开").click();
      await quick.fill(doc);
      await p.getByRole("dialog", { name: "快速打开" }).getByRole("option").filter({ hasText: doc }).click();
      await p.locator(".reader select").waitFor();
      await p.waitForFunction((name) => document.querySelector(".reader select")?.selectedOptions[0]?.text === name, doc);
      await p.locator(".digest-point").first().waitFor();
    }
    console.log("Same-page quick navigation resets the active document OK");
    await link("收藏与笔记").click();
    await txt("记录新期限").waitFor();
    await p.reload();
    await txt("记录新期限").waitFor();
    assert.equal(await p.locator(".book-item").count(), 2);
    await btn("编辑笔记").click();
    await p.getByLabel("笔记内容", { exact: true }).fill("修订版中借阅期改为 35 天。");
    await btn("保存笔记").click();
    await txt("修订版中借阅期改为 35 天。").waitFor();
    await btn("新建笔记").click();
    await p.getByLabel("笔记内容", { exact: true }).fill("临时待办");
    await btn("保存笔记").click();
    await p.locator(".note-body").filter({ hasText: "临时待办" }).waitFor();
    await p.getByLabel("搜索收藏与笔记").fill("临时待办");
    await p.locator(".book-item").filter({ hasText: "临时待办" }).getByRole("button", { name: "删除笔记" }).click();
    await btn("确认删除").click();
    await txt("没有匹配的内容").waitFor();
    await p.getByLabel("搜索收藏与笔记").fill("");
    await p.locator(".book-tabs button").first().click();
    await p.locator(".book-item .markdown strong").first().waitFor();
    await shot("reader-notebook");
    await btn("展开全文").click();
    await p.locator(".book-item .markdown table").waitFor();
    await btn("收起").click();
    await mobile("reader-notebook");
    await link("查看原文").click();
    await p.locator(".text-viewport mark").waitFor();
    assert((await p.locator(".text-viewport mark").innerText()).includes("35"));
    await link("收藏与笔记").click();
    await link("回到对话").click();
    await p.locator(".assistant.search-hit").waitFor();
    await btn("取消收藏").click();
    await p.locator(".assistant.search-hit").getByRole("button", {name:"收藏回答"}).click();
    await btn("取消收藏").waitFor();
    console.log("Saved answer, note CRUD, search, source and answer jumps OK");
    await link("文档管理").click();
    await file.setInputFiles(["guide.png", "mixed.pdf"]);
    await p.locator(".documents .status.ready").nth(5).waitFor({timeout: 90000});
    await p.getByLabel("文档格式").selectOption("image");
    const pictures = p.locator(".documents .list-item");
    assert.equal(await pictures.count(), 1);
    assert.match(await pictures.innerText(), /guide\.png[\s\S]*本地 OCR/);
    await pictures.getByRole("link", {name:"阅读与总结"}).click();
    await btn("原图与文字").click();
    await p.waitForFunction(() => document.querySelector(".original-image img")?.naturalWidth === 1400);
    await p.locator(".text-viewport article").filter({hasText:"2026"}).waitFor();
    await shot("reader-ocr-image");
    await mobile("reader-ocr-image");
    await btn("放大原图").click();
    await btn("缩小原图").click();
    await p.getByLabel("选择阅读文档").selectOption({label:"mixed.pdf"});
    await btn("PDF 原文").click();
    await p.locator(".pdf-text").filter({hasText:"Native text only"}).waitFor();
    assert.equal(await p.locator(".ocr-text").count(), 0);
    await btn("下一页").click();
    await p.getByLabel("PDF 第 2 页").waitFor();
    assert.equal(await p.locator(".ocr-text").count(), 0);
    await btn("下一页").click();
    await p.locator(".ocr-text summary").click();
    const scan = p.locator(".ocr-text article").filter({hasText:"2026"});
    await scan.waitFor();
    await p.getByLabel("PDF 第 3 页").locator("canvas").waitFor();
    await shot("reader-ocr-page");
    await mobile("reader-ocr-page");
    await scan.selectText();
    await btn("划词提问").click();
    assert((await compose.inputValue()).includes("2026"));
    await compose.fill("");
    await link("文档管理").click();
    await p.locator(".documents .status.ready").nth(5).waitFor();
    console.log("OCR image comparison, mixed PDF page numbers and selection OK");
    // Check all six originals in the backup, along with vectors and messages.
    console.log("BACKUP_READY");
    const [ack] = await once(process.stdin, "data");
    process.stdin.pause();
    assert.equal(ack.toString().trim(), "continue");
    await link("工作台").click();
    await txt("开始提问").waitFor();
    await shot("dashboard");
    assert.deepEqual(await p.locator(".desk-book b").allTextContents(), ["1", "1"]);
    assert.equal(await p.locator(".week-chart span").count(), 7);
    await btn("快速打开").click();
    await p.locator(".quick-results button").filter({hasText:"最近对话"}).first().waitFor();
    await shot("quick");
    await quick.press("ArrowDown");
    await quick.fill("修订版");
    await p.locator(".quick-results button").filter({hasText:"修订版.docx"}).waitFor();
    await mobile("quick");
    await p.keyboard.press("Escape");
    await mobile("dashboard");
    await p.setViewportSize({ width: 768, height: 960 });
    await shot("dashboard-tablet");
    await p.setViewportSize({ width: 1370, height: 850 });
    await link("个人设置").click();
    await p.locator('input[placeholder="输入显示名称"]').fill("小林");
    await btn("保存更改").click();
    await txt("已保存").waitFor();
    await shot("settings");
    await mobile("settings");
    await btn("退出当前账号").click();
    await p.getByRole("heading", { name: "欢迎回来" }).waitFor();
    await link("立即注册").click();
    await p.locator("#register-password:visible").waitFor();
    await credentials();
    await btn("注册并登录").click();
    await txt("此邮箱已注册，请直接登录。").waitFor();
    await link("直接登录").click();
    // Both forms have email fields. Wait for the login route to finish switching.
    await p.waitForURL(site + "/login");
    await p.locator("#login-password:visible").waitFor();
    await credentials("badpassword");
    await btn("登录").click();
    await txt("邮箱或密码不正确。").waitFor();
    await credentials();
    await btn("登录").click();
    await txt("你好，小林").waitFor();
    await p.setViewportSize({ width: 390, height: 844 });
    await btn("展开菜单").click();
    await link("智能问答").click();
    await btn("历史对话").click();
    await p.locator("dialog .thread-name").first().click();
    await p.locator(".assistant .answer-text:visible").nth(1).waitFor();
    await btn("历史对话").click();
    await p.locator("dialog .thread button[aria-expanded]").first().click();
    await shot("reader-history-mobile");
    await p.locator("dialog .thread-options .delete").first().click();
    await btn("确认删除").click();
    await txt("想了解什么？").waitFor();
    await btn("展开菜单").click();
    await link("文档管理").click();
    for (const [name] of [...additions, ["guide.png"], ["mixed.pdf"]]) {
      await btn("删除 " + name).click();
      await btn("确认删除").click();
      await btn("删除 " + name).waitFor({ state: "hidden" });
    }
    await btn("删除 借阅手册.pdf").click();
    await btn("确认删除").click();
    await txt("还没有文档").waitFor();
    await btn("展开菜单").click();
    await link("知识库").click();
    await btn("删除 员工手册").click();
    await btn("确认删除").click();
    await txt("创建第一个知识库").waitFor();
    console.log("Mobile navigation, history, three deletion confirmations OK");
    assert.equal(errors.length, 0);
    console.log("Browser test passed");
  } catch (e) {
    console.log(
      "Browser exception",
      e.message.replaceAll(email, "[email]").replaceAll(password, "[password]").slice(0, 900),
      "Page errors:",
      errors.slice(0, 2),
    );
    console.log("At", new URL(p.url()).pathname);
    if (process.env.DOCPILOT_READER_SHOTS) {
      console.log("Reader notices", await p.locator(".notice,.quote-strip strong").allTextContents());
      await shot("reader-fail");
    }
    if (process.env.E2E_SHOTS === "1")
      await p.screenshot({ path: "fail.png", animations: "disabled" });
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.log(e.message.slice(0, 220));
  process.exitCode = 1;
});
