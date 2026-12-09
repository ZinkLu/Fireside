// One open document body: its Loro document, its collaboration channel and its stored draft.
// Every local edit is sent at once and written to the draft store until the server acknowledges that it is stored.
// After a reconnect or a reload the session resubscribes from its own version, merges the stored drafts and sends
// whatever the server has not stored, so edits survive lost connections, reloads and crashes.
import type { ApiError, DocumentChannel, DocumentHandlers, SubscriptionState } from "@fireside/api-client";
import { UndoManager, VersionVector, type LoroDoc } from "loro-crdt";
import type { BodyDraft, BodyDraftStore, DraftProblem } from "../../shared/bodyDrafts";

export interface DocumentSessionState {
  /** The server's body has arrived, so the editor can show and edit it. */
  ready: boolean;
  /** Edits made here that the server has not stored yet. */
  dirty: boolean;
  /** The connection is down or being re-established; edits wait in the draft store. */
  disconnected: boolean;
  /** A failure that retrying cannot fix: the editor turns read-only and the stored draft is kept. */
  failure?: ApiError;
  /** A stored draft that could not be merged was set aside. */
  draftProblem?: DraftProblem;
  /** Counts body replacements, so the editor remounts on each new document. */
  generation: number;
}

export interface DocumentSessionOptions {
  /** The draft store key of this document. */
  key: string;
  drafts: BodyDraftStore;
  createDoc(): LoroDoc;
  open(version: () => Uint8Array | undefined, handlers: DocumentHandlers): DocumentChannel;
  /** Called once the session has closed its channel because nobody shows it and nothing is left to send. */
  onRelease(): void;
}

/** Whether `vv` covers every operation of `other`. */
export function covers(vv: VersionVector, other: VersionVector): boolean {
  const order = vv.compare(other);

  return order !== undefined && order >= 0;
}

/** `vv` extended to cover the given operation counter ends, peer by peer. */
function extended(vv: VersionVector, ends: Iterable<readonly [`${number}`, number]>): VersionVector {
  const out = vv.toJSON();

  for (const [peer, end] of ends) {
    if ((out.get(peer) ?? 0) < end) out.set(peer, end);
  }

  return new VersionVector(out);
}

const sameState = (a: DocumentSessionState, b: DocumentSessionState) => a.ready === b.ready && a.dirty === b.dirty
  && a.disconnected === b.disconnected && a.failure === b.failure && a.draftProblem === b.draftProblem && a.generation === b.generation;

export class DocumentSession {
  doc: LoroDoc;
  undoManager: UndoManager;
  released = false;
  private readonly options: DocumentSessionOptions;
  private readonly listeners = new Set<() => void>();
  private state: DocumentSessionState = { ready: false, dirty: false, disconnected: false, generation: 0 };
  private channel?: DocumentChannel;
  private stopChannelState?: () => void;
  private stopLocalUpdates?: () => void;
  /** What the server has stored, as far as its answers tell. */
  private stored = new VersionVector(null);
  /** Covers every edit this page owes the server: its own and those its merged drafts added. Edits of other
   * authors are theirs to deliver, so they never keep this page dirty. */
  private owed = new VersionVector(null);
  /** Stored drafts read at start, merged at the first sync. */
  private found?: BodyDraft[];
  /** Merged drafts, removed once the server has stored what they held. */
  private merged: BodyDraft[] = [];
  private started = false;
  private draftWritten = false;
  private persistQueued = false;

  constructor(options: DocumentSessionOptions) {
    this.options = options;
    this.doc = options.createDoc();
    this.undoManager = new UndoManager(this.doc, { mergeInterval: 500 });
    this.watchLocalUpdates();
  }

