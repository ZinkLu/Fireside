import { postToTable, saveNote, useGameOoc, useSeatReveals } from "@/entities/play";
import type { GameDetail, GameEvent, ImageView, SeatDetail } from "@fireside/api-client";
import { seatNameOf } from "@fireside/domain";
import { DocumentEditor } from "@fireside/editor";
import { Banner, Button, EmptyState, useSnapshotState } from "@fireside/ui";
import { ChatComposerBar, ChatThreadView, TableNotebookShell, type ChatMessageItem, type NotebookRevealItem } from "@fireside/play-ui";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { useClient } from "@/shared/api/client";
import { gameViewKey, qk } from "@/shared/api/qk";
import { useAction } from "@/entities/mutations";
import { errorText } from "@/shared/i18n/errors";
import { QueryState } from "@/entities/queries";
import { useAutosave } from "@/shared/useAutosave";
import { ClueAttachment } from "./ClueAttachment";
import { MarkdownText } from "./KnowledgePanel";
import { seatColorOf } from "@/features/cast";

export function DiscussionPanel({ game }: { game: GameDetail }) {
  const messages = useGameOoc(game.id, gameViewKey(game));
  const client = useClient();
  const key = useRef(crypto.randomUUID());
  const [message, setMessage] = useState("");

  const send = useAction(() => postToTable(client, game.id, { kind: "ooc", action: "", speech: message.trim(), client_key: key.current }), {
    invalidate: [qk.gameOoc(game.id)],
    onSuccess: () => { setMessage(""); key.current = crypto.randomUUID(); },
  });

  const isMine = (authorSeatId: string | null | undefined) =>
    game.my_seat_id ? authorSeatId === game.my_seat_id : !authorSeatId;

  return (
    <section className="fs-chat fs-chat--ooc" aria-label="场外讨论">
      <QueryState q={messages}>
        {(items) => {
          const chatItems: ChatMessageItem[] = items.map((event, index) => {
            const mine = isMine(event.author_seat_id);
            const prev = index > 0 ? items[index - 1] : undefined;

            return {
              kind: "message",
              id: event.id,
              sender: event.author_seat_id ? seatNameOf(game.seats, event.author_seat_id) : "房主",
              text: event.text,
              mine,
              grouped: prev !== undefined && prev.author_seat_id === event.author_seat_id,
              seatColor: event.author_seat_id ? seatColorOf(game.seats, event.author_seat_id) : undefined,
            };
          });

          return (
            <ChatThreadView
              variant="ooc"
              messages={chatItems}
              threadKey={`ooc:${game.id}`}
              emptyState={(
                <EmptyState
                  tone="quiet"
                  icon="users"
                  title="桌边安静着。"
                />
              )}
            />
          );
        }}
      </QueryState>
      {game.status === "active" ? (
        <ChatComposerBar
          value={message}
          onChange={setMessage}
          onSubmit={() => { send.mutate(); }}
          inputLabel="场外消息"
          placeholder="说点场外话…"
          sendLabel="发送讨论"
          loading={send.isPending}
        />
      ) : null}
    </section>
  );
}

