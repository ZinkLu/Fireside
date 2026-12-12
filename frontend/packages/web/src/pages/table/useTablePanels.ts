import { useSeatReveals } from "@/entities/play";
import { type GameDetail, type GameEvent } from "@fireside/api-client";
import { isPrivateEvent, revealsFor } from "@fireside/domain";
import { useMediaQuery } from "@fireside/ui";
import {
  TABLE_BREAKPOINTS,
} from "@fireside/play-ui";
import { useMemo, useRef, useState, useLayoutEffect } from "react";
import {
  type MessageSubTab,
  isLeftPanelKey,
  isRightPanelKey,
  leftPanelsFor,
  rightPanelsFor,
  roleModeOf,
  shouldDefaultCollapseRight,
  type LeftPanelKey,
  type PanelKey,
  type RightPanelKey,
  readTableLayoutPrefs,
  TABLE_WING_LIMITS,
  writeTableLayoutPrefs,
  type TableLayoutState,
  useIsPhone,
} from "@/widgets/table";
import { FIRESIDE_THEME } from "@fireside/theme";

export function useTablePanels(game: GameDetail) {
  const isPhone = useIsPhone();
  const compact = useMediaQuery(TABLE_BREAKPOINTS.compact);
  const narrow = useMediaQuery(TABLE_BREAKPOINTS.narrow);
  const roleMode = roleModeOf(game);
  const leftPanels = leftPanelsFor(game);
  const rightPanels = rightPanelsFor(game);
  const [savedLayout] = useState(() => readTableLayoutPrefs(game.id));
  const [cardView, setCardView] = useState(savedLayout.cardView ?? "module");
  const [chosenLeft, setChosenLeft] = useState<LeftPanelKey | null>(null);
  const [chosenRight, setChosenRight] = useState<RightPanelKey | null>(null);
  const [leftCollapsedPref, setLeftCollapsedPref] = useState<boolean | undefined>(() => savedLayout.leftCollapsed);
  const [rightCollapsedPref, setRightCollapsedPref] = useState<boolean | undefined>(() => savedLayout.rightCollapsed);
  const [leftCollapsed, setLeftCollapsed] = useState(() => savedLayout.leftCollapsed ?? false);
  const [rightCollapsed, setRightCollapsed] = useState(() => savedLayout.rightCollapsed ?? shouldDefaultCollapseRight(game));
  const [leftWidth, setLeftWidth] = useState(() => savedLayout.leftWidth);
  const [rightWidth, setRightWidth] = useState(() => savedLayout.rightWidth);
  const previousStatus = useRef(game.status);
  useLayoutEffect(() => {
    if (previousStatus.current !== game.status && game.status === "ended") {
      setChosenLeft("recap");
      setLeftCollapsed(false);
      setRightCollapsed(true);
    }

    previousStatus.current = game.status;
  }, [game.status]);

  const leftPanel = chosenLeft && leftPanels.includes(chosenLeft) ? chosenLeft : leftPanels[0];
  const rightPanel = chosenRight && rightPanels.includes(chosenRight) ? chosenRight : rightPanels[0];
  const [sheet, setSheet] = useState<PanelKey | null>(null);
  const [messageTab, setMessageTab] = useState<MessageSubTab>("whispers");
  const [unreadWhisper, setUnreadWhisper] = useState(false);
  const [tabPulse, setTabPulse] = useState<Partial<Record<PanelKey, number>>>({});
  const [unread, setUnread] = useState<Partial<Record<PanelKey, boolean>>>({});
  const myClues = useSeatReveals(game, game.my_seat_id, !game.gm);
  const [seenThrough, setSeenThrough] = useState(game.last_seq);
  const seen = useMemo(() => new Set(myClues.reveals.filter(event => event.seq <= seenThrough).map(event => event.id)), [myClues.reveals, seenThrough]);

  const visibleLeft: LeftPanelKey | null = isPhone || narrow
    ? (isLeftPanelKey(sheet) ? sheet : null)
    : (leftCollapsed ? null : leftPanel);

  const visibleRight: RightPanelKey | null = isPhone || compact
    ? (isRightPanelKey(sheet) ? sheet : null)
    : (rightCollapsed ? null : rightPanel);

  const openLeft = (key: LeftPanelKey) => {
    setChosenLeft(key);
    setUnread((previous) => ({ ...previous, [key]: false }));

    if (key === "archive") setUnreadWhisper(false);
  };

  const openRight = (key: RightPanelKey) => {
    setChosenRight(key);
    setUnread((previous) => ({ ...previous, [key]: false }));

    if (key === "messages" && unreadWhisper) {
      setMessageTab("whispers");
      setUnreadWhisper(false);
    }

    if (key !== "note") setSeenThrough(game.last_seq);
  };

  const openSheet = (key: PanelKey) => {
    setSheet(key);

    if (isLeftPanelKey(key)) openLeft(key);
    else openRight(key);
  };

  const closeSheet = () => {
    if (sheet === "note") setSeenThrough(game.last_seq);
    setSheet(null);
  };

  const handleChangeMessageTab = (next: MessageSubTab) => {
    setMessageTab(next);

    if (next === "whispers") setUnreadWhisper(false);
  };

  const markLeft = (key: LeftPanelKey) => {
    if (visibleLeft !== key) {
      setUnread((previous) => ({ ...previous, [key]: true }));
      setTabPulse((previous) => ({ ...previous, [key]: (previous[key] ?? 0) + 1 }));
    }
  };

  const markRight = (key: RightPanelKey) => {
    if (visibleRight !== key) {
      setUnread((previous) => ({ ...previous, [key]: true }));
      setTabPulse((previous) => ({ ...previous, [key]: (previous[key] ?? 0) + 1 }));
    }
  };

  const layout: TableLayoutState = {
    cardView,
    changeCardView: (next) => {
      setCardView(next);
      writeTableLayoutPrefs(game.id, {
        leftWidth, rightWidth, leftCollapsed: leftCollapsedPref, rightCollapsed: rightCollapsedPref, cardView: next,
      });
    },
    roleMode,
    compact,
    narrow,
    leftCollapsed,
    rightCollapsed,
    leftWidth,
    rightWidth,
    onToggleLeft: () => {
      const next = !leftCollapsed;
      setLeftCollapsed(next);
      setLeftCollapsedPref(next);

      if (!next) {
        setUnread((previous) => ({ ...previous, [leftPanel]: false }));

        if (leftPanel === "archive") setUnreadWhisper(false);
      }

      writeTableLayoutPrefs(game.id, {
        leftWidth,
        rightWidth,
        leftCollapsed: next,
        rightCollapsed: rightCollapsedPref,
      });
    },
    onToggleRight: () => {
      const next = !rightCollapsed;
      setRightCollapsed(next);
      setRightCollapsedPref(next);

      if (!next) {
        setUnread((previous) => ({ ...previous, [rightPanel]: false }));

        if (rightPanel === "messages" && unreadWhisper) {
          setMessageTab("whispers");
          setUnreadWhisper(false);
        }
      } else if (rightPanel === "note") {
        setSeenThrough(game.last_seq);
      }

      writeTableLayoutPrefs(game.id, {
        leftWidth,
        rightWidth,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: next,
      });
    },
    onChangeLeftWidth: setLeftWidth,
    onCommitLeftWidth: (next) => {
      setLeftWidth(next);
      writeTableLayoutPrefs(game.id, {
        leftWidth: next,
        rightWidth,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: rightCollapsedPref,
      });
    },
    onResetLeftWidth: () => {
      const next = TABLE_WING_LIMITS.left.default;
      setLeftWidth(next);
      writeTableLayoutPrefs(game.id, {
        leftWidth: next,
        rightWidth,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: rightCollapsedPref,
      });
    },
    onChangeRightWidth: setRightWidth,
    onCommitRightWidth: (next) => {
      setRightWidth(next);
      writeTableLayoutPrefs(game.id, {
        leftWidth,
        rightWidth: next,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: rightCollapsedPref,
      });
    },
    onResetRightWidth: () => {
      const next = TABLE_WING_LIMITS.right.default;
      setRightWidth(next);
      writeTableLayoutPrefs(game.id, {
        leftWidth,
        rightWidth: next,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: rightCollapsedPref,
      });
    },
    leftPanels,
    leftPanel,
    openLeft,
    rightPanels,
    rightPanel,
    openRight,
    sheet,
    openSheet,
    closeSheet,
    unread,
    tabPulse,
    unreadWhisper,
    messageTab,
    onChangeMessageTab: handleChangeMessageTab,
    seen,
    theme: FIRESIDE_THEME,
  };

  const observeEvent = (event: GameEvent) => {
    // A clue for this seat lands in the notebook as well as the story or the private thread.
    if (game.my_seat_id && revealsFor([event], game.my_seat_id).length > 0) markRight("note");

    if (isPrivateEvent(event) && event.author_seat_id !== game.my_seat_id) {
      if (rightPanels.includes("messages")) {
        if (!(visibleRight === "messages" && messageTab === "whispers")) setUnreadWhisper(true);
        markRight("messages");
      } else if (leftPanels.includes("archive")) {
        if (visibleLeft !== "archive") setUnreadWhisper(true);
        markLeft("archive");
      }
    }
  };

  return { layout, isPhone, setSheet, observeEvent };
}
