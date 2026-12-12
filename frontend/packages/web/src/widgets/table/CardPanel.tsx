import type { ImageView, SeatDetail, StateItem } from "@fireside/api-client";
import { isNumber, isString, seatRoleLabels } from "@fireside/domain";
import { useState } from "react";
import { mediaImageUrl } from "@/entities/media";
import { MarkdownText } from "./KnowledgePanel";
import { SeatAvatar } from "@/features/cast";

/** Align numbers in a column and show long text states on a separate row. */
export function StateList({ items }: { items: readonly StateItem[] }) {
  if (!items.length) return <p className="fs-field__hint">GM 还没记下什么。</p>;

  return (
    <dl className="fs-facts">
      {items.map((item) => (
        <div key={item.key} className={isNumber(item.value) ? "is-num" : undefined}>
          <dt>{item.key}</dt>
          <dd>{isString(item.value) ? item.value : JSON.stringify(item.value)}</dd>
        </div>
      ))}
    </dl>
  );
}

function Part({ label, text }: { label: string; text?: string | null }) {
  return text ? <div className="fs-sheet__section"><h4>{label}</h4><p>{text}</p></div> : null;
}

/** Clean character reference placing live status above summary and character sheet prose. */
export function SeatCardView({
  seat,
  seatColor,
  image = null,
}: {
  seat: SeatDetail;
  seatColor?: string;
  image?: ImageView | null;
}) {
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const showPortrait = Boolean(image && failedKey !== image.key);

  return (
    <section className="fs-sheet" aria-label={`${seat.name}的人物文档`}>
      {showPortrait && image ? (
        <figure data-testid="sheet-portrait" className="fs-sheet__portrait">
          <img
            src={mediaImageUrl(image.key, "medium")}
            alt={seat.name}
            width={image.width}
            height={image.height}
            loading="lazy"
            decoding="async"
            onError={() => { setFailedKey(image.key); }}
          />
        </figure>
      ) : null}
      <header data-testid="sheet-head" className="fs-sheet__head">
        <SeatAvatar seat={{ name: seat.name, entity_id: seat.entity_id, role: seat.role }} image={image} color={seatColor} size="lg" />
        <div><h3>{seat.name}</h3><p>{seatRoleLabels[seat.role]}</p></div>
      </header>
      {seat.state.length ? <div className="fs-sheet__section"><h4>状态</h4><StateList items={seat.state} /></div> : null}
      <Part label="简介" text={seat.summary} />
      <div className="fs-sheet__section"><h4>正文</h4><MarkdownText text={seat.body_markdown} images={seat.images} /></div>
    </section>
  );
}
