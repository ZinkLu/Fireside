import assert from "node:assert/strict";
import { test } from "node:test";
import { QueryClient } from "@tanstack/react-query";
import {
  belongsToTarget,
  cacheCompletedConversation,
  clearSourceContext,
  completeConversationTurn,
  conversationKey,
  draftForLaunch,
  effectiveEntityId,
  emptyConversationDraft,
  moveConversationDraft,
  recoverConversationReply,
  sameConversation,
  targetBasePath,
  targetForEditorContext,
} from "./conversationState.ts";

const draft = {
  content: "Add a chapter to the history of Old Harbor",
  mode: "edit",
  selectedText: "Old Harbor",
  entityId: "harbor",
  webSearch: true,
  searchQuery: "Old Harbor source material",
};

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

test("module targets never reuse a world session with the same ID", () => {
  const target = { worldId: "", moduleId: "module & A", sessionId: "session+1" };
  assert.notEqual(conversationKey(target), conversationKey({ worldId: target.moduleId, sessionId: target.sessionId }));
  assert.equal(targetBasePath(target), "/modules/module & A");
  assert.equal(belongsToTarget({ id: "session+1", world_id: "module & A", module_id: null }, target), false);
  assert.equal(belongsToTarget({ id: "session+1", world_id: "module-world", module_id: "other-module" }, target), false);
  assert.equal(belongsToTarget({ id: "session+1", world_id: "module-world", module_id: target.moduleId }, target), true);
});

test("a launched selection stays until it is explicitly replaced", () => {
  const launched = draftForLaunch(emptyConversationDraft, { moduleId: "module-a", entityId: "entry-a", selectedText: "Old Harbor", prompt: "Rewrite this passage" });
  assert.equal(draftForLaunch(launched, { surface: "page" }).entityId, "entry-a");
  assert.equal(clearSourceContext(launched).entityId, undefined);
  assert.equal(clearSourceContext(launched).content, "Rewrite this passage");
});

test("creating a persisted session moves the unsent draft and context without overwriting other conversations", () => {
  const unsaved = { worldId: "world-a" };
  const saved = { worldId: "world-a", sessionId: "created-session" };
  const historical = { worldId: "world-a", sessionId: "old-session" };
  const foreign = { worldId: "world-b" };
  const historyDraft = { ...emptyConversationDraft, content: "Draft from an earlier conversation" };
  const foreignDraft = { ...emptyConversationDraft, content: "Another world" };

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
  const selection = draftForLaunch(draft, { prompt: "Create an entry for the selected text", selectedText: "Moonshadow Tower", surface: "drawer" });
  assert.equal(selection.content, "Create an entry for the selected text");
  assert.equal(selection.entityId, undefined);
  assert.equal(selection.selectedText, "Moonshadow Tower");
  const freshPrompt = draftForLaunch(selection, { prompt: "Start a separate setting" });
  assert.equal(freshPrompt.entityId, undefined);
  assert.equal(freshPrompt.selectedText, undefined);
  assert.equal(draft.entityId, "harbor");
});

test("clearing source context removes entity and selection references while preserving unsent text and research settings", () => {
  assert.deepEqual(clearSourceContext(draft), { ...draft, selectedText: undefined, entityId: undefined });
  assert.equal(draft.selectedText, "Old Harbor");
});

test("a session can be displayed or sent to only after its loaded scope matches the requested scope", () => {
  assert.equal(belongsToTarget(undefined, { worldId: "world-a" }), false);
  assert.equal(belongsToTarget({ id: "s", world_id: "world-b" }, { worldId: "world-a" }), false);
  assert.equal(belongsToTarget({ id: "s", world_id: "world-a" }, { worldId: "world-a" }), true);
  assert.equal(belongsToTarget({ id: "s", world_id: "world-a" }, { worldId: "" }), false);
});

