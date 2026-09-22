const ATTAINMENT_LABEL: Record<string, string> = {
  achieved: "达成",
  partial: "部分达成",
  missed: "未达成",
};

export interface SummaryCandidate {
  id: string;
  statement: string;
  accepted: boolean;
}

export interface ActSummaryView {
  actNo: number;
  attainment: string;
  deviations: string[];
  candidates: SummaryCandidate[];
}

export interface SummaryPanelProps {
  summary: ActSummaryView | null;
  onAcceptCandidate?: (candidateId: string) => void;
}

/** 幕总结三栏（PRD §8.4 / §17.2）：偏离项是重点，不是附注。 */
export function SummaryPanel({ summary, onAcceptCandidate }: SummaryPanelProps) {
  if (!summary) {
    return (
      <div className="summary-panel">
        <p className="dim">推完一幕后，这里显示达成度、偏离项与设定候选。</p>
      </div>
    );
  }
  return (
    <div className="summary-panel">
      <p className="dim">
        第 {summary.actNo} 幕 · 达成度：{ATTAINMENT_LABEL[summary.attainment] ?? summary.attainment}
      </p>
      <h3>偏离项</h3>
      <ul>
        {summary.deviations.length === 0 && <li className="dim">（无）</li>}
        {summary.deviations.map((d, i) => (
          <li key={i}>{d}</li>
        ))}
      </ul>
      <h3>设定候选</h3>
      <ul>
        {summary.candidates.length === 0 && <li className="dim">（无）</li>}
        {summary.candidates.map((c) => (
          <li key={c.id}>
            {c.statement}
            {c.accepted ? (
              <span className="dim">（已收）</span>
            ) : (
              onAcceptCandidate && (
                <button className="minor" onClick={() => onAcceptCandidate(c.id)}>
                  收进设定
                </button>
              )
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
