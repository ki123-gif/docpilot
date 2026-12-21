// Production UI with synthetic GET responses in a separate browser context.
// Assert work counts and scroll stability. Frame times are diagnostics, not CI thresholds.
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");

module.exports = async function performanceCheck(browser, site) {
  const base = { id: randomUUID(), name: "测试库" };
  const thread = { id: randomUUID(), title: "借阅办法", knowledge_base_id: base.id,
    message_count: 160, updated_at: new Date().toISOString() };
  const docs = Array.from({ length: 240 }, (_, i) => ({
    id: randomUUID(), knowledge_base_id: base.id, filename: "通知" + i + ".txt", page_count: 40,
    chunk_count: 40, indexed_chunks: 40, ocr_pages: [], status: "ready", task: "completed",
    size_bytes: 10331, created_at: thread.updated_at,
  }));
  const messages = Array.from({ length: 160 }, (_, i) => ({
    id: randomUUID(), position: i + 1, conversation_id: thread.id, role: i % 2 ? "assistant" : "user",
    mode: "auto", citations: [], answered: !!(i % 2),
    content: i % 2 ? "**答复 " + i + "**\n\n- 借阅期为 28 天。\n- 需出示有效证件，归还后可以重新借阅。"
      : "第 " + (i / 2 + 1) + " 轮借阅期限？",
  }));
  let docRows = 0, docCalls = 0, overviews = 0, messageRows = 0;
  const errors = [];
  const p = await browser.newPage({ viewport: { width: 1370, height: 850 }, locale: "zh-CN" });
  try {
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => errors.push(e.message.slice(0, 150)));
    await p.route("**/gateway/**", async (route) => {
      const { pathname, searchParams } = new URL(route.request().url());
      const offset = Number(searchParams.get("offset") || 0);
      const limit = Number(searchParams.get("limit") || 20);
      const slice = (rows) => rows.slice(offset, offset + limit);
      if (route.request().method() !== "GET") return route.abort();
      let json;
      if (pathname.endsWith("/auth/me")) json = { id: "demo", email: "mock@example.com", generation: "local" };
      else if (pathname.endsWith("/knowledge-bases")) json = [base];
      else if (pathname.endsWith("/conversations")) json = [thread];
      else if (pathname.endsWith("/documents")) {
        const ids = searchParams.getAll("ids");
        json = slice(ids.length ? docs.filter(d => ids.includes(d.id)) : docs);
        docRows += json.length;
        docCalls++;
      } else if (pathname.endsWith("/overview")) {
        overviews++;
        json = { points: [], outline: [], questions: ["有什么要求？"], overview: "测试", readable_pages: 40 };
      } else if (pathname.endsWith("/messages")) {
        json = searchParams.has("latest") ? messages.slice(-limit) : slice(messages);
        messageRows += json.length;
      } else {
        errors.push("Unexpected request: " + pathname);
        return route.abort();
      }
      await route.fulfill({ json });
    });

    const chat = site + "/chat?base=" + base.id + "&thread=" + thread.id;
    await p.goto(chat, { waitUntil: "domcontentloaded" });
    await p.getByText("答复 159", { exact: true }).waitFor();
    assert.equal(await p.locator(".log .bubble").count(), 40);
    assert.equal(messageRows, 40);
    const input = p.locator(".room textarea").first();
    await input.focus();
    const latency = await input.evaluate(async (el) => {
      const values = [];
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
      for (const ch of "请告诉我这份文档中的借阅规则") {
        await new Promise(r => requestAnimationFrame(r));
        const start = performance.now();
        setter.call(el, el.value + ch);
        el.dispatchEvent(new Event("input", { bubbles: true }));
        await new Promise(r => requestAnimationFrame(r));
        values.push(Math.round(performance.now() - start));
      }
      return values.slice(2).sort((a, b) => a - b);
    });
    console.log("Initial messages", messageRows, "input to next frame (ms)", latency.join(","));
    assert.equal(await input.inputValue(), "请告诉我这份文档中的借阅规则");
    for (const count of [140, 160]) {
      const anchor = await p.locator(".log .bubble").first().elementHandle();
      const y = await p.locator(".log").evaluate(el => {
        el.scrollTop = 0;
        return el.querySelector(".bubble").getBoundingClientRect().top;
      });
      await p.waitForFunction(n => document.querySelectorAll(".log .bubble").length === n, count);
      const delta = await anchor.evaluate((el, old) => el.getBoundingClientRect().top - old, y);
      assert(Math.abs(delta) < 3, "Scroll anchor moved by " + delta);
    }
    assert.equal(messageRows, 160);
    await p.getByText("第 1 轮借阅期限？", { exact: true }).waitFor({ state: "attached" });
    await p.getByRole("button", { name: "阅读与总结", exact: true }).click();
    await p.locator(".digest").waitFor();
    for (const item of [docs[1], docs[0]]) {
      await p.getByLabel("选择阅读文档").selectOption(item.id);
      await p.locator(".digest").waitFor();
    }
    assert.equal(overviews, 2);
    await p.goto(chat + "&message=" + messages[1].id, { waitUntil: "domcontentloaded" });
    await p.locator(".log .search-hit").filter({ hasText: "答复 1" }).waitFor();
    Object.assign(docs[0], { task: "indexing", status: "processing", indexed_chunks: 1 });
    await p.goto(site + "/documents?base=" + base.id, { waitUntil: "domcontentloaded" });
    await p.locator(".documents .list-item").nth(239).waitFor();
    docRows = docCalls = 0;
    await p.waitForTimeout(5000);
    console.log("Five-second document refresh: requests", docCalls, "rows", docRows);
    assert(docCalls > 0 && docRows === docCalls && docCalls <= 4);
    Object.assign(docs[0], { task: "completed", status: "ready", indexed_chunks: 40 });
    await p.locator(".documents .status.ready").nth(239).waitFor();
    assert.deepEqual(errors, []);
    console.log("Long chat, scroll stability, saved-message jump, digest reuse and polling OK");
  } finally {
    await p.context().close();
  }
};
