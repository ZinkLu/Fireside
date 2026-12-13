import { paceLabels } from "@fireside/domain";
import {
  Avatar,
  Disclosure,
  EmptyState,
  Icon,
  PanelSection,
  SearchField,
  Select,
} from "@fireside/ui";
import {
  CastMemberList,
  ChapterList,
  RollIndexList,
  SceneHeading,
  ScenePaceBadge,
  StoryMarkdown,
} from "@fireside/play-ui";
import {
  MOCK_BOOK_ENTRIES,
  MOCK_DIRECTOR_BRIEF,
  MOCK_SEATS,
} from "./tablePreviewData";
import type { TablePreviewState } from "./useTablePreview";

export function PreviewReference({
  scenario, pace, whispers, whisperSeat, setWhisperSeat, gmNote, bookQuery, setBookQuery,
  activeLeft, chapters, rollIndexItems, currentSceneTitle, currentSceneMeta, castMembers,
  presentCount, baiSeat, jumpTo,
}: TablePreviewState["reference"]) {
  if (activeLeft === "scene") {
    return (
      <div className="fs-col__pad fs-panel-stack">
        <SceneHeading title={currentSceneTitle} meta={currentSceneMeta} />

        <PanelSection
          title="在场"
          meta={presentCount}
          actions={(
            <ScenePaceBadge
              pace={scenario === "ended" ? "ended" : pace}
              label={scenario === "ended" ? "已结束" : paceLabels[pace]}
              live={scenario !== "ended" && pace !== "paused"}
            />
          )}
        >
          <CastMemberList items={castMembers} />
        </PanelSection>

        <PanelSection title="本局幕次" meta={chapters.length}>
          <ChapterList items={chapters} onSelect={(chapter) => { jumpTo(chapter.id); }} />
        </PanelSection>
      </div>
    );
  }

  if (activeLeft === "card") {
    return (
      <div className="fs-col__pad">
        <section className="fs-sheet" aria-label="白小楼的人物文档">
          <header className="fs-sheet__head">
            <Avatar name={baiSeat.name} initial={baiSeat.initial} tone="seat" seatColor={baiSeat.seatColor} size="lg" />
            <div>
              <h3>{baiSeat.name}</h3>
              <p>{baiSeat.roleLabel}</p>
            </div>
          </header>
          <div className="fs-sheet__section">
            <h4>状态</h4>
            <dl className="fs-facts">
              {baiSeat.states.map((st) => (
                <div key={st.key} className="is-num">
                  <dt>{st.key}</dt>
                  <dd>{st.value}</dd>
                </div>
              ))}
            </dl>
          </div>
          <div className="fs-sheet__section">
            <h4>简介</h4>
            <p>{baiSeat.summary}</p>
          </div>
          <div className="fs-sheet__section">
            <h4>正文</h4>
            {baiSeat.body.map((para, idx) => <p key={idx}>{para}</p>)}
          </div>
        </section>
      </div>
    );
  }

  if (activeLeft === "book") {
    const q = bookQuery.trim().toLowerCase();

    const filtered = q
      ? MOCK_BOOK_ENTRIES.filter((entry) => `${entry.path} ${entry.summary} ${entry.body}`.toLowerCase().includes(q))
      : MOCK_BOOK_ENTRIES;

    return (
      <div className="fs-col__pad fs-panel-stack">
        <PanelSection title="模组文档" meta={filtered.length}>
          <SearchField label="搜索模组文档" placeholder="搜索路径、正文或属性" value={bookQuery} onChange={setBookQuery} />
          <div className="fs-panel-stack fs-panel-stack--spaced">
            {filtered.map((entry) => (
              <Disclosure key={entry.id} label={entry.path}>
                <div className="wb-book-entry">
                  <small>{entry.docType}</small>
                  <p>{entry.summary}</p>
                  <dl className="fs-facts">
                    {entry.facts.map((fact) => (
                      <div key={fact.key} className="is-num">
                        <dt>{fact.key}</dt>
                        <dd>{fact.value}</dd>
                      </div>
                    ))}
                  </dl>
                  <p>{entry.body}</p>
                </div>
              </Disclosure>
            ))}
          </div>
        </PanelSection>
      </div>
    );
  }

  if (activeLeft === "archive") {
    const archiveSeats = MOCK_SEATS.filter((seat) => seat.role !== "gm");
    const threadMsgs = whispers.filter((msg) => msg.seatId === whisperSeat);

    return (
      <div className="fs-col__pad fs-panel-stack">
        <PanelSection title="幕后简报">
          <div className="fs-note-card"><StoryMarkdown text={MOCK_DIRECTOR_BRIEF} mode="block" /></div>
        </PanelSection>

        <PanelSection title="主持记录">
          <div className="fs-note-card"><p>{gmNote}</p></div>
        </PanelSection>

        <PanelSection title="人物档案" meta={archiveSeats.length}>
          <div className="fs-archive-seats">
            {archiveSeats.map((seat) => (
              <Disclosure key={seat.id} label={`${seat.name} · ${seat.roleLabel}`}>
                <div className="wb-book-entry">
                  <p>{seat.summary}</p>
                  {seat.clues.length > 0 ? (
                    <ul className="fs-know">
                      {seat.clues.map((clue) => (
                        <li key={clue.id} className="fs-know__item is-revealed">
                          <div className="fs-know__head"><h4>{clue.title}</h4></div>
                          <p>{clue.text}</p>
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              </Disclosure>
            ))}
          </div>
        </PanelSection>

        <PanelSection title="私信记录（只读）">
          <div className="fs-whisper">
            <Select
              aria-label="查看角色私信"
              value={whisperSeat}
              options={archiveSeats.map((seat) => ({ value: seat.id, label: seat.name }))}
              onChange={setWhisperSeat}
            />
            {threadMsgs.length > 0 ? (
              <ul className="fs-whisper__list">
                {threadMsgs.map((msg) => (
                  <li key={msg.id} className={msg.revealTitle ? "fs-whisper__reveal" : `fs-whisper__msg${msg.fromGm ? " is-mine" : ""}`}>
                    {msg.revealTitle ? <small><Icon name="eye" size={14} />GM 透露：{msg.revealTitle}</small> : null}
                    <p>{msg.text}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState tone="quiet" icon="mail" title="静悄悄的。" />
            )}
          </div>
        </PanelSection>
      </div>
    );
  }

  return (
    <div className="fs-col__pad fs-panel-stack">
      <PanelSection title="本局幕次" meta={chapters.length}>
        <ChapterList
          items={chapters}
          ariaLabel="本局幕次索引"
          showCurrentBadge={false}
          onSelect={(chapter) => { jumpTo(chapter.id); }}
        />
      </PanelSection>

      <PanelSection title="关键检定" meta={rollIndexItems.length}>
        <RollIndexList items={rollIndexItems} onSelect={(roll) => { jumpTo(roll.id); }} />
      </PanelSection>

      <PanelSection title="揭示过的线索" meta={baiSeat.clues.length} tone="private">
        <ul className="fs-know">
          {baiSeat.clues.map((clue) => (
            <li key={clue.id} className="fs-know__item is-revealed">
              <div className="fs-know__head"><h4>{clue.title}</h4></div>
              <p>{clue.text}</p>
            </li>
          ))}
        </ul>
      </PanelSection>
    </div>
  );
}