const session = { id: "session", world_id: "world-a", title: "Character relationships", loop: "kimi_code", created_at: "2026-10-14T00:00:00Z", updated_at: "2026-10-14T00:01:00Z" };
const reply = { session, message: { id: "assistant-1", session_id: session.id, role: "assistant", content: "The relationships are clear.", citations: [], created_at: session.updated_at }, proposal: null };

test("the complete frame replaces pending content with one complete turn before the history refetch", () => {
  const previous = { session, messages: [], proposals: [] };
  const completed = completeConversationTurn(previous, reply, "  Review the relationships  ");
  assert.deepEqual(completed.messages.map(({ role, content }) => ({ role, content })), [
    { role: "user", content: "Review the relationships" },
    { role: "assistant", content: "The relationships are clear." },
  ]);
  assert.equal(previous.messages.length, 0);
  assert.deepEqual(completeConversationTurn(completed, reply, "Review the relationships"), completed);
  const fetched = { ...completed, messages: [{ ...completed.messages[0], id: "server-user-1" }, reply.message] };
  assert.deepEqual(completeConversationTurn(fetched, reply, "Review the relationships"), fetched);
});

test("a disconnected complete frame recovers only a newly saved complete turn, even when an old prompt repeats", () => {
  const previous = completeConversationTurn(undefined, reply, "Review the relationships");
  assert.equal(recoverConversationReply(previous, previous, "Review the relationships"), undefined);
  const nextReply = { ...reply, message: { ...reply.message, id: "assistant-2" } };
  const current = completeConversationTurn(previous, nextReply, "Review the relationships");
  assert.deepEqual(recoverConversationReply(previous, current, " Review the relationships "), nextReply);
  assert.equal(recoverConversationReply(previous, { ...current, messages: current.messages.slice(0, -1) }, "Review the relationships"), undefined);
  assert.equal(recoverConversationReply(previous, current, "Another request"), undefined);
});

test("closing the drawer during a history read cannot let its late response erase a completed turn", async () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  const key = ["authoring-session", session.id];
  const previous = { session, messages: [], proposals: [] };
  qc.setQueryData(key, previous);
  const delayed = Promise.withResolvers();
  // No observers: the drawer is closed. Deliberately ignore AbortSignal, like a response already in flight.
  const oldRead = qc.query({ queryKey: key, queryFn: () => delayed.promise, staleTime: 0 }).catch(() => undefined);
  await cacheCompletedConversation(qc, key, reply, "Review the relationships");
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

test("editor context automatically derives world, module, and rule targets without manual scope selection", () => {
  assert.deepEqual(targetForEditorContext(null), { worldId: "" });
  assert.deepEqual(targetForEditorContext({ worldId: "wld_1" }), { worldId: "wld_1" });
  assert.deepEqual(targetForEditorContext({ worldId: "wld_1" }, "ses_1"), { worldId: "wld_1", sessionId: "ses_1" });
  assert.deepEqual(targetForEditorContext({ worldId: "wld_mod", moduleId: "mod_1" }), { worldId: "", moduleId: "mod_1" });
  assert.deepEqual(targetForEditorContext({ worldId: "wld_mod", moduleId: "mod_1" }, "ses_2"), { worldId: "", moduleId: "mod_1", sessionId: "ses_2" });
});

test("effective entity follows the active document and respects pinned text selections", () => {
  assert.equal(effectiveEntityId(emptyConversationDraft, "ent_1"), "ent_1");
  assert.equal(effectiveEntityId(emptyConversationDraft, "ent_2"), "ent_2");
  assert.equal(effectiveEntityId(emptyConversationDraft, undefined), undefined);
  assert.equal(effectiveEntityId({ entityId: "ent_1", selectedText: "Old Harbor" }, "ent_2"), "ent_1");
  assert.equal(effectiveEntityId({ entityId: undefined, selectedText: "Old Harbor" }, "ent_2"), "ent_2");
  assert.equal(effectiveEntityId({ entityId: "ent_1", selectedText: undefined }, "ent_2"), "ent_2");
});
