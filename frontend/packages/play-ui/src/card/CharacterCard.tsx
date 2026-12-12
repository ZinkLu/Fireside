import {
  Component,
  createContext,
  createElement,
  useContext,
  useMemo,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { isNumber, isString, isJsonValue, seatRoleLabels, type JsonValue } from "@fireside/domain";
import { CharacterSheet, SheetFields, SheetValue, type SheetProps, type SheetSeat } from "./CharacterSheet";
import { documentLabel } from "./documentLabels";
import { parseCard, type CardNode } from "./parse";
import { resolveAssets } from "./style";

interface CardProps extends SheetProps {
  xml?: string;
  assets?: Readonly<Record<string, string>>;
  faceUrl?: string;
  fullUrl?: string;
}

function bindings(seat: SheetSeat, root: CardNode) {
  const values = new Map<string, JsonValue>();
  const names = new Map<string, string>();

  for (const { key, value } of seat.state) {
    if (isJsonValue(value)) values.set(key, value);
    names.set(key.trim().toLowerCase(), key);
  }

  for (const [alias, key] of Object.entries(seat.state_aliases ?? {})) {
    if (!names.has(alias.toLowerCase())) names.set(alias.toLowerCase(), key);
  }

  const resolve = (key: string) => (values.has(key) ? key : (names.get(key.trim().toLowerCase()) ?? key));

  const builtins = new Map([
    ["$name", seat.name],
    ["$role", seatRoleLabels[seat.role]],
    ["$summary", seat.summary],
    ["$body", seat.body_markdown],
  ]);

  const consumed = new Set<string>();

  function collect({ attrs, tag, children }: CardNode) {
    if (tag === "field") {
      if (attrs.key && !builtins.has(attrs.key)) consumed.add(resolve(attrs.key));

      if (attrs.max) consumed.add(resolve(attrs.max));
    }

    if (tag === "group")
      for (const field of seat.state_fields ?? []) {
        if (field.group === attrs.name) consumed.add(field.key);
      }

    children.forEach(collect);
  }

  collect(root);

  return {
    remaining: seat.state.filter((item) => !consumed.has(item.key)),
    get: (key: string) => builtins.get(key) ?? values.get(resolve(key)),
  };
}

const Context = createContext<(CardProps & ReturnType<typeof bindings>) | null>(null);

function useCard() {
  const card = useContext(Context);

  if (!card) throw new Error("Missing character card");

  return card;
}

interface NodeProps {
  node: CardNode;
  style: CSSProperties;
  children?: ReactNode;
}

function Root({ node, style, children }: NodeProps) {
  const { seat } = useCard();

  return (
    <section
      aria-label={seat.name + "的人物文档"}
      className="fs-card"
      data-testid="character-card"
      data-tone={node.attrs.tone ?? "dark"}
      style={{ ...style, overflow: "hidden", contain: "layout style" }}
    >
      {children}
    </section>
  );
}

function Stack({ node: { attrs: a }, style, children }: NodeProps) {
  return (
    <div
      className="fs-card__stack"
      style={{
        flexDirection: a.dir === "row" ? "row" : "column",
        flexWrap: a.wrap === "true" ? "wrap" : "nowrap",
        alignItems: a.align,
        justifyContent: a.justify,
        gap: a.gap ? parseFloat(a.gap) : undefined,
        ...style,
      }}
    >
      {children}
    </div>
  );
}

function Grid({ node: { attrs: a }, style, children }: NodeProps) {
  return (
    <div
      className="fs-card__grid"
      data-cols={a.cols ?? "auto"}
      style={{ gap: a.gap ? parseFloat(a.gap) : undefined, ...style }}
    >
      {children}
    </div>
  );
}

function Frame({ node, style, children }: NodeProps) {
  return (
    <div
      data-testid="card-frame"
      className="fs-card__frame"
      style={{ aspectRatio: (node.attrs.ratio ?? "3:1").replace(":", "/"), ...style }}
    >
      {children}
    </div>
  );
}

function Section({ node: { attrs: a }, style, children }: NodeProps) {
  const [open, setOpen] = useState(a.default_open !== "false");

  if (a.collapsible === "true")
    return (
      <details
        style={style}
        open={open}
        onToggle={(event) => {
          setOpen(event.currentTarget.open);
        }}
      >
        <summary>{a.title ?? "详情"}</summary>
        {children}
      </details>
    );

  return (
    <section style={style}>
      {a.title ? <strong>{a.title}</strong> : null}
      {children}
    </section>
  );
}

function Avatar({ node, style }: NodeProps) {
  const { faceUrl, fullUrl, seat, avatar } = useCard();
  const [broken, setBroken] = useState("");
  const url = node.attrs.fit === "full" ? fullUrl : faceUrl;

  return (
    <div
      data-testid="card-avatar"
      className="fs-card__avatar"
      data-crop={node.attrs.shape ?? "rounded"}
      data-fit={node.attrs.fit}
      style={style}
    >
      {url && url !== broken ? (
        <img
          src={url}
          alt={seat.name}
          onError={() => {
            setBroken(url);
          }}
        />
      ) : (
        (avatar ?? seat.name.slice(0, 1))
      )}
    </div>
  );
}

function Field({ node: { attrs: a }, style }: NodeProps) {
  const { get, markdown } = useCard();

  if (!a.key) return null;
  const value = get(a.key) ?? a.fallback;

  if (value === undefined) return null;
  const label = a.label ?? (a.key.startsWith("$") ? "" : documentLabel(a.key));
  const maximum = a.max ? (get(a.max) ?? Number(a.max)) : undefined;
  const bar = a.as === "bar" && isNumber(value) && isNumber(maximum) && Number.isFinite(maximum) && maximum > 0;

  return (
    <div className="fs-card__field" data-as={a.as} data-field={a.key} style={style}>
      {label ? <span className="fs-card__label">{label}</span> : null}
      {bar ? (
        <>
          <strong>
            {value} / {maximum}
          </strong>
          <div
            className="fs-card__track"
            role="meter"
            aria-label={label}
            aria-valuemin={0}
            aria-valuemax={maximum}
            aria-valuenow={Math.max(0, Math.min(value, maximum))}
            style={{ backgroundColor: a.track }}
          >
            <div
              style={{
                width: String(Math.min(100, Math.max(0, (100 * value) / maximum))) + "%",
                backgroundColor: a.fill,
              }}
            />
          </div>
        </>
      ) : a.as === "markdown" && isString(value) && markdown ? (
        markdown(value)
      ) : (
        <div className="fs-card__value">
          <SheetValue value={a.as === "list" && !Array.isArray(value) ? [value] : value} />
        </div>
      )}
    </div>
  );
}

function Fields({ node, style }: NodeProps) {
  const { seat, remaining } = useCard();
  const a = node.attrs;
  const group = node.tag === "group";

  const items = group
    ? seat.state.filter((item) => seat.state_fields?.some((field) => field.key === item.key && field.group === a.name))
    : remaining;

  if (!items.length) return null;
  const title = a.title ?? (group ? documentLabel(a.name ?? "") : "其他状态");

  return (
    <section style={style} data-fields={group ? a.name : "remaining"}>
      {title ? <strong className="fs-card__label">{title}</strong> : null}
      <SheetFields items={items} fields={seat.state_fields} cols={a.layout === "grid" ? (a.cols ?? "2") : undefined} />
    </section>
  );
}

function Text({ node, style }: NodeProps) {
  return <div style={style}>{node.text}</div>;
}

type Catalog = Record<string, (props: NodeProps) => ReactNode>;

const CATALOG = new Map(
  Object.entries({
    character_card: Root,
    stack: Stack,
    grid: Grid,
    frame: Frame,
    section: Section,
    avatar: Avatar,
    field: Field,
    group: Fields,
    remaining_fields: Fields,
    text: Text,
  } satisfies Catalog),
);

function Element({ node, anchored }: { node: CardNode; anchored: boolean }) {
  const { assets } = useCard();
  const style: CSSProperties = resolveAssets(node.style, assets ?? {});
  const a = node.attrs;

  if (anchored)
    Object.assign(style, { position: "absolute", left: a.x ?? "0%", top: a.y ?? "0%", width: a.w, height: a.h });

  const component = CATALOG.get(node.tag);

  if (!component) throw new Error("Unknown card element");

  return createElement(
    component,
    { node, style },
    node.children.map((child, index) => <Element key={index} node={child} anchored={node.tag === "frame"} />),
  );
}

class CardBoundary extends Component<{ children: ReactNode; fallback: ReactNode }> {
  override state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  override render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

function CustomCard({ props, fallback }: { props: CardProps; fallback: ReactNode }) {
  const xml = props.xml;
  const root = useMemo(() => (xml ? parseCard(xml) : null), [xml]);

  if (!root) return fallback;

  return (
    <Context.Provider value={{ ...props, ...bindings(props.seat, root) }}>
      <div className="fs-card-host">
        <Element node={root} anchored={false} />
      </div>
    </Context.Provider>
  );
}

export function CharacterCard(props: CardProps) {
  const native = <CharacterSheet {...props} />;

  return props.xml ? (
    <CardBoundary key={props.xml} fallback={native}>
      <CustomCard props={props} fallback={native} />
    </CardBoundary>
  ) : (
    native
  );
}
