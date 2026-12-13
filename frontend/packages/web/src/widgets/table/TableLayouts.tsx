import { CardToggle } from "./CardPanel";
import { statusText, phoneTabKeys } from "./tableNavigation";
import { useTableData, useTableLayout, useTableActions } from "./tableContexts";
import { Button, Drawer, Icon } from "@fireside/ui";
import {
  preventOrphanMiddleDot,
  UnreadDot,
  TableColumns,
} from "@fireside/play-ui";
import { useEffect, useRef } from "react";
import {
  PANEL_ICONS,
  panelLabel,
} from "./panels";
import { WingPanelBody, BackLink, ConnectionBadge, TopBar, LeftWing, RightWing, SheetDrawer } from "./TableWings";
import { StorySurface } from "./TableStorySurface";

/** Desktop transcript framed by resizable left read-only wing and right interactive wing. */
function ColumnsLayout() {
  const layout = useTableLayout();

  return (
    <TableColumns
      topBar={<TopBar />}
      left={{
          width: layout.leftWidth, collapsed: layout.leftCollapsed,
          hidden: layout.narrow,
          onChange: layout.onChangeLeftWidth, onCommit: layout.onCommitLeftWidth, onReset: layout.onResetLeftWidth,
          content: <LeftWing />,
        }}
      right={{
          width: layout.rightWidth, collapsed: layout.rightCollapsed,
          hidden: layout.compact,
          onChange: layout.onChangeRightWidth, onCommit: layout.onCommitRightWidth, onReset: layout.onResetRightWidth,
          content: <RightWing />,
        }}
    >
      {(handles) => <StorySurface>{handles}</StorySurface>}
    </TableColumns>
  );
}

export function TableLayout() {
  const layout = useTableLayout();

  return <><ColumnsLayout />{layout.compact && <SheetDrawer />}</>;
}

/** Mobile table with transcript, unified dock, and slimmed reference drawers. */
export function PhoneLayout() {
  const data = useTableData();
  const layout = useTableLayout();
  const actions = useTableActions();
  const { game } = data;
  const { sheet } = layout;
  const bottomTabs = phoneTabKeys(layout);
  const phone = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const viewport = window.visualViewport;
    const el = phone.current;

    if (!viewport || !el) return;
    // Some mobile keyboards resize only the visual viewport. Keep the dock within it
    // while allowing pinch zoom to pan the page normally.
    const fit = () => { el.style.maxHeight = viewport.scale === 1 ? `${String(viewport.height)}px` : ""; };

    fit();
    viewport.addEventListener("resize", fit);

    return () => { viewport.removeEventListener("resize", fit); };
  }, []);

  return (
    <div className="fs-phone" ref={phone}>
      <header className="fs-phone__top">
        <BackLink large />
        <div className="fs-phone__title">
          <h1>{preventOrphanMiddleDot(game.scene_title)}</h1>
          <small>{preventOrphanMiddleDot(`${game.title} · ${statusText(game)}`)}</small>
        </div>
        <div className="fs-phone__top-actions">
          <CardToggle />
          {!data.isGuest ? (
            <Button variant="ghost" icon size="lg" aria-label="座位与邀请" title="座位与邀请" onClick={actions.onOpenSeats}>
              <Icon name="users" size={19} />
            </Button>
          ) : null}
          <Button variant="ghost" icon size="lg" aria-label="场景与在场人物" title="场景与在场人物" onClick={() => { layout.openSheet("scene"); }}>
            <Icon name="bookmark" size={19} />
          </Button>
        </div>
      </header>
      <ConnectionBadge />
      <StorySurface phone />
      <nav className="fs-tabbar" aria-label="这一局的资料">
        {bottomTabs.map((key) => {
          const unread = Boolean(layout.unread[key]);
          const pulse = layout.tabPulse[key];
          const privateDot = ((key === "messages" || key === "archive") && layout.unreadWhisper) || key === "note";

          return (
            <Button
              key={key}
              variant="ghost"
              className="fs-tabbar__item"
              aria-pressed={sheet === key}
              onClick={() => { layout.openSheet(key); }}
            >
              <Icon name={PANEL_ICONS[key]} size={19} />
              <span>{panelLabel(key, layout.roleMode)}</span>
              {unread ? <UnreadDot privateTone={privateDot} pulseKey={pulse} /> : null}
            </Button>
          );
        })}
      </nav>
      {sheet ? (
        <Drawer open fill={sheet === "messages" || sheet === "ooc" || sheet === "note"} title={<>{panelLabel(sheet, layout.roleMode)} <CardToggle /></>} closeLabel="关闭" onClose={layout.closeSheet}>
          <div className="fs-phone__sheet">
            <WingPanelBody page={sheet} />
          </div>
        </Drawer>
      ) : null}
    </div>
  );
}
