import { Select } from "./Select";

export interface DepthView {
  depth: number;
  actNo: number;
  onlyA: string[];
  onlyB: string[];
  shared: string[];
  difference: number;
  pendingSide: "a" | "b" | null; // 哪一边还没推到这一幕
}

export interface ComparisonView {
  forkActNo: number;
  nameA: string;
  nameB: string;
  depths: DepthView[];
  finalOnlyA: string[];
  finalOnlyB: string[];
  fates: { character: string; onlyA: string[]; onlyB: string[] }[];
  usage?: string;
}

export interface ComparisonPanelProps {
  others: { id: string; name: string }[];
  otherId: string;
  onOtherChange: (id: string) => void;
  onCompare: () => void;
  busy: boolean;
  result: ComparisonView | null;
}

function Items({ items }: { items: string[] }) {
  if (items.length === 0) return <span className="dim">（无）</span>;
  return (
    <ul>
      {items.map((x, i) => (
        <li key={i}>{x}</li>
      ))}
    </ul>
  );
}

/** 对照（PRD §8.5 / §9.1）：两条线各推几幕后横着比。呈现"第 N 幕差异项 X"这样的观测，不下结论。 */
export function ComparisonPanel({ others, otherId, onOtherChange, onCompare, busy, result }: ComparisonPanelProps) {
  if (others.length === 0) {
    return <p className="dim">只有一条线。从某一幕开一条平行线，各推几幕后再来对照。</p>;
  }
  return (
    <div className="comparison-panel">
      <div className="compare-controls">
        <span>和</span>
        <Select
          value={otherId}
          options={others.map((o) => ({ value: o.id, label: o.name }))}
          onChange={onOtherChange}
        />
        <button onClick={onCompare} disabled={busy || !otherId}>
          {busy ? "对照中……" : "对照"}
        </button>
      </div>
      <p className="dim">判断两边说的是不是同一件事要调用模型；比过的幕会记住，不会重复花钱。</p>
      {result && (
        <>
          <p>
            {result.forkActNo === 0 ? "两条线从头就分开了。" : `两条线在第 ${result.forkActNo} 幕之后分开。`}
            {result.usage && <span className="dim"> {result.usage}</span>}
          </p>
          <h3>分岔之后每一幕</h3>
          {result.depths.length === 0 && <p className="dim">分岔之后两边都还没有定稿的幕。</p>}
          {result.depths.map((d) => (
            <details key={d.depth} className="depth">
              <summary>
                第 {d.actNo} 幕：
                {d.pendingSide
                  ? `「${d.pendingSide === "a" ? result.nameA : result.nameB}」还没推到这一幕`
                  : `差异项 ${d.difference}`}
                {!d.pendingSide && d.shared.length > 0 && (
                  <span className="dim">（{d.shared.length} 件两边都发生了）</span>
                )}
              </summary>
              <div className="depth-body">
                <div>
                  <b>只在「{result.nameA}」</b>
                  <Items items={d.onlyA} />
                </div>
                <div>
                  <b>只在「{result.nameB}」</b>
                  <Items items={d.onlyB} />
                </div>
                {d.shared.length > 0 && (
                  <div>
                    <b>两边都有</b>
                    <Items items={d.shared} />
                  </div>
                )}
              </div>
            </details>
          ))}
          <h3>最新一幕时仍成立的设定</h3>
          <div className="depth-body">
            <div>
              <b>只在「{result.nameA}」</b>
              <Items items={result.finalOnlyA} />
            </div>
            <div>
              <b>只在「{result.nameB}」</b>
              <Items items={result.finalOnlyB} />
            </div>
          </div>
          {result.fates.length > 0 && (
            <>
              <h3>人物的不同结局</h3>
              {result.fates.map((f) => (
                <div key={f.character} className="fate">
                  <b>{f.character}</b>
                  <div className="depth-body">
                    <div>
                      <span className="dim">「{result.nameA}」</span>
                      <Items items={f.onlyA} />
                    </div>
                    <div>
                      <span className="dim">「{result.nameB}」</span>
                      <Items items={f.onlyB} />
                    </div>
                  </div>
                </div>
              ))}
            </>
          )}
        </>
      )}
    </div>
  );
}