function NotebookSurface({
  gameId,
  seatId,
  serverNote,
  title,
  placeholder,
  canEdit,
  reveals,
  images,
  seen,
}: {
  gameId: string;
  seatId: string;
  serverNote: string;
  title: string;
  placeholder: string;
  canEdit: boolean;
  reveals: readonly GameEvent[];
  images?: Readonly<Record<string, ImageView>>;
  seen?: ReadonlySet<string>;
}) {
  const client = useClient();
  const [note, updateNote] = useSnapshotState(() => ({ server: serverNote, saved: serverNote, draft: serverNote }));
  const [failed, setFailed] = useState(false);
  useLayoutEffect(() => {
    updateNote(previous => {
      if (previous.server === serverNote) return previous;
      const clean = previous.draft === previous.saved;

      return {
        server: serverNote,
        saved: clean || previous.draft === serverNote ? serverNote : previous.saved,
        draft: clean ? serverNote : previous.draft,
      };
    });
  }, [serverNote, updateNote]);
  const { saved: savedText, draft } = note;

  const save = useAction(
    (markdown: string) => saveNote(client, gameId, seatId, { markdown }),
    {
      invalidate: [qk.game(gameId)],
      onSuccess: (_res, savedMarkdown) => {
        updateNote(previous => ({ ...previous, saved: savedMarkdown }));
        setFailed(false);
      },
      onError: () => {
        setFailed(true);

        return true;
      },
    },
  );

  const dirty = draft !== savedText;

  const commit = () => {
    if (canEdit && draft !== savedText && !save.isPending) save.mutate(draft);
  };

  useAutosave({
    dirty: canEdit && dirty,
    pending: save.isPending,
    failed,
    version: draft,
    save: commit,
  });

  const statusLabel = !canEdit
    ? ""
    : save.isPending
      ? "正在保存…"
      : failed
        ? "未保存"
        : dirty
          ? "待保存…"
          : savedText.trim()
            ? "已自动保存"
            : "";

  const statusTone = failed ? "error" : dirty || save.isPending ? "busy" : "idle";

  const revealItems = useMemo<NotebookRevealItem[]>(
    () => reveals.map((event) => ({
      id: event.id,
      title: event.detail.knowledge_title ?? "线索",
      isNew: Boolean(seen && !seen.has(event.id)),
      content: (
        <>
          <MarkdownText text={event.text} images={images} />
          <ClueAttachment detail={event.detail} images={images} />
        </>
      ),
    })),
    [images, reveals, seen],
  );

  return (
    <TableNotebookShell
      title={title}
      statusLabel={statusLabel || undefined}
      statusTone={statusTone}
      error={save.error ? (
        <Banner tone="danger">
          <span>{errorText(save.error)}</span>
          <Button size="sm" variant="ghost" onClick={() => { setFailed(false); commit(); }}>重试</Button>
        </Banner>
      ) : undefined}
      reveals={revealItems}
    >
      {!canEdit && !draft.trim() ? (
        <div className="fs-notebook__empty">
          <EmptyState tone="quiet" icon="quill" title="这一局没有留下笔记。" />
        </div>
      ) : (
        <DocumentEditor
          compact
          label="笔记正文"
          value={draft}
          readOnly={!canEdit}
          placeholder={placeholder}
          onChange={(next) => {
            updateNote(previous => ({ ...previous, draft: next }));

            if (failed) setFailed(false);
          }}
          onBlur={commit}
        />
      )}
    </TableNotebookShell>
  );
}

export function NotePanel({
  game,
  seat,
  seen,
  showReveals = false,
}: {
  game: GameDetail;
  seat?: SeatDetail;
  seen?: ReadonlySet<string>;
  showReveals?: boolean;
}) {
  const gm = game.seats.find((s) => s.role === "gm");
  const id = seat?.seat_id ?? (game.gm ? gm?.id : undefined);
  const serverNote = seat?.note ?? game.gm?.notes ?? "";
  const isGmNote = id === gm?.id;
  const loadReveals = Boolean(showReveals && id && !isGmNote);
  const { reveals } = useSeatReveals(game, id, loadReveals);

  if (!id) return null;
  const canEdit = game.my_seat_id === id && game.status === "active";

  return (
    <NotebookSurface
      key={`${game.id}:${id}`}
      gameId={game.id}
      seatId={id}
      serverNote={serverNote}
      title={isGmNote ? "主持记录" : "自由笔记本"}
      placeholder={isGmNote ? "记下脉络、伏笔与待办…" : "记下线索、猜想与人物关系…"}
      canEdit={canEdit}
      reveals={loadReveals ? reveals : []}
      images={game.images}
      seen={seen}
    />
  );
}