  snapshot = (): DocumentSessionState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);

    if (!this.started) this.start();

    return () => {
      this.listeners.delete(listener);
      queueMicrotask(() => { this.releaseIfIdle(); });
    };
  };

  /** Forget the drafts set aside for this document. */
  dismissDraftProblem = (): void => {
    this.options.drafts.dismiss(this.options.key);
    this.publish({ draftProblem: undefined });
  };

  private start() {
    this.started = true;
    const { drafts, key } = this.options;

    void Promise.all([drafts.load(key), drafts.problems(key)]).then(([found, problems]) => {
      if (this.released) return;
      this.found = found;
      // Earlier drafts that could not be merged stay visible until the author dismisses them.
      const problem = problems.includes("stale") ? "stale" : problems.includes("corrupt") ? "corrupt" : undefined;
      // Merged records whose writer never removed them must go once the server has everything.
      this.draftWritten = found.length > 0;

      if (problem) this.publish({ draftProblem: problem });
      this.connect();
    }, () => { this.connect(); });
  }

  private connect() {
    if (this.released) return;

    const channel = this.options.open(() => this.version(), {
      sync: (update, stored) => { this.onSync(update, stored); },
      change: (update) => { this.onChange(update); },
      ack: (_seq, stored) => { this.onAck(stored); },
      reset: () => { this.onReset(); },
      error: (error, info) => { this.onError(error, info.fatal); },
    });

    this.channel = channel;
    this.stopChannelState = channel.onState((state) => { this.onChannelState(state); });
  }

  /** The version to resubscribe from; none for an empty document, which asks for a full snapshot. */
  private version(): Uint8Array | undefined {
    const vv = this.doc.oplogVersion();

    return vv.length() ? vv.encode() : undefined;
  }

  private watchLocalUpdates() {
    this.stopLocalUpdates = this.doc.subscribeLocalUpdates((update) => {
      const peer = this.doc.peerIdStr;
      this.owed = extended(this.owed, [[peer, this.doc.oplogVersion().get(peer) ?? 0]]);

      if (this.channel?.synced) this.channel.push(update);
      this.persistSoon();
      this.publish({ dirty: true });
    });
  }

  private owes(): boolean {
    return !covers(this.stored, this.owed);
  }

  private onSync(update: Uint8Array, stored: Uint8Array) {
    try {
      this.doc.import(update);
    } catch {
      // The server only sends bytes it exported itself; ask for a fresh copy rather than edit a broken one.
      this.reconnect();

      return;
    }

    this.stored = VersionVector.decode(stored);

    if (this.found) {
      this.mergeDrafts(this.found);
      this.found = undefined;
    }

    this.publish({ ready: true, disconnected: false });

    if (this.owes()) this.channel?.push(this.doc.export({ mode: "update", from: this.stored }));
    this.afterStored();
  }

  /** Merge stored drafts into the synced body; set aside those that are unreadable or build on a replaced body. */
  private mergeDrafts(found: readonly BodyDraft[]) {
    const { drafts } = this.options;

    for (const draft of found) {
      if (!draft.update) {
        drafts.settle([draft], "corrupt");
        this.publish({ draftProblem: "corrupt" });
        continue;
      }

      let missing = false;

      try {
        const status = this.doc.import(draft.update);
        missing = Boolean(status.pending?.size);
        // Whatever a draft added is now this page's to deliver.
        const ends = new Map<`${number}`, number>();

        for (const [peer, span] of status.success) ends.set(peer, span.end);
        this.owed = extended(this.owed, ends);
      } catch {
        drafts.settle([draft], "corrupt");
        this.publish({ draftProblem: "corrupt" });
        continue;
      }

      if (missing) {
        // Its edits depend on operations the server no longer has: the body was replaced since it was written.
        drafts.settle([draft], "stale");
        this.publish({ draftProblem: "stale" });
        continue;
      }

      this.merged.push(draft);
    }
  }

  private onChange(update: Uint8Array) {
    try {
      this.doc.import(update);
    } catch {
      this.reconnect();
    }
  }

  private onAck(stored: Uint8Array) {
    const next = extended(this.stored, VersionVector.decode(stored).toJSON());

    // Acknowledgements of edits stored together arrive in a burst carrying the same version; only progress matters.
    if (covers(this.stored, next)) return;
    this.stored = next;
    this.afterStored();
  }

  private afterStored() {
    const owes = this.owes();

    if (!owes && this.merged.length) {
      this.options.drafts.settle(this.merged);
      this.merged = [];
    }

    this.persistSoon();
    this.publish({ dirty: owes });
    this.releaseIfIdle();
  }

  private onReset() {
    const { drafts, key } = this.options;
    let problem = this.state.draftProblem;

    // Edits to the replaced body cannot be merged into the new one; keep them aside instead of dropping them.
    if (this.owes()) {
      drafts.setAside(key, this.doc.export({ mode: "update", from: this.stored }), "stale");
      problem = "stale";
    } else if (this.draftWritten) {
      drafts.write(key, null);
    }

    this.draftWritten = false;
    drafts.settle(this.merged);
    this.merged = [];
    this.found = undefined;
    this.replaceDoc();
    this.publish({ ready: false, dirty: false, draftProblem: problem, generation: this.state.generation + 1 });
  }

  private replaceDoc() {
    // The old document and undo manager are left to the garbage collector: the unmounting editor may still touch them.
    this.stopLocalUpdates?.();
    this.doc = this.options.createDoc();
    this.undoManager = new UndoManager(this.doc, { mergeInterval: 500 });
    this.stored = new VersionVector(null);
    this.owed = new VersionVector(null);
    this.watchLocalUpdates();
  }

  private onError(error: ApiError, fatal: boolean) {
    if (!fatal) {
      this.publish({ disconnected: true });

      return;
    }

    // The channel is closed for good. The draft stays stored for a later session.
    this.stopChannelState?.();
    this.channel = undefined;
    this.publish({ failure: error, disconnected: false });
    this.releaseIfIdle();
  }

  private onChannelState(state: SubscriptionState) {
    if (state === "reconnecting" || (state === "closed" && !this.state.failure)) this.publish({ disconnected: true });
    else if (state === "open") this.publish({ disconnected: false });
  }

  /** Subscribe again on a new channel, for a body that went wrong locally. */
  private reconnect() {
    this.stopChannelState?.();
    this.channel?.close();
    this.channel = undefined;
    this.connect();
  }

  /** Write the edits the server has not stored to the draft store, once per burst of changes. */
  private persistSoon() {
    if (this.persistQueued) return;
    this.persistQueued = true;
    queueMicrotask(() => {
      this.persistQueued = false;
      const { drafts, key } = this.options;

      if (this.owes()) {
        drafts.write(key, this.doc.export({ mode: "update", from: this.stored }));
        this.draftWritten = true;
      } else if (this.draftWritten) {
        drafts.write(key, null);
        this.draftWritten = false;
      }
    });
  }

  private publish(patch: Partial<DocumentSessionState>) {
    const next = { ...this.state, ...patch };

    if (sameState(next, this.state)) return;
    this.state = next;
    this.options.drafts.setUnsynced(this.options.key, next.dirty && !next.failure && !this.released);
    this.listeners.forEach((listener) => { listener(); });
  }

  /** Close once nobody shows the document, unless it still has edits to deliver over a working channel. */
  private releaseIfIdle() {
    if (this.released || this.listeners.size) return;

    if (this.state.dirty && this.channel && !this.state.failure) return;
    this.released = true;
    this.stopChannelState?.();
    this.channel?.close();
    this.channel = undefined;
    this.stopLocalUpdates?.();
    this.options.drafts.setUnsynced(this.options.key, false);
    this.options.onRelease();
  }
}
