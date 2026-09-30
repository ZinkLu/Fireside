const ATTAINMENT_LABEL: Record<string, string> = {
  achieved: "达成",
  partial: "部分达成",
  missed: "未达成",
};

export interface SummaryCandidate {
  id: string;
  statement: string;
  accepted: boolean;
  dismissed: boolean;
  conflictWith?: string; // 与之矛盾的既有设定
}

export interface SummaryTermination {
  id: string;
  statement: string; // 不再成立的那条设定
  reason: string;
  accepted: boolean;
  dismissed: boolean;
}

export interface ActSummaryView {
  actNo: number;
  attainment: string;
  deviations: string[];
  candidates: SummaryCandidate[];
  terminations: SummaryTermination[];
  trpg: boolean;
}

export interface SummaryPanelProps {
  summary: ActSummaryView | null;
  onAccept?: (candidateId: string) => void;
  onDismiss?: (itemId: string) => void;
  onAcceptTermination?: (terminationId: string) => void;
}

/** 幕总结三栏（PRD §8.4 / §17.2）：偏离项是重点，不是附注。冲突与终止是与"选分支"同量级的小决策（§9.3）。 */
export function SummaryPanel({ summary, onAccept, onDismiss, onAcceptTermination }: SummaryPanelProps) {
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
      <h3>{summary.trpg ? "偏离项（测试信号）" : "偏离项"}</h3>
      <ul className="deviations">
        {summary.deviations.length === 0 && <li className="dim">（无）</li>}
        {summary.deviations.map((d, i) => (
          <li key={i}>{d}</li>
        ))}
      </ul>
      <h3>设定候选</h3>
      <ul>
        {summary.candidates.length === 0 && <li className="dim">（无）</li>}
        {summary.candidates.map((c) => (
          <li key={c.id} className={c.dismissed ? "muted" : ""}>
            <div>{c.statement}</div>
            {c.conflictWith && !c.accepted && !c.dismissed && (
              <div className="conflict">与既有设定「{c.conflictWith}」矛盾。哪个作数？</div>
            )}
            <div className="candidate-actions">
              {c.accepted ? (
                <span className="dim">（已收）</span>
              ) : c.dismissed ? (
                <>
                  <span className="dim">（没收）</span>
                  {onAccept && (
                    <button className="minor" onClick={() => onAccept(c.id)}>
                      还是收下
                    </button>
                  )}
                </>
              ) : (
                <>
                  {onAccept && (
                    <button className="minor" onClick={() => onAccept(c.id)}>
                      {c.conflictWith ? "新的作数" : "收进设定"}
                    </button>
                  )}
                  {onDismiss && (
                    <button className="minor" onClick={() => onDismiss(c.id)}>
                      {c.conflictWith ? "旧的作数" : "不收"}
                    </button>
                  )}
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
      {summary.terminations.length > 0 && (
        <>
          <h3>不再成立</h3>
          <ul>
            {summary.terminations.map((t) => (
              <li key={t.id} className={t.dismissed ? "muted" : ""}>
                <div>「{t.statement}」</div>
                {t.reason && <div className="dim">{t.reason}</div>}
                <div className="candidate-actions">
                  {t.accepted ? (
                    <span className="dim">（已记下：这条线上从此不再成立）</span>
                  ) : t.dismissed ? (
                    <span className="dim">（仍然成立）</span>
                  ) : (
                    <>
                      {onAcceptTermination && (
                        <button className="minor" onClick={() => onAcceptTermination(t.id)}>
                          确实不再成立
                        </button>
                      )}
                      {onDismiss && (
                        <button className="minor" onClick={() => onDismiss(t.id)}>
                          仍然成立
                        </button>
                      )}
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
