export interface IdleItem {
  id: string;
  statement: string;
  bornActNo: number; // 0 = 幕外写下
  lastReferencedActNo: number | null;
  idleActs: number;
}

export interface OocItem {
  actNo: number;
  speaker: string;
  content: string;
}

export interface DiagnosisPanelProps {
  tipActNo: number;
  dead: IdleItem[];
  dangling: IdleItem[];
  ooc: OocItem[];
  trpg: boolean;
}

const born = (n: number) => (n === 0 ? "幕外写下" : `第 ${n} 幕出现`);

/** 诊断（PRD §9）：全是观测，不是判决（P1）。"悬置 26 幕"是事实，"这个设定写得不好"是判断——只给前者。 */
export function DiagnosisPanel({ tipActNo, dead, dangling, ooc, trpg }: DiagnosisPanelProps) {
  if (tipActNo === 0) {
    return <p className="dim">这条线还没有定稿的幕。定稿几幕之后，这里会显示哪些设定一直没被用到。</p>;
  }
  return (
    <div className="diagnosis-panel">
      <p className="dim">截至第 {tipActNo} 幕（只看已定稿的幕）。</p>
      <h3>从未产生后果的世界设定</h3>
      <ul>
        {dead.length === 0 && <li className="dim">（无）</li>}
        {dead.map((x) => (
          <li key={x.id}>
            <div>{x.statement}</div>
            <div className="dim">
              {born(x.bornActNo)}，此后 {x.idleActs} 幕里没有被用到过
            </div>
          </li>
        ))}
      </ul>
      <h3>埋下之后再没被用到</h3>
      <ul>
        {dangling.length === 0 && <li className="dim">（无）</li>}
        {dangling.map((x) => (
          <li key={x.id}>
            <div>{x.statement}</div>
            <div className="dim">
              {x.lastReferencedActNo ? `上次用到是第 ${x.lastReferencedActNo} 幕` : born(x.bornActNo)}，已隔 {x.idleActs}{" "}
              幕
            </div>
          </li>
        ))}
      </ul>
      {trpg && (
        <>
          <h3>桌外</h3>
          <ul>
            {ooc.length === 0 && <li className="dim">（玩家们还没有跳出角色说过话）</li>}
            {ooc.map((x, i) => (
              <li key={i}>
                <div>「{x.content}」</div>
                <div className="dim">
                  第 {x.actNo} 幕 · {x.speaker}的玩家
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
