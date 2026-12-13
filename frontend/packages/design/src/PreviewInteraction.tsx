import { DocumentEditor } from "@fireside/editor";
import {
  ActionRow,
  Avatar,
  Button,
  EmptyState,
  PanelSection,
  Segmented,
} from "@fireside/ui";
import {
  ChatComposerBar,
  ChatMessagesShell,
  ChatPeerSelector,
  ChatThreadView,
  SeatCard,
  SeatList,
  StoryMarkdown,
  TableNotebookShell,
  type ChatMessageItem,
} from "@fireside/play-ui";
import {
  MOCK_DIRECTOR_BRIEF,
  MOCK_SEATS,
} from "./tablePreviewData";
import { PACE_OPTIONS } from "./tablePreviewModel";
import type { TablePreviewState } from "./useTablePreview";

export function PreviewInteraction({
  role, scenario, pace, setPace, msgTab, setMsgTab, whispers, whisperSeat, setWhisperSeat,
  whisperDraft, setWhisperDraft, oocList, oocDraft, setOocDraft, playerNote, gmNote, noteSaving,
  flashToast, activeRight, sendWhisper, sendOoc, handleNoteChange, playerReveals,
}: TablePreviewState["interaction"]) {
  if (activeRight === "gm") {
    const others = MOCK_SEATS.filter((seat) => seat.role !== "gm");

    return (
      <div className="fs-col__pad fs-panel-stack">
        <PanelSection title="发言节奏">
          <Segmented block aria-label="发言节奏" value={pace} options={PACE_OPTIONS} onChange={setPace} />
        </PanelSection>

        <PanelSection title="桌上操作">
          <ActionRow>
            <Button size="sm" onClick={() => { flashToast("预览：已打开「扮演路人」"); }}>扮演路人</Button>
            <Button size="sm" onClick={() => { flashToast("预览：已打开「本局计算器」"); }}>本局计算器</Button>
            <Button size="sm" onClick={() => { flashToast("预览：已打开「主持掷骰」"); }}>主持掷骰</Button>
          </ActionRow>
        </PanelSection>

        <PanelSection title="座位" meta={others.length}>
          <SeatList>
            {others.map((seat) => (
              <SeatCard
                key={seat.id}
                compact
                seatColor={seat.seatColor}
                dimmed={!seat.present}
                avatar={<Avatar name={seat.name} initial={seat.initial} tone="seat" seatColor={seat.seatColor} away={!seat.present} />}
                name={seat.name}
                subtitle={seat.present ? undefined : "不在场"}
                control={
                  <Button size="sm" onClick={() => { flashToast(`已点名 ${seat.name} 发言`); }}>点名</Button>
                }
              />
            ))}
          </SeatList>
        </PanelSection>

        <PanelSection
          title="幕后简报"
          actions={<Button size="sm" variant="ghost" onClick={() => { flashToast("预览：幕后开始准备了"); }}>请幕后准备</Button>}
        >
          <div className="fs-note-card"><StoryMarkdown text={MOCK_DIRECTOR_BRIEF} mode="block" /></div>
        </PanelSection>
      </div>
    );
  }

  if (activeRight === "note") {
    const isGmNote = role === "gm";
    const currentNote = isGmNote ? gmNote : playerNote;
    const canEdit = scenario !== "ended";

    return (
      <div className="fs-col__fill">
        <TableNotebookShell
          title={isGmNote ? "主持记录" : "自由笔记本"}
          statusLabel={canEdit ? (noteSaving ? "正在保存…" : "已自动保存") : undefined}
          statusTone={noteSaving ? "busy" : "idle"}
          reveals={isGmNote ? [] : playerReveals}
        >
          <DocumentEditor
            key={isGmNote ? "preview-gm-note" : "preview-player-note"}
            compact
            label="笔记正文"
            value={currentNote}
            readOnly={!canEdit}
            placeholder={isGmNote ? "记下脉络、伏笔与待办…" : "记下线索、猜想与人物关系…"}
            onChange={(next) => { handleNoteChange(next, isGmNote); }}
          />
        </TableNotebookShell>
      </div>
    );
  }

  const myOocAuthor = role === "player" ? "白小楼" : role === "gm" ? "GM" : "房主";

  const oocChatItems: ChatMessageItem[] = oocList.map((msg, index) => {
    const mine = msg.author === myOocAuthor;
    const prev = index > 0 ? oocList[index - 1] : undefined;
    const seat = MOCK_SEATS.find((item) => item.name === msg.author);

    return {
      kind: "message",
      id: msg.id,
      sender: msg.author,
      text: msg.text,
      mine,
      grouped: prev?.author === msg.author,
      seatColor: seat?.seatColor,
    };
  });

  const renderOocChat = () => (
    <section className="fs-chat fs-chat--ooc" aria-label="场外讨论">
      <ChatThreadView
        variant="ooc"
        messages={oocChatItems}
        threadKey={`preview-ooc:${role}`}
        emptyState={<EmptyState tone="quiet" icon="users" title="桌边安静着。" />}
      />
      {scenario !== "ended" ? (
        <ChatComposerBar
          value={oocDraft}
          onChange={setOocDraft}
          onSubmit={sendOoc}
          inputLabel="场外消息"
          placeholder="说点场外话…"
          sendLabel="发送讨论"
        />
      ) : null}
    </section>
  );

  if (activeRight === "ooc") {
    return <div className="fs-col__fill">{renderOocChat()}</div>;
  }

  const activeSeat = role === "player" ? "bai" : whisperSeat;
  const threadMsgs = whispers.filter((msg) => msg.seatId === activeSeat);
  const otherSeats = MOCK_SEATS.filter((seat) => seat.role !== "gm");
  const peerSeat = otherSeats.find((seat) => seat.id === activeSeat);

  const whisperChatItems: ChatMessageItem[] = threadMsgs.map((msg, index) => {
    if (msg.revealTitle) {
      return { kind: "reveal", id: msg.id, title: msg.revealTitle, text: msg.text };
    }

    const mine = role === "gm" ? msg.fromGm : !msg.fromGm;
    const prev = index > 0 ? threadMsgs[index - 1] : undefined;
    const prevMine = prev && !prev.revealTitle ? (role === "gm" ? prev.fromGm : !prev.fromGm) : null;

    return {
      kind: "message",
      id: msg.id,
      sender: msg.fromGm ? "GM" : (peerSeat?.name ?? "玩家"),
      text: msg.text,
      mine,
      grouped: prevMine === mine,
      seatColor: !msg.fromGm ? peerSeat?.seatColor : undefined,
    };
  });

  return (
    <div className="fs-col__fill">
      <ChatMessagesShell activeTab={msgTab} onChangeTab={setMsgTab}>
        {msgTab === "whispers" ? (
          <div className="fs-chat">
            {role === "gm" ? (
              <ChatPeerSelector
                peers={otherSeats.map((seat) => ({ id: seat.id, name: seat.name, seatColor: seat.seatColor }))}
                selectedId={whisperSeat}
                onSelect={setWhisperSeat}
              />
            ) : null}
            <ChatThreadView
              messages={whisperChatItems}
              threadKey={`preview-whisper:${role}:${activeSeat}`}
              emptyState={<EmptyState tone="quiet" icon="mail" title="静悄悄的。" />}
            />
            {scenario !== "ended" ? (
              <ChatComposerBar
                value={whisperDraft}
                onChange={setWhisperDraft}
                onSubmit={() => { sendWhisper(activeSeat); }}
                inputLabel="私信内容"
                placeholder={role === "gm" ? `回复${peerSeat?.name ?? "这位玩家"}…` : "私下告诉 GM…"}
                sendLabel="发送私信"
                privateTone
              />
            ) : null}
          </div>
        ) : renderOocChat()}
      </ChatMessagesShell>
    </div>
  );
}
