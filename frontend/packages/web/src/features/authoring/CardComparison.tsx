import { CharacterSheet, CharacterCard, type SheetSeat } from "@fireside/play-ui";
import { useEntity, useDocumentDirectory } from "@/entities/documents";
import { useModule } from "@/entities/modules";
import { useWorld } from "@/entities/worlds";
import { useMediaImages, mediaImageUrl } from "@/entities/media";
import type { AuthoringProposal, AuthoringOperation } from "./types";

export function CardComparison({
  proposal,
  operation,
}: {
  proposal: AuthoringProposal;
  operation: AuthoringOperation;
}) {
  const directory = useDocumentDirectory(proposal.world_id);
  const character = directory.data?.find((doc) => doc.doc_type === "character");
  const { data } = useEntity(character?.id ?? null);
  const module = useModule(proposal.module_id ?? "");
  const world = useWorld(proposal.module_id ? undefined : proposal.world_id);
  const schema = module.data?.rule_schema ?? world.data?.rule_schema;
  const properties = schema?.doc_types.find((type) => type.key === "character")?.properties ?? [];
  const before = operation.before;
  const bindings = before?.meta?.assets ?? {};
  const proposed = operation.meta?.assets ?? bindings;

  const images = useMediaImages([
    ...Object.values(bindings),
    ...Object.values(proposed),
    ...(data?.avatar_ref ? [data.avatar_ref] : []),
  ]);

  const portrait = data?.avatar_ref ? images.get(data.avatar_ref) : null;

  const urls = (refs: Record<string, string>) =>
    Object.fromEntries(
      Object.entries(refs).flatMap(([alias, id]) => {
        const image = images.get(id);

        return image ? [[alias, mediaImageUrl(image.key, "medium")]] : [];
      }),
    );

  const state = Object.entries(data?.attributes ?? {}).map(([key, value]) => ({ key, value }));

  const seat: SheetSeat = {
    name: data?.name ?? "示例人物",
    summary: data?.summary ?? "",
    role: data?.meta && "seat" in data.meta && data.meta.seat === "npc" ? "npc" : "player",
    body_markdown: data?.body_markdown ?? "",
    state,
    state_aliases: Object.fromEntries(
      state.flatMap(({ key }) => {
        const property = properties.find((p) => p.key === key || p.aliases.includes(key));

        return property ? [property.key, ...property.aliases].map((alias) => [alias, key]) : [];
      }),
    ),
    state_fields: state.flatMap(({ key }) => {
      const property = properties.find((p) => p.key === key || p.aliases.includes(key));

      return property ? [{ key, group: property.group, kind: property.kind }] : [];
    }),
  };

  const shared = {
    seat,
    faceUrl: portrait ? mediaImageUrl(portrait.key, portrait.face) : undefined,
    fullUrl: portrait ? mediaImageUrl(portrait.key, "medium") : undefined,
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(100%,220px),1fr))", gap: 12 }}>
      <div>
        <h4>变更前</h4>
        {before?.doc_type === "table_ui" ? (
          <CharacterCard {...shared} xml={before.body_markdown ?? undefined} assets={urls(bindings)} />
        ) : (
          <CharacterSheet {...shared} />
        )}
      </div>
      <div>
        <h4>变更后</h4>
        <CharacterCard
          {...shared}
          xml={operation.body_markdown ?? before?.body_markdown ?? undefined}
          assets={urls(proposed)}
        />
      </div>
    </div>
  );
}
