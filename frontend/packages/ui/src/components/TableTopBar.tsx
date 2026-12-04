/** Shared Story Table top bar, wing toggle glyph, unread dot, and options menu popover. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "./Button";
import { Icon, type IconName } from "./Icon";
import { TABLE_READ_SIZE_OPTIONS, type TableReadSize } from "./readingSize";
import { preventOrphanMiddleDot } from "./scriptText";
import { Segmented } from "./Segmented";
import { TextInput } from "./TextInput";

export interface WingGlyphProps {
  side: "left" | "right";
  open: boolean;
}

/** Minimal split-panel icon indicating whether the left or right Story Table wing is open. */
export function WingGlyph({ side, open }: WingGlyphProps) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <rect x="1.75" y="2.25" width="12.5" height="11.5" rx="2.25" stroke="currentColor" strokeWidth="1.25" />
      {side === "left" ? (
        <>
          <line x1="6" y1="2.5" x2="6" y2="13.5" stroke="currentColor" strokeWidth="1.25" />
          {open ? <rect x="2.5" y="3" width="3" height="10" rx="1" fill="currentColor" fillOpacity="0.28" /> : null}
        </>
      ) : (
        <>
          <line x1="10" y1="2.5" x2="10" y2="13.5" stroke="currentColor" strokeWidth="1.25" />
          {open ? <rect x="10.5" y="3" width="3" height="10" rx="1" fill="currentColor" fillOpacity="0.28" /> : null}
        </>
      )}
    </svg>
  );
}

export interface UnreadDotProps {
  privateTone?: boolean;
  pulseKey?: number;
  srLabel?: string;
}

/** Compact unread indicator dot placed beside tabs, wing buttons, or mobile nav icons. */
export function UnreadDot({ privateTone = false, pulseKey, srLabel = "，有新内容" }: UnreadDotProps) {
  return (
    <span key={pulseKey} className={`fs-dot${privateTone ? " fs-dot--private" : ""}${pulseKey ? " is-pulsing" : ""}`}>
      {srLabel ? <span className="fs-sr">{srLabel}</span> : null}
    </span>
  );
}

export interface TableThemePresetOption {
  readonly id: string;
  readonly name: string;
  readonly accentColor: string;
}

export interface TableOptionsMenuProps {
  themeId: string;
  themeName: string;
  themeAccentColor: string;
  themePresets: readonly TableThemePresetOption[];
  onSelectThemePreset: (presetId: string) => void;
  onSelectCustomColor?: (hex: string) => void;
  readSize: TableReadSize;
  onChangeReadSize: (size: TableReadSize) => void;
  footerAction?: {
    label: string;
    icon?: IconName;
    onClick: () => void;
  };
}

