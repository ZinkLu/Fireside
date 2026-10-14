import assert from "node:assert/strict";
import { test } from "node:test";
import { QueryClient } from "@tanstack/react-query";
import {
  assistantUrl,
  belongsToWorld,
  cacheCompletedConversation,
  clearSourceContext,
  completeConversationTurn,
  conversationKey,
  draftForLaunch,
  emptyConversationDraft,
  moveConversationDraft,
  recoverConversationReply,
  sameConversation,
  targetFromSearch,
} from "./conversationState.ts";

const draft = {
  content: "为旧港补充一段历史",
  mode: "edit",
  selectedText: "旧港",
  entityId: "harbor",
  contextEntityId: "chronicle",
  webSearch: true,
  searchQuery: "旧港 原作设定",
};

test("refresh restores the explicit world and escaped session without falling back to another world", () => {
  const target = { worldId: "世界 & A", sessionId: "session+?=一" };
  const url = new URL(assistantUrl(target), "https://fireside.example");
  assert.deepEqual(targetFromSearch(url.search, "unrelated-world"), target);
  assert.deepEqual(targetFromSearch("?session=existing", "current-world"), { worldId: "current-world", sessionId: "existing" });
  assert.deepEqual(targetFromSearch("?world=chosen&session=", "fallback"), { worldId: "chosen", sessionId: undefined });
});

test("draft identity separates worlds, sessions and new conversations even for delimiter-like IDs", () => {
  const targets = [
    { worldId: "a", sessionId: "b:c" },
    { worldId: "a:b", sessionId: "c" },
    { worldId: "a", sessionId: "other" },
    { worldId: "other", sessionId: "b:c" },
    { worldId: "a" },
  ];
  assert.equal(new Set(targets.map(conversationKey)).size, targets.length);
  assert.equal(sameConversation({ worldId: "a" }, { worldId: "a", sessionId: "" }), true);
  assert.equal(sameConversation(targets[0], targets[3]), false);
});

test("creating a persisted session moves the unsent draft and context without overwriting other conversations", () => {
  const unsaved = { worldId: "world-a" };
  const saved = { worldId: "world-a", sessionId: "created-session" };
  const historical = { worldId: "world-a", sessionId: "old-session" };
  const foreign = { worldId: "world-b" };
  const historyDraft = { ...emptyConversationDraft, content: "历史会话的草稿" };
  const foreignDraft = { ...emptyConversationDraft, content: "另一个世界" };
  const source = {
    [conversationKey(unsaved)]: draft,
    [conversationKey(historical)]: historyDraft,
    [conversationKey(foreign)]: foreignDraft,
  };
  const moved = moveConversationDraft(source, unsaved, saved);
  assert.deepEqual(moved[conversationKey(saved)], draft);
  assert.equal(Object.hasOwn(moved, conversationKey(unsaved)), false);
  assert.deepEqual(moved[conversationKey(historical)], historyDraft);
  assert.deepEqual(moved[conversationKey(foreign)], foreignDraft);
  assert.deepEqual(source[conversationKey(unsaved)], draft);
  assert.equal(Object.hasOwn(source, conversationKey(saved)), false);
  assert.equal(moveConversationDraft(moved, saved, saved), moved);
});

test("opening the same conversation on the page or drawer preserves every unsent field", () => {
  const page = draftForLaunch(draft, { surface: "page", worldId: "world-a", sessionId: "session" });
  const drawer = draftForLaunch(page, { surface: "drawer", worldId: "world-a", sessionId: "session" });
  assert.deepEqual(page, draft);
  assert.deepEqual(drawer, draft);
  assert.deepEqual(draftForLaunch(drawer, { mode: "ask" }), { ...draft, mode: "ask" });
});

test("launching a selection from another entry clears a previous edit target and replaces its source", () => {
  const selection = draftForLaunch(draft, {
    prompt: "为这段选词创建词条",
    selectedText: "月影塔",
    contextEntityId: "new-source",
    surface: "drawer",
  });
  assert.equal(selection.content, "为这段选词创建词条");
  assert.equal(selection.entityId, undefined);
  assert.equal(selection.contextEntityId, "new-source");
  assert.equal(selection.selectedText, "月影塔");
  const freshPrompt = draftForLaunch(selection, { prompt: "另起一个独立设定" });
  assert.equal(freshPrompt.entityId, undefined);
  assert.equal(freshPrompt.contextEntityId, undefined);
  assert.equal(freshPrompt.selectedText, undefined);
  assert.equal(draft.entityId, "harbor");
});

