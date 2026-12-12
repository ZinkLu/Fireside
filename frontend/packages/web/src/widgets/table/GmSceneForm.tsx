import playStyles from "./play.module.css";
import { updateScene, useGameBook } from "@/entities/play";
import type { GameDetail } from "@fireside/api-client";
import {
  ActionRow,
  Banner,
  Button,
  Checkbox,
  Field,
  Select,
  TextInput,
} from "@fireside/ui";
import { useMemo, useState } from "react";
import { errorText } from "@/shared/i18n/errors";
import { useGameAction } from "./api";
import { activeBodyImageSelector, bookDocumentOptions, documentImageChoices } from "./tableVisuals";

interface SceneUpdateBody {
  title?: string;
  time?: string;
  members?: string[];
  place?: string | null;
  image?: string | null;
}

export function SceneForm({ game }: { game: GameDetail }) {
  const book = useGameBook(game, true);
  const [members, setMembers] = useState<string[] | null>(null);
  const [title, setTitle] = useState("");
  const [time, setTime] = useState("");
  const [place, setPlace] = useState<string>(game.scene_place ?? "");
  const [imageOverride, setImageOverride] = useState<string | null>(null);

  const placeOptions = useMemo(
    () => [{ value: "", label: "不指定地点" }, ...bookDocumentOptions(book.data)],
    [book.data],
  );

  const selectedEntry = useMemo(
    () => book.data?.entries.find((entry) => entry.id === place),
    [book.data, place],
  );

  const imageChoices = useMemo(() => {
    const choices = documentImageChoices(selectedEntry);

    if (!choices.length) return [];

    if (choices[0]?.value === "") return choices;

    return [{ value: "", label: "不指定配图", assetId: null }, ...choices];
  }, [selectedEntry]);

  const initialImageSelector = useMemo(
    () => (place === (game.scene_place ?? "") ? activeBodyImageSelector(selectedEntry, game.scene_image) : ""),
    [place, game.scene_place, game.scene_image, selectedEntry],
  );

  const imageSelector = imageOverride ?? initialImageSelector;
  const nextPlace = place || null;
  const placeChanged = nextPlace !== game.scene_place;
  const imageChanged = imageSelector !== initialImageSelector;

  const save = useGameAction<undefined>(game.id, (client) => {
    const body: SceneUpdateBody = {
      title: title.trim() || undefined,
      time: time.trim() || undefined,
      members: members ?? undefined,
    };

    if (placeChanged) body.place = nextPlace;

    if (imageChanged || (placeChanged && imageSelector)) body.image = imageSelector || null;

    return updateScene(client, game.id, body);
  }, {
    // The returned table is the new baseline: unsaved edits are gone and presence follows the seats again.
    onDone: () => {
      setMembers(null);
      setTitle("");
      setTime("");
      setImageOverride(null);
    },
  });

  const selected = members ?? game.seats.filter((seat) => seat.role !== "gm" && seat.on_scene).map((seat) => seat.id);

  return (
    <div data-testid="gm-scene-form" className={playStyles["gm-scene-form"]}>
      <div className={playStyles["gm-scene-members"]}>
        {game.seats.filter((seat) => seat.role !== "gm").map((seat) => (
          <Checkbox
            key={seat.id}
            label={seat.name}
            checked={selected.includes(seat.id)}
            onChange={(checked) => { setMembers(checked ? [...selected, seat.id] : selected.filter((id) => id !== seat.id)); }}
          />
        ))}
      </div>
      <Field label="场景名"><TextInput value={title} onChange={setTitle} maxLength={120} placeholder={game.scene_title} /></Field>
      <Field label="时间"><TextInput value={time} onChange={setTime} maxLength={120} placeholder={game.scene_time || undefined} /></Field>
      {placeOptions.length > 1 ? (
        <Field label="场景地点">
          <Select aria-label="场景地点" value={place} onChange={(next) => { setPlace(next); setImageOverride(""); }} options={placeOptions} />
        </Field>
      ) : null}
      {place && imageChoices.length > 1 ? (
        <Field label="场景配图（可选）">
          <Select
            aria-label="场景配图（可选）"
            value={imageSelector}
            onChange={setImageOverride}
            options={imageChoices.map(({ value, label }) => ({ value, label }))}
          />
        </Field>
      ) : null}
      <ActionRow align="end">
        <Button size="sm" loading={save.isPending} onClick={() => { save.mutate(undefined); }}>更新场景</Button>
      </ActionRow>
      {save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
    </div>
  );
}
