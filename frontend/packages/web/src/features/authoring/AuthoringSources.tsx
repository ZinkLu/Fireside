import authoringStyles from "./authoring.module.css";
import { Collapsible, ExternalLink } from "@fireside/ui";
import { Link, useLocation } from "react-router";
import { modulePath, worldEditorPath } from "@/entities/navigation";
import { useAuthoringDismiss, useAuthoringWorkspace } from "./context";
import {
  safeCitationUrl,
} from "./model";
import type { AuthoringCitation } from "./types";

export function AuthoringSources({ citations, worldId, moduleId }: { citations: AuthoringCitation[]; worldId: string | null; moduleId?: string | null }) {
  const dismiss = useAuthoringDismiss();
  const { context } = useAuthoringWorkspace();
  const { pathname } = useLocation();

  if (!citations.length) return null;

  const entryPath = (id: string) => {
    const query = new URLSearchParams({ doc: id }).toString();

    if (moduleId) return modulePath(moduleId, query);

    if (context?.scope === "rule" && context.worldId === worldId) return `${pathname}?${query}`;

    return worldEditorPath(worldId ?? "", query);
  };

  return <Collapsible className={authoringStyles["authoring-reference"]} triggerClassName={authoringStyles["authoring-reference-toggle"]} summary={`参考资料（${String(citations.length)}）`}><ul className={authoringStyles["authoring-sources"]}>{citations.map((source, index) => {
    const url = safeCitationUrl(source.url);

    return <li key={`${source.kind}-${source.id}-${String(index)}`}>
      {url ? <ExternalLink href={url}>{source.label}</ExternalLink> : source.kind === "entity" ? <Link onClick={dismiss} to={entryPath(source.id)}>{source.label}</Link> : <span>{source.label}</span>}
      {source.excerpt ? <blockquote>{source.excerpt}</blockquote> : null}
    </li>;
  })}</ul></Collapsible>;
}
