import { statusText } from "./tableNavigation";
import { useTableData, useTableLayout, useTablePresentation, useTableActions, type TableLayout as TableLayoutState } from "./tableContexts";
import { presentSeatCount } from "@fireside/domain";
import { Button, Drawer, PanelSection, Tabs, Icon } from "@fireside/ui";
import {
  ChapterList,
  SceneHeading,
  ScenePaceBadge,
  TableOptionsMenu,
  TableTopBar,
  UnreadDot,
  TableWing,
} from "@fireside/play-ui";
import { useMemo } from "react";
import { Link } from "react-router";
import { APP_MODULES } from "@/entities/navigation";
import { useReadingPrefs } from "@/entities/preferences";
import { CastList } from "@/features/cast";
import {
  PANEL_ICONS,
  panelLabel,
  type PanelKey,
} from "./panels";
import { PanelBody } from "./panelBody";
import { extractSceneChapters } from "./tableIndex";

function PanelTabLabel({ panelKey: key }: { panelKey: PanelKey }) {
  const layout = useTableLayout();
  const unread = Boolean(layout.unread[key]);
  const pulse = layout.tabPulse[key];
  const privateDot = ((key === "messages" || key === "archive") && layout.unreadWhisper) || key === "note";

  return (
    <>
      {panelLabel(key, layout.roleMode)}
      {unread ? <UnreadDot privateTone={privateDot} pulseKey={pulse} /> : null}
    </>
  );
}

/** Available drawer pages for compact (right wing only) or narrow (both wings) viewports. */
function sheetKeys(layout: TableLayoutState): PanelKey[] {
  if (layout.narrow) return [...layout.leftPanels, ...layout.rightPanels];

  return [...layout.rightPanels];
}

function SceneInfo() {
  const data = useTableData();
  const presentation = useTablePresentation();
  const { game } = data;

  const chapters = useMemo(
    () => extractSceneChapters(data.events.data ?? [], game.scene_title),
    [data.events.data, game.scene_title],
  );

  return (
    <div className="fs-col__pad fs-panel-stack">
      <SceneHeading title={game.scene_title || undefined} meta={game.scene_time || undefined} />

      <PanelSection
        title="在场"
        meta={presentSeatCount(game.seats)}
        actions={(
          <ScenePaceBadge
            pace={game.status === "active" ? game.pace : "ended"}
            label={statusText(game)}
            live={game.status === "active" && game.pace !== "paused"}
          />
        )}
      >
        <CastList game={game} thinking={data.thinking} isGuest={data.isGuest} />
      </PanelSection>

      {chapters.length > 0 ? (
        <PanelSection title="本局幕次" meta={chapters.length}>
          <ChapterList
            items={chapters}
            onSelect={(chapter) => {
              const target = chapters.find((item) => item.id === chapter.id);

              if (target) presentation.onJumpToEvent(target.eventId);
            }}
          />
        </PanelSection>
      ) : null}
    </div>
  );
}

/** Render either the scene overview or one of the read-only / interactive panels. */
export function WingPanelBody({ page }: { page: PanelKey }) {
  const data = useTableData();
  const layout = useTableLayout();
  const presentation = useTablePresentation();

  if (page === "scene") return <SceneInfo />;
  const fill = page === "messages" || page === "ooc" || page === "note";

  return (
    <div className={fill ? "fs-col__fill" : "fs-col__pad"}>
      <PanelBody
        panel={page}
        game={data.game}
        me={data.me}
        seen={layout.seen}
        events={data.events.data ?? []}
        messageTab={layout.messageTab}
        onChangeMessageTab={layout.onChangeMessageTab}
        unreadWhisper={layout.unreadWhisper}
        onJumpToEvent={presentation.onJumpToEvent}
      />
    </div>
  );
}

/** Invited guests stay at their table. Owners may return to the lobby. */
export function BackLink({ compact = false, large = false }: { compact?: boolean; large?: boolean }) {
  const data = useTableData();

  if (data.isGuest) return <span className="fs-topbar__brand" aria-hidden="true"><Icon name="flame" size={18} /></span>;

  const label = `返回${APP_MODULES.home.label}`;

  if (compact || large) {
    return (
      <Link className={`fs-btn fs-btn--ghost fs-btn--icon${large ? " fs-btn--lg" : ""}`} to={APP_MODULES.home.to} aria-label={label} title={label}>
        <Icon name="back" size={20} />
      </Link>
    );
  }

  return (
    <Link className="fs-btn fs-btn--ghost fs-btn--sm fs-topbar__back" to={APP_MODULES.home.to} aria-label={label} title={label}>
      <Icon name="back" size={14} />
      <span>{APP_MODULES.home.label}</span>
    </Link>
  );
}

export function ConnectionBadge() {
  const data = useTableData();

  if (data.connection === "open") return null;

  return <span className="fs-chip fs-chip--warn" role="status">{data.connection === "connecting" ? "正在连接…" : "连接中断，正在重连…"}</span>;
}

