import { fieldSplitMode } from "./proposalFields";
import authoringStyles from "./authoring.module.css";
import { Button } from "@fireside/ui";
import { useState } from "react";
import { AuthoringContent } from "./AuthoringContent";
import {
  buildTwoWayDiff,
  type DiffSplitMode,
  type InlineDiffSpan,
  type PaneDiffSpan,
} from "./textDiff";

export function DiffSpans({ spans }: { spans: readonly (InlineDiffSpan | PaneDiffSpan)[] }) {
  return spans.map((span, index) => {
    if (span.kind === "removed") return <del key={index} data-testid="authoring-del" className={authoringStyles["authoring-del"]}>{span.text}</del>;

    if (span.kind === "added") return <ins key={index} data-testid="authoring-ins" className={authoringStyles["authoring-ins"]}>{span.text}</ins>;

    return <span key={index}>{span.text}</span>;
  });
}

export function CollapsedUnchanged({ paragraphs, mode }: { paragraphs: readonly string[]; mode: DiffSplitMode }) {
  const [open, setOpen] = useState(false);
  const unit = mode === "lines" ? "行" : "段";

  return <div className={`${authoringStyles["authoring-fold"]}${open ? " is-open" : ""}`}>
    <Button variant="ghost" size="sm" className={authoringStyles["authoring-fold-toggle"]} aria-expanded={open} onClick={() => { setOpen((prev) => !prev); }}>
      {open ? `收起 ${String(paragraphs.length)} ${unit}未改动内容` : `展开 ${String(paragraphs.length)} ${unit}未改动内容`}
    </Button>
    {open ? <div className={`${authoringStyles["authoring-fold-body"]}${mode === "lines" ? " is-lines" : ""}`}>
      {paragraphs.map((text, index) => <p key={index}>{text}</p>)}
    </div> : null}
  </div>;
}

export function TwoWayFieldComparison({
  fieldKey,
  before,
  after,
}: {
  fieldKey: string;
  before: string;
  after: string;
}) {
  const mode = fieldSplitMode(fieldKey);

  if (!before && after) {
    return fieldKey === "body_markdown"
      ? <div className={authoringStyles["authoring-paper-prose"]}><AuthoringContent content={after} /></div>
      : <p className={`${authoringStyles["authoring-paper-value"]}${mode === "lines" ? " is-lines" : ""}`}>{after}</p>;
  }

  if (before && !after) {
    return <p className={`${authoringStyles["authoring-diff-paragraph"]} is-removed${mode === "lines" ? " is-lines" : ""}`}>
      <del data-testid="authoring-del" className={authoringStyles["authoring-del"]}>{before}</del>
    </p>;
  }

  const items = buildTwoWayDiff(before, after, mode);

  return <div className={`${authoringStyles["authoring-diff-flow"]}${mode === "lines" ? " is-lines" : ""}`}>
    {items.map((item, idx) => {
      if (item.kind === "collapsed") return <CollapsedUnchanged key={idx} paragraphs={item.paragraphs} mode={mode} />;

      if (item.kind === "added") {
        return <p key={idx} className={`${authoringStyles["authoring-diff-paragraph"]} is-added`}><ins data-testid="authoring-ins" className={authoringStyles["authoring-ins"]}>{item.after}</ins></p>;
      }

      if (item.kind === "removed") {
        return <p key={idx} className={`${authoringStyles["authoring-diff-paragraph"]} is-removed`}><del data-testid="authoring-del" className={authoringStyles["authoring-del"]}>{item.before}</del></p>;
      }

      return <p key={idx} className={`${authoringStyles["authoring-diff-paragraph"]} is-modified`}><DiffSpans spans={item.spans} /></p>;
    })}
  </div>;
}
