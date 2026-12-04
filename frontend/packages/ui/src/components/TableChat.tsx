/** Shared Story Table IM messaging shell: whisper/OOC tabs, peer pills, thread view, and chat composer. */
import { useEffect, useRef, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { Button } from "./Button";
import { Icon } from "./Icon";
import { Segmented } from "./Segmented";
import { TextArea } from "./TextArea";

interface SeatTintStyle extends CSSProperties {
  "--seat"?: string;
}

const seatTint = (seatColor?: string): SeatTintStyle | undefined => seatColor ? { "--seat": seatColor } : undefined;

export type ChatSubTab = "whispers" | "ooc";

export interface ChatMessagesShellProps {
  activeTab: ChatSubTab;
  onChangeTab: (next: ChatSubTab) => void;
  unreadWhisper?: boolean;
  children: ReactNode;
}

/** Full-height IM messaging shell switching between private whispers and out-of-character discussion. */
export function ChatMessagesShell({
  activeTab,
  onChangeTab,
  unreadWhisper = false,
  children,
}: ChatMessagesShellProps) {
  return (
    <div className="fs-chat-shell">
      <div className="fs-chat-shell__head">
        <Segmented<ChatSubTab>
          block
          aria-label="消息分组"
          value={activeTab}
          options={[
            {
              value: "whispers",
              label: (
                <span className="fs-messages-panel__opt">
                  <span>私信</span>
                  {unreadWhisper && activeTab !== "whispers" ? <span className="fs-dot fs-dot--private" aria-hidden="true" /> : null}
                </span>
              ),
            },
            { value: "ooc", label: "场外讨论" },
          ]}
          onChange={onChangeTab}
        />
      </div>
      <div className="fs-chat-shell__body">
        {children}
      </div>
    </div>
  );
}

export interface ChatPeerOption {
  readonly id: string;
  readonly name: string;
  readonly seatColor?: string;
  readonly awaiting?: boolean;
}

export interface ChatPeerSelectorProps {
  peers: readonly ChatPeerOption[];
  selectedId: string;
  onSelect: (id: string) => void;
  ariaLabel?: string;
}

/** Horizontal radio pill strip letting the GM pick which character's private thread to inspect. */
export function ChatPeerSelector({
  peers,
  selectedId,
  onSelect,
  ariaLabel = "和谁的私信",
}: ChatPeerSelectorProps) {
  const peerRefs = useRef<(HTMLButtonElement | null)[]>([]);

  if (peers.length === 0) return null;
  const activeIndex = Math.max(0, peers.findIndex((peer) => peer.id === selectedId));

  const moveSelection = (nextIndex: number) => {
    const target = peers.at(nextIndex);

    if (!target) return;
    onSelect(target.id);
    peerRefs.current[nextIndex]?.focus();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (event.key === "ArrowRight" || event.key === "ArrowDown") {
      event.preventDefault();
      moveSelection((index + 1) % peers.length);
    } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
      event.preventDefault();
      moveSelection((index - 1 + peers.length) % peers.length);
    } else if (event.key === "Home") {
      event.preventDefault();
      moveSelection(0);
    } else if (event.key === "End") {
      event.preventDefault();
      moveSelection(peers.length - 1);
    }
  };

  return (
    <div className="fs-chat__peers" role="radiogroup" aria-label={ariaLabel}>
      {peers.map((peer, index) => {
        const selected = peer.id === selectedId;

        return (
          <Button
            key={peer.id}
            ref={(el) => { peerRefs.current[index] = el; }}
            size="sm"
            variant="ghost"
            role="radio"
            aria-checked={selected}
            tabIndex={index === activeIndex ? 0 : -1}
            className={`fs-chat__peer${selected ? " is-active" : ""}`}
            style={seatTint(peer.seatColor)}
            onClick={() => { onSelect(peer.id); }}
            onKeyDown={(event) => { handleKeyDown(event, index); }}
          >
            <span className="fs-chat__peer-dot" aria-hidden="true" />
            <span>{peer.name}</span>
            {peer.awaiting ? <span className="fs-dot fs-dot--private" aria-label="等回复" /> : null}
          </Button>
        );
      })}
    </div>
  );
}