/** Open collapsed sidebar pages in the drawer on narrower viewports. */
function SheetButtons() {
  const layout = useTableLayout();

  return (
    <span className="fs-topbar__sheets" role="group" aria-label="这一局的资料">
      {sheetKeys(layout).map((key) => {
        const unread = Boolean(layout.unread[key]);
        const pulse = layout.tabPulse[key];
        const label = panelLabel(key, layout.roleMode);
        const privateDot = ((key === "messages" || key === "archive") && layout.unreadWhisper) || key === "note";

        return (
          <Button
            key={key}
            variant="ghost"
            icon
            aria-label={unread ? `${label}，有新内容` : label}
            title={label}
            aria-pressed={layout.sheet === key}
            onClick={() => { layout.openSheet(key); }}
          >
            <Icon name={PANEL_ICONS[key]} size={19} />
            {unread ? <UnreadDot privateTone={privateDot} pulseKey={pulse} /> : null}
          </Button>
        );
      })}
    </span>
  );
}

export function TopBar() {
  const data = useTableData();
  const layout = useTableLayout();
  const actions = useTableActions();
  const { prefs, update } = useReadingPrefs();
  const showScenePill = layout.leftCollapsed || layout.narrow || layout.leftPanel !== "scene";
  const leftHasUnread = layout.leftPanels.some((key) => Boolean(layout.unread[key]));
  const rightHasUnread = layout.rightPanels.some((key) => Boolean(layout.unread[key]));

  const themePresets = useMemo(
    () => layout.themePresets.map((preset) => ({ id: preset.id, name: preset.name, accentColor: preset.colors.accent })),
    [layout.themePresets],
  );

  return (
    <TableTopBar
      back={<BackLink compact={layout.narrow} />}
      title={data.game.title}
      sceneTitle={showScenePill && data.game.scene_title ? data.game.scene_title : undefined}
      status={<ConnectionBadge />}
      onOpenSeats={!data.isGuest ? actions.onOpenSeats : undefined}
      wings={!layout.narrow ? {
        leftOpen: !layout.leftCollapsed,
        leftUnread: leftHasUnread,
        leftUnreadPrivate: Boolean(layout.unread.archive) && layout.unreadWhisper,
        onToggleLeft: layout.onToggleLeft,
        showRight: !layout.compact,
        rightOpen: !layout.rightCollapsed,
        rightUnread: rightHasUnread,
        rightUnreadPrivate: Boolean(layout.unread.messages && layout.unreadWhisper) || Boolean(layout.unread.note),
        onToggleRight: layout.onToggleRight,
      } : undefined}
      optionsMenu={(
        <TableOptionsMenu
          themeId={layout.theme.id}
          themeName={layout.theme.name}
          themeAccentColor={layout.theme.colors.accent}
          themePresets={themePresets}
          onSelectThemePreset={layout.onSelectThemePreset}
          onSelectCustomColor={layout.onSelectCustomColor}
          readSize={prefs.readSize}
          onChangeReadSize={(readSize) => { update({ readSize }); }}
          footerAction={!data.isGuest && data.game.gm ? { label: "调用记录", icon: "archive", onClick: actions.onTraces } : undefined}
        />
      )}
      trailing={layout.compact ? <SheetButtons /> : undefined}
    />
  );
}

/** Left read-only reference wing (scene log, character sheet, clues, module book, archive, ended index). */
export function LeftWing() {
  const layout = useTableLayout();

  if (layout.narrow) return null;

  return (
    <TableWing side="left" collapsed={layout.leftCollapsed}
        value={layout.leftPanel}
        items={layout.leftPanels.map((key) => ({ key, label: <PanelTabLabel panelKey={key} /> }))}
        onChange={layout.openLeft}
      >
        <WingPanelBody page={layout.leftPanel} />
      </TableWing>
  );
}

/** Right interactive wing (GM desk, messaging, notebooks, table talk). */
export function RightWing() {
  const layout = useTableLayout();

  if (layout.compact) return null;

  return (
    <TableWing side="right" collapsed={layout.rightCollapsed}
        value={layout.rightPanel}
        items={layout.rightPanels.map((key) => ({ key, label: <PanelTabLabel panelKey={key} /> }))}
        onChange={layout.openRight}
      >
        <WingPanelBody page={layout.rightPanel} />
      </TableWing>
  );
}

/** Use the same reference and interactive panels in the narrow-viewport drawer. */
export function SheetDrawer() {
  const layout = useTableLayout();
  const sheet = layout.sheet;

  if (!sheet) return null;

  return (
    <Drawer open side="right" title="这一局的资料" closeLabel="关闭资料" onClose={layout.closeSheet}>
      <Tabs
        panel
        value={sheet}
        items={sheetKeys(layout).map((key) => ({ key, label: <PanelTabLabel panelKey={key} /> }))}
        onChange={layout.openSheet}
      >
        <WingPanelBody page={sheet} />
      </Tabs>
    </Drawer>
  );
}
