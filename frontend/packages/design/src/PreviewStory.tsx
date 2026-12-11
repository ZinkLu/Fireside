import {
  Button,
  FollowLatestCue,
  Icon,
} from "@fireside/ui";
import {
  CalcCue,
  DraftLine,
  EndedDockStrip,
  EndedRecapCard,
  GmComposerBox,
  groupStateRuns,
  PlayerComposerBox,
  RollCard,
  RollPromptCard,
  SceneCue,
  StageCue,
  StateChangeChip,
  StateChangeCluster,
  StoryFeedItem,
  StoryProseLine,
  TableDockCard,
  TableDockStatus,
  TablePlaybackCard,
  TablePlaybackNotice,
  ThinkingCue,
} from "@fireside/play-ui";
import { type ReactNode } from "react";
import {
  MOCK_STORY_ITEMS,
} from "./tablePreviewData";
import type { TablePreviewState } from "./useTablePreview";

export function PreviewStory({
  role, scenario, mainRef, feedRef, dockRef, previewError, setComposerFocused, highlightedId,
  activeRollPreset, speech, setSpeech, actionText, setActionText, gmText, setGmText, reduced,
  flashToast, handleScenarioChange, chapters, rolls, baiSeat, playback, rollStage, follow,
  triggerDemoRound, handleSkipTurn, handleRetryError, handlePlayerSend, handleGmSend,
  handleRollAction, seatColorById, pendingRollVisible, rollIsMine, myTurn, dock, showEnded,
  canCompose, handles,
}: TablePreviewState["story"] & { handles: ReactNode }) {
  const previewErrorStrip = previewError ? (
    <TableDockStatus
      tone="danger"
      compact
      message={`没能接着往下写：${previewError}`}
      action={dock.canRetryError ? (
        <Button size="sm" onClick={handleRetryError}>继续重试</Button>
      ) : undefined}
    />
  ) : undefined;

  const previewPlaybackCard = dock.fullPlaybackCard && playback.progress ? (
    <TablePlaybackCard
      title={playback.progress.title}
      stepText={playback.progress.stepText}
      nextText={playback.progress.nextText}
      actionLabel={playback.progress.actionLabel}
      progress={playback.progress.progress}
      ready={playback.waitingForContinue}
      onAdvance={playback.advance}
    />
  ) : dock.spectatorCanAdvance ? (
    <TablePlaybackCard
      actionLabel="继续"
      ariaLabel="继续下一轮"
      showShortcut={false}
      ready
      onAdvance={triggerDemoRound}
    />
  ) : undefined;

  const previewNotice = dock.compactPlaybackNotice && playback.progress ? (
    <TablePlaybackNotice
      title={playback.progress.title}
      stepText={playback.progress.stepText}
      nextText={playback.progress.nextText}
      actionLabel={playback.progress.actionLabel}
      progress={playback.progress.progress}
      onAdvance={playback.advance}
    />
  ) : dock.statusMessage && canCompose ? (
    <TableDockStatus compact message={dock.statusMessage} />
  ) : undefined;

  const previewStatusCard = !previewPlaybackCard && dock.statusMessage ? (
    <TableDockStatus message={dock.statusMessage} />
  ) : undefined;

  return (
    <section ref={mainRef} className="fs-col fs-col--main" aria-label="故事">
      {handles}
      <div ref={feedRef} className="fs-read" role="region" aria-label="这一局的记录" tabIndex={-1} onClick={playback.onFeedClick}>
        <div className="fs-read__col table-feed">
          {groupStateRuns(MOCK_STORY_ITEMS, (item) => item.kind === "state").map((run) => {
            if (run.kind === "states") {
              const canInspectPrivate = role !== "player";

              return (
                <StateChangeCluster key={run.items[0].item.id}>
                  {run.items.map(({ item }) => (
                    <StateChangeChip
                      key={item.id}
                      id={`preview-evt-${item.id}`}
                      owner={item.stateOwner}
                      label={item.stateKey ?? item.text}
                      previous={item.stateFrom}
                      value={item.stateTo}
                      privateHint={canInspectPrivate ? item.privateHint : undefined}
                      highlighted={highlightedId === item.id}
                    />
                  ))}
                </StateChangeCluster>
              );
            }

            const { item } = run;

            if (item.gmOnly && item.kind !== "roll" && role === "player") return null;

            const seatColor = seatColorById(item.seatId);
            let body: ReactNode = null;

            if (item.kind === "scene") {
              body = <SceneCue title={item.text} meta={item.meta} />;
            } else if (item.kind === "narration" || item.kind === "speech" || item.kind === "action") {
              body = (
                <StoryProseLine
                  kind={item.kind}
                  text={item.text}
                  speaker={item.kind === "narration" ? undefined : item.speaker}
                  seat={seatColor}
                />
              );
            } else if (item.kind === "calc") {
              body = (
                <CalcCue
                  reason={item.calcReason}
                  code={item.calcCode}
                  result={item.calcResult}
                  gmOnly={item.gmOnly}
                />
              );
            } else if (item.kind === "roll" && item.roll) {
              body = item.gmOnly && role === "player"
                ? <StageCue>GM 在帷幕后掷了骰。</StageCue>
                : <RollCard roll={item.roll} actor={item.roll.actor} />;
            }

            return (
              <StoryFeedItem key={item.id} id={`preview-evt-${item.id}`} highlighted={highlightedId === item.id}>
                {body}
              </StoryFeedItem>
            );
          })}

          {groupStateRuns(playback.visibleBeats, (beat) => beat.event.raw.kind === "state").map((run) => {
            if (run.kind === "states") {
              const canInspectPrivate = role !== "player";

              return (
                <StateChangeCluster key={run.items[0].item.beatId}>
                  {run.items.map(({ item: beat }) => {
                    const item = beat.event.raw;

                    return (
                      <StateChangeChip
                        key={beat.beatId}
                        id={`preview-evt-${item.id}`}
                        owner={item.stateOwner}
                        label={item.stateKey ?? item.text}
                        previous={item.stateFrom}
                        value={item.stateTo}
                        privateHint={canInspectPrivate ? item.privateHint : undefined}
                        highlighted={highlightedId === item.id}
                      />
                    );
                  })}
                </StateChangeCluster>
              );
            }

            const { item: beat, index } = run;
            const item = beat.event.raw;

            if (item.gmOnly && item.kind !== "roll" && role === "player") return null;

            const seatColor = seatColorById(item.seatId);
            const isActiveStreaming = index === playback.activeIndex && beat.streamable && !playback.activeSettled;
            const previousBeat = index > 0 ? playback.visibleBeats[index - 1] : undefined;

            const continuedSpeaker = beat.partIndex > 0
              || (previousBeat !== undefined && previousBeat.event.raw.seatId === item.seatId && previousBeat.event.raw.kind !== "narration");

            let body: ReactNode = null;

            if (item.kind === "scene") {
              body = <SceneCue title={beat.text} meta={item.meta} />;
            } else if (item.kind === "narration" || item.kind === "speech" || item.kind === "action") {
              body = (
                <StoryProseLine
                  kind={item.kind}
                  text={beat.text}
                  speaker={item.kind === "narration" || continuedSpeaker ? undefined : item.speaker}
                  seat={seatColor}
                  reveal={isActiveStreaming}
                  onComplete={isActiveStreaming ? playback.markActiveSettled : undefined}
                />
              );
            } else if (item.kind === "roll" && item.roll) {
              body = (
                <RollCard
                  roll={item.roll}
                  actor={item.roll.actor}
                  staging={rollStage.isStaging(item.id)}
                  landed={rollStage.landedId === item.id}
                />
              );
            }

            return (
              <StoryFeedItem
                key={beat.beatId}
                id={beat.partIndex === 0 ? `preview-evt-${item.id}` : undefined}
                continuation={beat.partIndex > 0}
                highlighted={beat.partIndex === 0 && highlightedId === item.id}
              >
                {body}
              </StoryFeedItem>
            );
          })}

          {!playback.hasLocalWork && scenario === "drafting" ? (
            <>
              <DraftLine
                field="narration"
                speaker="GM"
                live
                text="雪势忽转急骤，檐下**琉璃灯**晃出一道*长影*，恰落在后院月亮门的`门环`上"
              />
              <ThinkingCue gm />
            </>
          ) : null}

          {showEnded ? (
            <EndedRecapCard
              id="preview-ended-recap"
              stats={{
                durationLabel: "48 分钟",
                sceneCount: chapters.length,
                rollCount: rolls.length,
                critSuccessCount: 1,
                critFailCount: 1,
              }}
              clues={baiSeat.clues.map((clue) => ({ key: clue.id, title: clue.title, text: clue.text }))}
              lastLines={[
                {
                  key: "line-su",
                  speaker: "苏晚晴",
                  text: "别动那壶凉茶。苦杏气藏在松烟底下，是三日断魂散的引子。",
                  seatColor: "var(--seat-3)",
                },
                {
                  key: "line-yan",
                  speaker: "燕十三",
                  text: "柳兄若想看我这柄剑，大可走近两步，不必隔着炭火眯眼。",
                  seatColor: "var(--seat-4)",
                },
              ]}
              actions={(
                <>
                  <Button size="sm" variant="primary" onClick={() => { handleScenarioChange("idle"); }}>再开一局</Button>
                  <Button size="sm" onClick={() => { flashToast("预览：已导出回放记录"); }}>
                    <Icon name="download" size={14} />
                    <span>导出记录</span>
                  </Button>
                </>
              )}
            />
          ) : null}
        </div>
      </div>

      <div
        ref={dockRef}
        className={`fs-dock${follow.away ? " is-away" : ""}`}
        aria-hidden={follow.away || undefined}
        inert={follow.away || undefined}
      >
        <div className="fs-dock__col">
          <TableDockCard
            ended={showEnded}
            myTurn={myTurn}
            rollMine={rollIsMine}
            playbackMode={Boolean(previewPlaybackCard)}
            errorStrip={previewErrorStrip}
            notice={previewNotice}
            playbackCard={previewPlaybackCard}
            statusCard={previewStatusCard}
            rollPrompt={pendingRollVisible ? (
              <RollPromptCard
                who={rollIsMine ? "你" : "白小楼"}
                formula={activeRollPreset.value}
                reason={activeRollPreset.reason}
                target={activeRollPreset.target}
                comparator={activeRollPreset.comparator}
                mode={role === "spectator" ? "waiting" : rollIsMine ? "mine" : "gm"}
                primary={!playback.hasLocalWork && (rollIsMine || role === "gm")}
                onRoll={handleRollAction}
                onGrabRoll={role === "spectator" ? undefined : ({ startX, startY }) => {
                  rollStage.beginGrab({
                    id: `preview-grab-${String(Date.now())}`,
                    formula: activeRollPreset.value,
                    actor: activeRollPreset.actor,
                    reason: activeRollPreset.reason,
                    target: activeRollPreset.target,
                    comparator: activeRollPreset.comparator,
                    startX,
                    startY,
                    onCommit: handleRollAction,
                  });
                }}
              />
            ) : undefined}
            composer={role === "player" ? (
              <PlayerComposerBox
                speakerName="白小楼"
                seatColor="var(--seat-1)"
                myTurn={myTurn}
                primary={!playback.hasLocalWork && myTurn && !rollIsMine}
                speech={speech}
                action={actionText}
                onSpeechChange={setSpeech}
                onActionChange={setActionText}
                onSubmit={handlePlayerSend}
                onSkip={dock.canPlayerSkip ? handleSkipTurn : undefined}
                onFocusChange={setComposerFocused}
              />
            ) : role === "gm" ? (
              <GmComposerBox
                text={gmText}
                onTextChange={setGmText}
                onSubmit={handleGmSend}
                onFocusChange={setComposerFocused}
                primary={!playback.hasLocalWork && !pendingRollVisible}
              />
            ) : undefined}
            endedStrip={(
              <EndedDockStrip
                sceneCount={chapters.length}
                rollCount={rolls.length}
                onJumpToSummary={() => { document.getElementById("preview-ended-recap")?.scrollIntoView({ behavior: reduced ? "auto" : "smooth" }); }}
                actions={(
                  <Button size="sm" variant="ghost" onClick={() => { flashToast("预览：已导出回放记录"); }}>
                    <Icon name="download" size={14} />
                    <span>导出记录</span>
                  </Button>
                )}
              />
            )}
          />
        </div>
      </div>
      <FollowLatestCue
        away={follow.away}
        unread={follow.unread}
        attention={!showEnded && (rollIsMine || myTurn)}
        className="fs-latest-cue--dock"
        onJump={follow.jumpToLatest}
      />
    </section>
  );
}
