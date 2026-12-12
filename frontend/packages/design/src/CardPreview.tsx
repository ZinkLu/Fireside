import { useState } from "react";
import { parse } from "yaml";
import { CharacterCard, type SheetSeat } from "@fireside/play-ui";
import { Button, Dialog, Segmented } from "@fireside/ui";
import { isJsonObject, isString } from "@fireside/domain";
import template from "../../../../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/角色卡样式.md?raw";
import ma from "../../../../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/人物/马长顺.md?raw";
import fang from "../../../../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/人物/方小满.md?raw";
import maImage from "../../../../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/assets/C01-ma-changshun.png";
import fangImage from "../../../../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/assets/C02-fang-xiaoman.png";
import background from "../../../../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/assets/U01-character-card-bg.webp";
import paper from "../../../../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/assets/U02-character-card-paper.webp";
import divider from "../../../../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/assets/U03-ink-divider.webp";

const templates = new Map([
  ["雪夜", template.split("---")[2]],
  [
    "浅色",
    '<character_card version="1" tone="light" style="background:#f9edcd;color:#442817;padding:16px"><field key="$name" as="title"/><field key="hp" as="bar" max="max_hp"/></character_card>',
  ],
  ["损坏的 XML", '<character_card version="1"><stack>'],
  [
    "无效样式",
    '<character_card version="1" style="position:fixed;padding:12px;background:#132a42"><field key="$name" as="title" style="color:#ffbc80;animation:none"/></character_card>',
  ],
]);

function sample(source: string, hurt: boolean): SheetSeat {
  const [, header, body] = source.split("---");
  const data: unknown = parse(header);

  if (!isJsonObject(data) || !isString(data.name) || !isString(data.summary) || !isJsonObject(data.attributes))
    throw new Error("Invalid preview character");

  const state = Object.entries(data.attributes).map(([key, value]) => ({
    key,
    value: key === "hp" && hurt ? Number(value) - 7 : value,
  }));

  return {
    name: data.name,
    summary: data.summary,
    body_markdown: body,
    role: "player",
    state,
    state_fields: [
      ...["str", "dex", "con", "int", "wis", "cha"].map((key) => ({ key, kind: "number", group: "abilities" })),
      ...["save_proficiencies", "save_modifiers", "skill_proficiencies", "skill_modifiers", "expertise"].map((key) => ({
        key,
        kind: "list",
        group: "Proficiencies",
      })),
    ],
  };
}

export function CardPreview() {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState("雪夜");
  const [person, setPerson] = useState("马长顺");
  const [size, setSize] = useState("320");
  const [hurt, setHurt] = useState(false);
  const seat = sample(person === "马长顺" ? ma : fang, hurt);
  const image = person === "马长顺" ? maImage : fangImage;

  return (
    <>
      <Button
        size="sm"
        onClick={() => {
          setOpen(true);
        }}
      >
        角色卡预览
      </Button>
      <Dialog
        open={open}
        wide
        title="角色卡预览"
        onClose={() => {
          setOpen(false);
        }}
      >
        <div className="wb-table-bar">
          <Segmented
            aria-label="模板"
            value={mode}
            options={[...templates.keys()].map((value) => ({ value, label: value }))}
            onChange={setMode}
          />
          <Segmented
            aria-label="人物"
            value={person}
            options={["马长顺", "方小满"].map((value) => ({ value, label: value }))}
            onChange={setPerson}
          />
          <Segmented
            aria-label="宽度"
            value={size}
            options={["220", "320", "460"].map((value) => ({ value, label: value }))}
            onChange={setSize}
          />
          <Button
            onClick={() => {
              setHurt(!hurt);
            }}
          >
            {hurt ? "恢复生命" : "扣除 7 点生命"}
          </Button>
        </div>
        <div className="wb-card-preview" style={{ width: Number(size) }}>
          <CharacterCard
            key={person}
            seat={seat}
            xml={templates.get(mode)}
            assets={{ card_bg: background, card_paper: paper, ink_divider: divider }}
            faceUrl={image}
            fullUrl={image}
          />
        </div>
      </Dialog>
    </>
  );
}
