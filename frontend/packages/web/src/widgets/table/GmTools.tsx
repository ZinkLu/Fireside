import { speakAsNpc, calculate, rollAsGm, narrate, useGameBook } from "@/entities/play";
import type { GameDetail } from "@fireside/api-client";
import { ActionRow, Banner, Button, Checkbox, Dialog, Field, PanelSection, Select, TextArea, TextInput } from "@fireside/ui";
import { useMemo, useState } from "react";
import { mediaImageUrl } from "@/entities/media";
import { errorText } from "@/shared/i18n/errors";
import { useGameAction } from "./api";
import { bookDocumentOptions, documentImageChoices } from "./tableVisuals";

const titles = {
  "npc-lines": "扮演路人",
  calculate: "本局计算器",
  "gm-rolls": "主持掷骰",
  narration: "展示资料图",
};

type Tool = keyof typeof titles;

function ShowImageDialog({ game, close }: { game: GameDetail; close: () => void }) {
  const [key] = useState(() => crypto.randomUUID());
  const book = useGameBook(game, true);
  const [doc, setDoc] = useState("");
  const [imageSelector, setImageSelector] = useState("");
  const [caption, setCaption] = useState("");

  const docOptions = useMemo(
    () => bookDocumentOptions(book.data).filter((item) => item.hasImage),
    [book.data],
  );

  const selectedDoc = doc || (docOptions.at(0)?.value ?? "");

  const selectedEntry = useMemo(
    () => book.data?.entries.find((entry) => entry.id === selectedDoc),
    [book.data, selectedDoc],
  );

  const imageChoices = useMemo(() => documentImageChoices(selectedEntry), [selectedEntry]);

  const effectiveImage = imageChoices.some((choice) => choice.value === imageSelector)
    ? imageSelector
    : (imageChoices.at(0)?.value ?? "");

  const chosenChoice = imageChoices.find((choice) => choice.value === effectiveImage);
  const preview = chosenChoice?.assetId ? book.data?.images?.[chosenChoice.assetId] : undefined;

  const submit = useGameAction(game.id, (client) => narrate(client, game.id, {
    text: caption.trim(),
    doc: selectedDoc,
    image: effectiveImage || null,
    client_key: key,
  }), { onDone: close });

  return (
    <Dialog
      open
      title={titles.narration}
      onClose={close}
      footer={
        <Button variant="primary" disabled={!selectedDoc} loading={submit.isPending} onClick={() => { submit.mutate(); }}>
          展示给当前场景
        </Button>
      }
    >
      {docOptions.length > 0 ? (
        <>
          <Field label="来源文档">
            <Select
              aria-label="来源文档"
              value={selectedDoc}
              onChange={(next) => { setDoc(next); setImageSelector(""); }}
              options={docOptions.map(({ value, label }) => ({ value, label }))}
            />
          </Field>
          {imageChoices.length > 1 ? (
            <Field label="选择图片">
              <Select
                aria-label="选择图片"
                value={effectiveImage}
                onChange={setImageSelector}
                options={imageChoices.map(({ value, label }) => ({ value, label }))}
              />
            </Field>
          ) : null}
          {preview ? (
            <figure className="fs-gm-image-preview">
              <img
                src={mediaImageUrl(preview.key, "thumb")}
                alt={chosenChoice?.label ?? ""}
                width={preview.width}
                height={preview.height}
                loading="lazy"
              />
            </figure>
          ) : null}
          <Field label="配文（可选）">
            <TextArea rows={2} value={caption} onChange={setCaption} placeholder="留空时使用图片说明" />
          </Field>
        </>
      ) : (
        <p className="fs-field__hint">这份模组里的文档还没有配图，可以先在工坊为文档添加图片。</p>
      )}
      {Boolean(submit.error) && <Banner tone="danger">{errorText(submit.error)}</Banner>}
    </Dialog>
  );
}

function ToolDialog({ game, tool, close }: { game: GameDetail; tool: Exclude<Tool, "narration">; close: () => void }) {
  const [key] = useState(() => crypto.randomUUID());
  const [actor, setActor] = useState("");
  const [text, setText] = useState("");
  const [reason, setReason] = useState("");
  const [action, setAction] = useState("");
  const [target, setTarget] = useState("");
  const [comparator, setComparator] = useState<">=" | "<=" | ">" | "<">(">=");
  const [secret, setSecret] = useState(false);

  const submit = useGameAction(game.id, (client) => {
    if (tool === "npc-lines") return speakAsNpc(client, game.id, { name: actor, speech: text, action, client_key: key });

    if (tool === "calculate") return calculate(client, game.id, { code: text, reason, client_key: key });

    return rollAsGm(client, game.id, { actor, basis: "", formula: text, reason, secret, target: target.trim() ? Number(target) : null, comparator, client_key: key });
  }, { onDone: close });

  return (
    <Dialog
      open
      title={titles[tool]}
      onClose={close}
      footer={
        <Button variant="primary" disabled={!text.trim() || (tool !== "calculate" && !actor.trim())} loading={submit.isPending} onClick={() => { submit.mutate(); }}>
          提交
        </Button>
      }
    >
      {tool !== "calculate" && <Field label="署名"><TextInput value={actor} onChange={setActor} /></Field>}
      <Field
        label={tool === "calculate" ? "算式" : tool === "gm-rolls" ? "骰式" : "台词"}
        hint={tool === "calculate" ? "可用 docs['文档名']['属性'] 读取数值；改动要写 set_doc('文档名', '属性', 新值) 才会记下，新值写 None 则恢复原值。" : undefined}
      >
        <TextArea rows={3} value={text} onChange={setText} />
      </Field>
      {tool === "npc-lines" ? (
        <Field label="动作"><TextInput value={action} onChange={setAction} /></Field>
      ) : (
        <Field
          label={tool === "gm-rolls" ? "原因（可选）" : "原因"}
          hint={tool === "gm-rolls" && !secret ? "在场的人都能看到，只写要判定的事。" : undefined}
        >
          <TextInput value={reason} onChange={setReason} />
        </Field>
      )}
      {tool === "gm-rolls" && (
        <>
          <Field label="门槛（可选）"><TextInput type="number" value={target} onChange={setTarget} /></Field>
          {target && <Field label="成功条件"><Select value={comparator} onChange={setComparator} options={([">=", "<=", ">", "<"] as const).map((value) => ({ value, label: value }))} /></Field>}
          <Checkbox label="暗骰" checked={secret} onChange={setSecret} />
        </>
      )}
      {Boolean(submit.error) && <Banner tone="danger">{errorText(submit.error)}</Banner>}
    </Dialog>
  );
}

export function GmTools({ game }: { game: GameDetail }) {
  const [tool, setTool] = useState<Tool>();

  // SAFETY: Object.keys enumerates exactly the keys of the closed `titles` literal above, so every key is a Tool.
  return (
    <PanelSection title="桌上操作">
      <ActionRow>
        {(Object.keys(titles) as Tool[]).map((key) => (
          <Button key={key} size="sm" onClick={() => { setTool(key); }}>{titles[key]}</Button>
        ))}
      </ActionRow>
      {tool === "narration" ? (
        <ShowImageDialog game={game} close={() => { setTool(undefined); }} />
      ) : tool ? (
        <ToolDialog key={tool} game={game} tool={tool} close={() => { setTool(undefined); }} />
      ) : null}
    </PanelSection>
  );
}
