import { NodeViewWrapper, type NodeViewProps } from "@tiptap/react";
import { isString } from "@fireside/domain";
import { formatBodyImageBlock, parseBodyImageBlock } from "@fireside/domain/bodyImages";
import { useContext, useState } from "react";
import { DocumentImageContext } from "./documentImages";

/** Custom node view for `sourceBlock`: renders standalone asset images as figures, keeps everything else raw. */
export function SourceBlockView({ node, editor, updateAttributes, deleteNode, selected }: NodeViewProps) {
  const resolveImage = useContext(DocumentImageContext);
  const rawMarkdown: unknown = node.attrs.markdown;
  const markdown = isString(rawMarkdown) ? rawMarkdown : "";
  const parsed = parseBodyImageBlock(markdown);
  const [failedSrc, setFailedSrc] = useState<string | null>(null);

  if (!parsed) {
    return (
      <NodeViewWrapper as="pre" data-source-document="" className="fs-document-imported">
        {markdown}
      </NodeViewWrapper>
    );
  }

  const asset = resolveImage ? (resolveImage(parsed.assetId) ?? null) : null;
  const broken = !asset || failedSrc === asset.src;
  const editable = editor.isEditable;

  return (
    <NodeViewWrapper
      as="figure"
      data-testid="document-image" className={`fs-doc-image${selected ? " is-selected" : ""}`}
      data-asset-id={parsed.assetId}
      contentEditable={false}
    >
      {!broken ? (
        <div className="fs-doc-image__frame">
          <img
            src={asset.src}
            srcSet={asset.srcSet}
            sizes="(max-width: 760px) 100vw, 720px"
            alt={parsed.alt}
            width={asset.width}
            height={asset.height}
            loading="lazy"
            decoding="async"
            onError={() => { setFailedSrc(asset.src); }}
          />
        </div>
      ) : (
        <div className="fs-doc-image__missing" role="img" aria-label={parsed.alt || "图片暂时无法显示"}>
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
            <rect x="3" y="4" width="18" height="16" rx="2" />
            <circle cx="8.5" cy="9.5" r="1.5" />
            <path d="M21 16l-5-5-4 4-2-2-5 5" />
          </svg>
          <span>图片暂时无法显示</span>
        </div>
      )}
      {editable ? (
        <figcaption className="fs-doc-image__caption is-editable">
          <input
            type="text"
            className="fs-doc-image__alt"
            aria-label="图片说明"
            placeholder="添加图片说明…"
            value={parsed.alt}
            onChange={(event) => {
              updateAttributes({ markdown: formatBodyImageBlock(event.target.value, parsed.assetId) });
            }}
          />
          <button
            type="button"
            className="fs-doc-image__remove"
            aria-label="移除图片"
            title="移除图片"
            onClick={() => { deleteNode(); }}
          >
            移除
          </button>
        </figcaption>
      ) : parsed.alt.trim() ? (
        <figcaption className="fs-doc-image__caption">{parsed.alt}</figcaption>
      ) : null}
    </NodeViewWrapper>
  );
}
