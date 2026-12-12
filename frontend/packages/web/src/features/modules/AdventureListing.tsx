import type { ImageView } from "@fireside/api-client";
import { ModuleCard, type ModuleCardProps } from "@fireside/play-ui";
import { toModuleCardCoverImage } from "@/entities/media";

type Props = Pick<ModuleCardProps, "kicker" | "badge" | "actions" | "note"> & {
  title: string;
  description: string;
  cover: ImageView | null;
  id: string;
};

export function AdventureListing({ title, description, cover, id, ...props }: Props) {
  return <ModuleCard {...props} title={title} coverTitle={title} coverSeed={id}
    coverImage={toModuleCardCoverImage(cover, title)} description={description || undefined} />;
}
