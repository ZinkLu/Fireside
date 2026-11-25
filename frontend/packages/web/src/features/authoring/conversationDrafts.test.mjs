import assert from "node:assert/strict";
import { test } from "node:test";
import { loadConversationDrafts, saveConversationDrafts } from "./conversationDrafts.ts";

function memoryStorage() {
  const values = new Map();

  return { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
}

test("unsent conversations survive refresh and isolate tab identities", () => {
  const storage = memoryStorage();
  const draft = { content: "Unsent message", mode: "ask", webSearch: false, searchQuery: "", selectedText: "Old Harbor" };
  saveConversationDrafts("author", { conversation: draft }, storage);
  assert.deepEqual(loadConversationDrafts("author", storage), { conversation: draft });
  assert.deepEqual(loadConversationDrafts("visitor", storage), {});
  saveConversationDrafts("visitor", { another: { ...draft, content: "Visitor draft" } }, storage);
  assert.equal(loadConversationDrafts("author", storage).conversation.content, "Unsent message");
});

test("invalid stored drafts do not prevent recovery of valid conversations", () => {
  const storage = memoryStorage();
  const draft = { content: "Restored draft", mode: "edit", webSearch: false, searchQuery: "" };
  saveConversationDrafts("author", { valid: draft, invalid: { content: 5 }, obsolete: null }, storage);
  assert.deepEqual(loadConversationDrafts("author", storage), { valid: draft });
  const broken = { getItem: () => "{broken", setItem: () => { throw new Error("storage blocked"); } };
  assert.deepEqual(loadConversationDrafts("author", broken), {});
  assert.doesNotThrow(() => saveConversationDrafts("author", { valid: draft }, broken));
});
