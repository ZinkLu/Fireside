import { type ModuleThemeSpec } from "@fireside/theme";
import {
  Button,
  Icon,
  Segmented,
} from "@fireside/ui";
import {
  RollStageOverlay,
  TABLE_WING_LIMITS,
  TableOptionsMenu,
  TableTopBar,
  UnreadDot,
  TableColumns,
  TableWing,
} from "@fireside/play-ui";
import {
  type PreviewRole,
  type PreviewRollFormula,
  type PreviewScenario,
} from "./tablePreviewData";
import { ROLE_OPTIONS, SCENARIO_OPTIONS, PREVIEW_ROLL_OPTIONS, THEME_PRESET_OPTIONS, labelFor } from "./tablePreviewModel";
import { PreviewReference } from "./PreviewReference";
import { PreviewInteraction } from "./PreviewInteraction";
import { PreviewSeats } from "./PreviewSeats";
import { PreviewStory } from "./PreviewStory";
import { useTablePreview } from "./useTablePreview";
import "./table-preview.css";

export function TablePreviewView({
  theme,
  onSelectTheme,
}: {
  theme: ModuleThemeSpec;
  onSelectTheme: (themeId: string) => void;
}) {
  const preview = useTablePreview();

  const {
    role, scenario, setLeftTab, setRightTab, leftCollapsed, setLeftCollapsed, rightCollapsed,
    setRightCollapsed, leftWidth, setLeftWidth, rightWidth, setRightWidth, setSeatsOpen, toast,
    sizeChoice, setSizeChoice, setRollResolved, rollFormula, setRollFormula, flashToast,
    applyPreviewState, handleRoleChange, handleScenarioChange, leftKeys, rightKeys, activeLeft,
    activeRight, currentSceneTitle, rollStage, dockStateSummary, canReplayScenario,
  } = preview.controls;

  return (
    <div className="wb-table-shell">
      <div className="wb-table-bar" role="region" aria-label="牌桌预览控制条">
        <div className="wb-table-bar__group">
          <span className="wb-table-bar__label">视角</span>
          <Segmented<PreviewRole> aria-label="切换预览视角" value={role} options={ROLE_OPTIONS} onChange={handleRoleChange} />
        </div>
        <div className="wb-table-bar__group">
          <span className="wb-table-bar__label">状态</span>
          <Segmented<PreviewScenario> aria-label="切换预览状态" value={scenario} options={SCENARIO_OPTIONS} onChange={handleScenarioChange} />
        </div>
        {scenario === "roll" ? (
          <div className="wb-table-bar__group">
            <span className="wb-table-bar__label">骰式</span>
            <Segmented<PreviewRollFormula>
              aria-label="切换预览骰式"
              value={rollFormula}
              options={PREVIEW_ROLL_OPTIONS}
              onChange={(next) => {
                setRollFormula(next);
                setRollResolved(false);
              }}
            />
          </div>
        ) : null}
        <div className="wb-table-bar__meta">
          {canReplayScenario ? (
            <Button size="sm" variant="ghost" onClick={() => { applyPreviewState(role, scenario); }}>
              重放本态
            </Button>
          ) : null}
          <span className="wb-table-bar__hint">{dockStateSummary}</span>
        </div>
      </div>

      <div
        className="wb-table-stage"
        data-read-size={sizeChoice}
      >
        {toast ? <div className="wb-preview-toast" role="status">{toast}</div> : null}

        <TableColumns
          topBar={(
            <TableTopBar
            back={(
              <Button size="sm" variant="ghost" className="fs-topbar__back" aria-label="返回大厅" onClick={() => { flashToast("预览模式：返回大厅"); }}>
                <Icon name="back" size={14} />
                <span>大厅</span>
              </Button>
            )}
            title="春风亭·雪夜刀"
            sceneTitle={leftCollapsed || activeLeft !== "scene" ? currentSceneTitle : undefined}
            onOpenSeats={() => { setSeatsOpen(true); }}
            wings={{
              leftOpen: !leftCollapsed,
              onToggleLeft: () => { setLeftCollapsed((v) => !v); },
              showRight: true,
              rightOpen: !rightCollapsed,
              onToggleRight: () => { setRightCollapsed((v) => !v); },
            }}
            optionsMenu={(
              <TableOptionsMenu
                themeId={theme.id}
                themeName={theme.name}
                themeAccentColor={theme.colors.accent}
                themePresets={THEME_PRESET_OPTIONS}
                onSelectThemePreset={onSelectTheme}
                readSize={sizeChoice}
                onChangeReadSize={setSizeChoice}
                footerAction={role !== "player" ? { label: "调用记录", icon: "archive", onClick: () => { flashToast("预览：打开调用记录弹窗"); } } : undefined}
              />
            )}
          />
          )}
          left={{
          width: leftWidth, collapsed: leftCollapsed,
          onChange: setLeftWidth, onCommit: setLeftWidth, onReset: () => { setLeftWidth(TABLE_WING_LIMITS.left.default); },
          content: (
            <TableWing side="left" collapsed={leftCollapsed}
                value={activeLeft}
                items={leftKeys.map((key) => ({
                  key,
                  label: labelFor(key, role),
                }))}
                onChange={setLeftTab}
              >
                <PreviewReference {...preview.reference} />
              </TableWing>
          ),
        }}
          right={{
          width: rightWidth, collapsed: rightCollapsed,
          onChange: setRightWidth, onCommit: setRightWidth, onReset: () => { setRightWidth(TABLE_WING_LIMITS.right.default); },
          content: (
            <TableWing side="right" collapsed={rightCollapsed}
                value={activeRight}
                items={rightKeys.map((key) => ({
                  key,
                  label: (
                    <>
                      {labelFor(key, role)}
                      {key === "messages" || (key === "note" && role === "player" && activeRight !== "note") ? (
                        <UnreadDot privateTone srLabel="" />
                      ) : null}
                    </>
                  ),
                }))}
                onChange={setRightTab}
              >
                <PreviewInteraction {...preview.interaction} />
              </TableWing>
          ),
        }}
        >
          {(handles) => (
            <PreviewStory {...preview.story} handles={handles} />
          )}
        </TableColumns>

        <PreviewSeats {...preview.seats} />

        {rollStage.open ? (
          <RollStageOverlay
            entry={rollStage.active}
            grab={rollStage.manual?.preview}
            onCommitGrab={rollStage.commitGrab}
            onCancelGrab={rollStage.cancelGrab}
            onComplete={rollStage.completeActive}
          />
        ) : null}
      </div>
    </div>
  );
}