export type ChatMessageItem =
  | {
      readonly kind: "reveal";
      readonly id: string;
      readonly title?: string;
      readonly text: string;
      /** Optional clue attachment (for example a native image figure) shown under the reveal text. */
      readonly attachment?: ReactNode;
    }
  | {
      readonly kind: "message";
      readonly id: string;
      readonly sender: string;
      readonly text: string;
      readonly mine: boolean;
      readonly grouped?: boolean;
      readonly seatColor?: string;
    };

export interface ChatThreadViewProps {
  messages: readonly ChatMessageItem[];
  /** Key identifying the active thread; triggers auto-scroll to latest when switched or appended. */
  threadKey: string;
  variant?: "whisper" | "ooc";
  emptyState?: ReactNode;
}

/** Auto-scrolling IM message list supporting grouped sender rows and inline GM reveal cards. */
export function ChatThreadView({
  messages,
  threadKey,
  variant = "whisper",
  emptyState,
}: ChatThreadViewProps) {
  const scroller = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scroller.current;

    if (el) el.scrollTop = el.scrollHeight;
  }, [messages.length, threadKey]);

  return (
    <div ref={scroller} className="fs-chat__scroll">
      {messages.length === 0 ? (
        emptyState ? <div className="fs-chat__empty">{emptyState}</div> : null
      ) : (
        <ul className="fs-chat__list">
          {messages.map((item) => {
            if (item.kind === "reveal") {
              return (
                <li key={item.id} className="fs-whisper__reveal">
                  <small>
                    <Icon name="eye" size={13} />
                    GM 透露{item.title ? `：${item.title}` : ""}
                  </small>
                  <p>{item.text}</p>
                  {item.attachment}
                </li>
              );
            }

            const bubbleClass = [
              "fs-whisper__msg",
              "fs-chat__bubble",
              variant === "ooc" ? "fs-chat__bubble--ooc" : undefined,
              item.mine ? "is-mine" : undefined,
            ].filter(Boolean).join(" ");

            return (
              <li
                key={item.id}
                className={`fs-chat__row${item.mine ? " is-mine" : ""}${item.grouped ? " is-cont" : ""}`}
                style={seatTint(item.seatColor)}
              >
                {!item.mine && !item.grouped ? <span className="fs-chat__sender">{item.sender}</span> : null}
                <div className={bubbleClass}>
                  <p>{item.text}</p>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export interface ChatComposerBarProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  inputLabel: string;
  placeholder: string;
  sendLabel: string;
  sendTitle?: string;
  privateTone?: boolean;
  loading?: boolean;
  maxLength?: number;
  error?: ReactNode;
}

/** Pill-shaped bottom IM input bar shared by private whispers and out-of-character table talk. */
export function ChatComposerBar({
  value,
  onChange,
  onSubmit,
  inputLabel,
  placeholder,
  sendLabel,
  sendTitle,
  privateTone = false,
  loading = false,
  maxLength = 2000,
  error,
}: ChatComposerBarProps) {
  const triggerSubmit = () => {
    if (value.trim() && !loading) onSubmit();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      triggerSubmit();
    }
  };

  return (
    <div className="fs-chat__foot">
      {error}
      <form
        className="fs-chat__composer fs-whisper__input"
        onSubmit={(event) => {
          event.preventDefault();
          triggerSubmit();
        }}
      >
        <TextArea
          autoGrow
          rows={1}
          className="fs-chat__textarea"
          aria-label={inputLabel}
          value={value}
          onChange={onChange}
          onKeyDown={onKeyDown}
          maxLength={maxLength}
          placeholder={placeholder}
        />
        <Button
          variant="ghost"
          icon
          size="sm"
          type="submit"
          className={`fs-chat__send${privateTone ? " fs-chat__send--private" : ""}`}
          aria-label={sendLabel}
          title={sendTitle ?? `${sendLabel}（Enter）`}
          disabled={!value.trim()}
          loading={loading}
        >
          <Icon name="send" size={15} />
        </Button>
      </form>
    </div>
  );
}
