import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

// api-client 的 TS 源内相对导入不带扩展名（如 ./errors），按打包器的解析规则补 .ts。
registerHooks({ resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("./") && !/\.[a-z]+$/.test(specifier)) return nextResolve(`${specifier}.ts`, context);
  return nextResolve(specifier, context);
} });
const { createSseParser } = await import("./sse.ts");

// 守护的不变式（SSE 增量解析器；后端实际帧格式见 fireside_server/sse.py：
// "id: …\nevent: …\ndata: {json}\n\n" 数据帧、": connected" 注释帧、"event: heartbeat" 心跳帧）：
// 1. 空行派发一帧：event 缺省 "message"，多行 data 以 "\n" 连接；无 id 的帧继承上一个 id（Last-Event-ID 续传）。
// 2. 增量分帧：任意切块（含 \r\n 被劈开、字段值劈成两半）与一次性喂入产出完全相同；
//    行尾孤立的 \r 先缓冲，等下一块判定是不是 \r\n。
// 3. 行协议：\n、\r\n、\r 三种行终止都接受；":" 开头的注释行忽略；字段冒号后至多剥一个前导空格；
//    retry 等未知字段按规范接受但不产生帧、不影响后续解析。
// 4. 没有空行收尾的残帧不派发（缓冲跨 chunk 存活，等下一块补完；流结束时就此丢弃）。

const parse = (chunks) => {
  const parser = createSseParser();
  return { messages: chunks.flatMap((chunk) => parser.push(chunk)), parser };
};
const brief = (messages) => messages.map(({ id, event, data }) => [id, event, data]);

test("standard frames dispatch on the blank line with the server's exact shapes", () => {
  const wire = ': connected\n\nid: sse_1\nevent: event.appended\ndata: {"seq":1}\n\nevent: heartbeat\ndata: {"payload":{}}\n\n';
  const { messages, parser } = parse([wire]);
  assert.deepEqual(brief(messages), [
    ["sse_1", "event.appended", '{"seq":1}'],
    ["sse_1", "heartbeat", '{"payload":{}}'], // 无 id 的帧继承上一个 id
  ]);
  assert.equal(parser.lastEventId, "sse_1");
});

test("multi-line data joins with newlines and the default event name is message", () => {
  const { messages } = parse(["data: 第一行\ndata: 第二行\n\n"]);
  assert.deepEqual(brief(messages), [[undefined, "message", "第一行\n第二行"]]);
});

test("splitting the stream at any boundary yields the same messages as one shot", () => {
  const wire = [
    ": connected", "",
    "id: sse_1", "event: event.appended", 'data: {"seq":1}', "",
    "event: heartbeat", 'data: {"payload":{}}', "",
    "id: sse_2", "data: 第一行", "data: 第二行", "",
    "retry: 5000", ": keep-alive", "data: end", "",
  ].join("\n") + "\n";
  const once = parse([wire]).messages;
  for (const size of [1, 2, 3, 7]) {
    const chunks = wire.match(new RegExp(`.{1,${size}}`, "gsu")) ?? [];
    assert.deepEqual(parse(chunks).messages, once, `chunk size ${size}`);
  }
  assert.deepEqual(brief(once), [
    ["sse_1", "event.appended", '{"seq":1}'],
    ["sse_1", "heartbeat", '{"payload":{}}'],
    ["sse_2", "message", "第一行\n第二行"],
    ["sse_2", "message", "end"], // retry 与注释行不产生帧、不影响后续
  ]);
});

test("\\r, \\r\\n and \\n all terminate lines, and a lone trailing \\r waits for the next chunk", () => {
  assert.deepEqual(brief(parse(["id: 1\revent: e\rdata: x\r\r\n"]).messages), [["1", "e", "x"]]);
  assert.deepEqual(brief(parse(["id: 2\r\nevent: e\r\ndata: x\r\n\r\n"]).messages), [["2", "e", "x"]]);
  // \r\n 被劈成两块：孤立的 \r 先缓冲，等下一块到齐才判定行终止
  const split = parse(["id: 3\r", "\nevent: e\r", "\ndata: y\r", "\n\r", "\n"]);
  assert.deepEqual(brief(split.messages), [["3", "e", "y"]]);
});

test("field parsing strips the colon and at most one leading space; unknown fields are ignored", () => {
  const { messages } = parse([
    "event:nospace\ndata:no-space\n\n",
    "data: one-space\n\n",
    "data:  two-spaces\n\n",
    "retry: 5000\ndata: after-retry\n\n",
  ]);
  assert.deepEqual(brief(messages), [
    [undefined, "nospace", "no-space"],
    [undefined, "message", "one-space"],
    [undefined, "message", " two-spaces"], // 第二个空格属于字段值
    [undefined, "message", "after-retry"],
  ]);
});

test("the id buffer persists across frames and updates even from frames that never dispatch", () => {
  const parser = createSseParser();
  assert.deepEqual(parser.push("id: sse_a\n\n"), []); // 只有 id、没有 data/event：不派发
  assert.equal(parser.lastEventId, "sse_a");
  assert.deepEqual(brief(parser.push("data: x\n\n")), [["sse_a", "message", "x"]]);
  assert.deepEqual(parser.push("id: sse_b\n"), []); // 残帧：字段已入缓冲、帧未派发
  assert.equal(parser.lastEventId, "sse_b");
  assert.deepEqual(brief(parser.push("data: y\n\n")), [["sse_b", "message", "y"]]);
});

test("a frame without its terminating blank line never dispatches, but the buffer survives", () => {
  const parser = createSseParser();
  assert.deepEqual(parser.push("event: x\ndata: half"), []);
  assert.deepEqual(brief(parser.push(" still buffered\n\n")), [[undefined, "x", "half still buffered"]]);
  assert.deepEqual(parser.push("data: dropped"), []); // 流结束时的残帧就此丢弃，由重连的 Last-Event-ID 续传兜底
});

test("a data field with an empty value dispatches an empty payload instead of being skipped", () => {
  assert.deepEqual(brief(parse(["data:\n\n"]).messages), [[undefined, "message", ""]]);
  assert.deepEqual(brief(parse(["data\n\n"]).messages), [[undefined, "message", ""]]); // 无冒号的字段行值为空
});

test("a frame with an event name but no data line still dispatches with empty data", () => {
  // 本实现的刻意选择：只有 event 名的帧也派发（消费侧把空 data 当作 {} 信封解析）。
  assert.deepEqual(brief(parse(["event: stream.resync\n\n"]).messages), [[undefined, "stream.resync", ""]]);
});