/** Consolidated options menu housing theme palette, reading size, and optional GM traces action. */
export function TableOptionsMenu({
  themeId,
  themeName,
  themeAccentColor,
  themePresets,
  onSelectThemePreset,
  onSelectCustomColor,
  readSize,
  onChangeReadSize,
  footerAction,
}: TableOptionsMenuProps) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    menuRef.current?.focus({ preventScroll: true });

    const onPointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && wrapRef.current && !wrapRef.current.contains(event.target)) {
        setOpen(false);
      }
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus({ preventScroll: true });
      }
    };

    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);

    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <span ref={wrapRef} className="fs-topbar__theme-wrap">
      <Button
        ref={triggerRef}
        size="sm"
        variant="ghost"
        icon
        className="fs-topbar__more-btn"
        aria-label="牌桌选项"
        title="牌桌选项"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => { setOpen((previous) => !previous); }}
      >
        <Icon name="more" size={18} />
      </Button>
      {open ? (
        <div ref={menuRef} className="fs-table-menu" role="dialog" aria-label="牌桌选项" tabIndex={-1}>
          <div className="fs-table-menu__section" role="region" aria-label="切换全局主题色">
            <div className="fs-table-menu__head">
              <span>全局主题色</span>
              <small>{themeName}</small>
            </div>
            <div className="fs-theme-swatches">
              {themePresets.map((preset) => (
                <Button
                  key={preset.id}
                  variant="ghost"
                  className="fs-swatch-dot"
                  style={{ backgroundColor: preset.accentColor }}
                  title={preset.name}
                  aria-label={preset.name}
                  aria-pressed={themeId === preset.id}
                  onClick={() => { onSelectThemePreset(preset.id); }}
                />
              ))}
              {onSelectCustomColor ? (
                <TextInput
                  type="color"
                  className="fs-popover-color"
                  value={themeAccentColor}
                  title="自定义主题色"
                  aria-label="自定义主题色"
                  onChange={onSelectCustomColor}
                />
              ) : null}
            </div>
          </div>

          <div className="fs-table-menu__section">
            <div className="fs-table-menu__head">
              <span>阅读字号</span>
            </div>
            <div className="fs-table-menu__prefs">
              <Segmented<TableReadSize>
                block
                aria-label="阅读字号"
                value={readSize}
                options={TABLE_READ_SIZE_OPTIONS}
                onChange={onChangeReadSize}
              />
            </div>
          </div>

          {footerAction ? (
            <div className="fs-table-menu__footer">
              <Button
                size="sm"
                variant="ghost"
                className="fs-table-menu__action"
                onClick={() => {
                  setOpen(false);
                  footerAction.onClick();
                }}
              >
                <Icon name={footerAction.icon ?? "archive"} size={15} />
                <span>{footerAction.label}</span>
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}
    </span>
  );
}

export interface TableTopBarWings {
  leftOpen: boolean;
  leftUnread?: boolean;
  leftUnreadPrivate?: boolean;
  onToggleLeft: () => void;
  showRight: boolean;
  rightOpen: boolean;
  rightUnread?: boolean;
  rightUnreadPrivate?: boolean;
  onToggleRight: () => void;
}

export interface TableTopBarProps {
  back: ReactNode;
  title: string;
  sceneTitle?: string;
  center?: ReactNode;
  status?: ReactNode;
  onOpenSeats?: () => void;
  wings?: TableTopBarWings;
  optionsMenu?: ReactNode;
  trailing?: ReactNode;
}

/** Full-width Story Table top chrome anchoring navigation, scene title, seats, wing toggles, and options. */
export function TableTopBar({
  back,
  title,
  sceneTitle,
  center,
  status,
  onOpenSeats,
  wings,
  optionsMenu,
  trailing,
}: TableTopBarProps) {
  return (
    <header className="fs-topbar">
      <div className="fs-topbar__lead">
        {back}
        <span className="fs-topbar__sep" aria-hidden="true" />
        <h1 className="fs-topbar__title">{title}</h1>
        {sceneTitle ? (
          <span className="fs-topbar__scene" title={sceneTitle}>
            {preventOrphanMiddleDot(sceneTitle)}
          </span>
        ) : null}
      </div>
      {center}
      <span className="fs-topbar__end">
        {status}
        {onOpenSeats ? (
          <Button
            size="sm"
            variant="ghost"
            className="fs-topbar__seats-btn"
            aria-label="座位与邀请"
            title="座位与邀请"
            onClick={onOpenSeats}
          >
            <Icon name="users" size={15} />
            <span>座位</span>
          </Button>
        ) : null}
        {wings ? (
          <span className="fs-topbar__wings" role="group" aria-label="展开或收起侧栏">
            <Button
              size="sm"
              variant="ghost"
              icon
              className="fs-topbar__wing-btn"
              aria-label={wings.leftOpen ? "收起左栏" : "展开左栏"}
              title={wings.leftOpen ? "收起左栏（只读资料）" : "展开左栏（只读资料）"}
              aria-pressed={wings.leftOpen}
              onClick={wings.onToggleLeft}
            >
              <WingGlyph side="left" open={wings.leftOpen} />
              {!wings.leftOpen && wings.leftUnread ? (
                <UnreadDot privateTone={wings.leftUnreadPrivate} />
              ) : null}
            </Button>
            {wings.showRight ? (
              <Button
                size="sm"
                variant="ghost"
                icon
                className="fs-topbar__wing-btn"
                aria-label={wings.rightOpen ? "收起右栏" : "展开右栏"}
                title={wings.rightOpen ? "收起右栏（互动操作）" : "展开右栏（互动操作）"}
                aria-pressed={wings.rightOpen}
                onClick={wings.onToggleRight}
              >
                <WingGlyph side="right" open={wings.rightOpen} />
                {!wings.rightOpen && wings.rightUnread ? (
                  <UnreadDot privateTone={wings.rightUnreadPrivate} />
                ) : null}
              </Button>
            ) : null}
          </span>
        ) : null}
        {optionsMenu}
        {trailing}
      </span>
    </header>
  );
}
