import type { ImageView, SeatDetail, StateItem } from "@fireside/api-client";
import { CharacterCard, SheetFields } from "@fireside/play-ui";
import { Button } from "@fireside/ui";
import { useTableData, useTableLayout } from "./tableContexts";
import { useState } from "react";
import { mediaImageUrl } from "@/entities/media";
import { MarkdownText } from "./KnowledgePanel";
import { SeatAvatar } from "@/features/cast";

/** Align numbers in a column and show long text states on a separate row. */
export function StateList({ items }: { items: readonly StateItem[] }) {
  if (!items.length) return <p className="fs-field__hint">GM 还没记下什么。</p>;

  return <SheetFields items={items} />;
}

export function CardToggle() {
  const { game } = useTableData();
  const { cardView, changeCardView } = useTableLayout();

  if (!game.table_ui) return null;
  const custom = cardView === "module";

  return (
    <Button
      size="sm"
      variant="ghost"
      aria-label={custom ? "原生外观" : "自定义外观"}
      onClick={() => {
        changeCardView(custom ? "native" : "module");
      }}
    >
      {custom ? "原生外观" : "自定义外观"}
    </Button>
  );
}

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

  const { game } = useTableData();
  const { cardView } = useTableLayout();
  const ui = cardView === "module" ? game.table_ui : null;

  return (
    <CharacterCard
      seat={seat}
      xml={ui?.xml}
      assets={Object.fromEntries(
        Object.entries(ui?.assets ?? {}).map(([name, asset]) => [name, mediaImageUrl(asset.key, "medium")]),
      )}
      faceUrl={image ? mediaImageUrl(image.key, image.face) : undefined}
      fullUrl={image ? mediaImageUrl(image.key, "medium") : undefined}
      avatar={
        <SeatAvatar
          seat={{ name: seat.name, entity_id: seat.entity_id, role: seat.role }}
          image={image}
          color={seatColor}
          size="lg"
        />
      }
      markdown={(text) => <MarkdownText text={text} images={seat.images} />}
      portrait={
        showPortrait && image ? (
          <figure data-testid="sheet-portrait" className="fs-sheet__portrait">
            <img
              src={mediaImageUrl(image.key, "medium")}
              alt={seat.name}
              width={image.width}
              height={image.height}
              loading="lazy"
              decoding="async"
              onError={() => {
                setFailedKey(image.key);
              }}
            />
          </figure>
        ) : null
      }
    />
  );
}