test("clearing source context removes entity and selection references while preserving unsent text and research settings", () => {
  assert.deepEqual(clearSourceContext(draft), {
    ...draft,
    selectedText: undefined,
    entityId: undefined,
    contextEntityId: undefined,
  });
  assert.equal(draft.selectedText, "旧港");
  assert.equal(draft.contextEntityId, "chronicle");
});

test("a session can be displayed or sent to only after its loaded world matches the requested world", () => {
  assert.equal(belongsToWorld(undefined, "world-a"), false);
  assert.equal(belongsToWorld({ world_id: "world-b" }, "world-a"), false);
  assert.equal(belongsToWorld({ world_id: "world-a" }, "world-a"), true);
  assert.equal(belongsToWorld({ world_id: "world-a" }, ""), false);
});

const session = { id: "session", world_id: "world-a", title: "人物关系", loop: "codex", created_at: "2026-10-14T00:00:00Z", updated_at: "2026-10-14T00:01:00Z" };
const reply = { session, message: { id: "assistant-1", session_id: session.id, role: "assistant", content: "关系清晰。", citations: [], created_at: session.updated_at }, proposal: null };

test("the complete frame replaces pending content with one complete turn before the history refetch", () => {
  const previous = { session, messages: [], proposals: [] };
  const completed = completeConversationTurn(previous, reply, "  检查关系  ");
  assert.deepEqual(completed.messages.map(({ role, content }) => ({ role, content })), [
    { role: "user", content: "检查关系" },
    { role: "assistant", content: "关系清晰。" },
  ]);
  assert.equal(previous.messages.length, 0);
  assert.deepEqual(completeConversationTurn(completed, reply, "检查关系"), completed);
  const fetched = { ...completed, messages: [{ ...completed.messages[0], id: "server-user-1" }, reply.message] };
  assert.deepEqual(completeConversationTurn(fetched, reply, "检查关系"), fetched);
});

test("a disconnected complete frame recovers only a newly saved complete turn, even when an old prompt repeats", () => {
  const previous = completeConversationTurn(undefined, reply, "检查关系");
  assert.equal(recoverConversationReply(previous, previous, "检查关系"), undefined);
  const nextReply = { ...reply, message: { ...reply.message, id: "assistant-2" } };
  const current = completeConversationTurn(previous, nextReply, "检查关系");
  assert.deepEqual(recoverConversationReply(previous, current, " 检查关系 "), nextReply);
  assert.equal(recoverConversationReply(previous, { ...current, messages: current.messages.slice(0, -1) }, "检查关系"), undefined);
  assert.equal(recoverConversationReply(previous, current, "另一份请求"), undefined);
});

test("closing the drawer during a history read cannot let its late response erase a completed turn", async () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  const key = ["authoring-session", session.id];
  const previous = { session, messages: [], proposals: [] };
  qc.setQueryData(key, previous);
  const delayed = Promise.withResolvers();
  // No observers: the drawer is closed. Deliberately ignore AbortSignal, like a response already in flight.
  const oldRead = qc.query({ queryKey: key, queryFn: () => delayed.promise, staleTime: 0 }).catch(() => undefined);
  await cacheCompletedConversation(qc, key, reply, "检查关系");
  delayed.resolve(previous);
  await oldRead;
  assert.deepEqual(qc.getQueryData(key).messages.map((message) => message.role), ["user", "assistant"]);
  assert.equal(qc.getQueryData(key).messages[1].id, reply.message.id);
  assert.equal(qc.getQueryState(key).isInvalidated, true);
  const saved = { ...qc.getQueryData(key), messages: [{ ...qc.getQueryData(key).messages[0], id: "server-user" }, reply.message] };
  await qc.query({ queryKey: key, queryFn: async () => saved });
  assert.deepEqual(qc.getQueryData(key).messages.map((message) => message.id), ["server-user", reply.message.id]);
  qc.clear();
});
