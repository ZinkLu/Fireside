import { useCallback, useEffect, useMemo, useState, type Dispatch, type SetStateAction } from "react";
import { useGuestSession } from "../../shared/api/client";
import { type ConversationDraft } from "./conversationState";
import { loadConversationDrafts, saveConversationDrafts } from "./conversationDrafts";

type Drafts = Record<string, ConversationDraft>;

const empty: Drafts = {};

export function useConversationDrafts(enabled: boolean): [Drafts, Dispatch<SetStateAction<Drafts>>] {
  const identity = useGuestSession()?.principalId ?? "author";
  const [byIdentity, setByIdentity] = useState<Record<string, Drafts>>(() => enabled ? { [identity]: loadConversationDrafts(identity) } : {});
  const drafts = useMemo(() => enabled ? byIdentity[identity] ?? loadConversationDrafts(identity) : empty, [enabled, byIdentity, identity]);

  const update = useCallback<Dispatch<SetStateAction<Drafts>>>((value) => {
    if (!enabled) return;
    setByIdentity(previous => ({ ...previous, [identity]: typeof value === "function" ? value(previous[identity] ?? loadConversationDrafts(identity)) : value }));
  }, [enabled, identity]);

  useEffect(() => { if (enabled) saveConversationDrafts(identity, drafts); }, [enabled, identity, drafts]);

  return [drafts, update];
}
