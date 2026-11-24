import { SurfaceTray } from "@fireside/ui";
import { Link } from "react-router";
import { usePlayLibrary } from "../entities/play";
import { useWorlds } from "../entities/world";
import { APP_MODULES } from "../shared/modules";
import { CurrentGame, OpeningPoster, DeskLibrary } from "../widgets/HearthDesk";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import "../shared/library.css";

import {GameRow, SampleCard} from "../widgets/GameCards";

export function HomePage() {
  const library = usePlayLibrary();
  const worlds = useWorlds();
  return <main className="desk-page">
    <QueryState q={library}>{data => {
      const active = data.games.filter(g => g.status === "active");
      const current = active.at(0);
      const others = current ? data.games.filter(g => g.id !== current.id) : data.games;
      const availableSamples = data.samples.filter(s => !s.module_version_id);
      return <>
        <header className="desk-heading"><div><h1>{APP_MODULES.home.label}</h1><span>{active.length} 局进行中</span></div>
          <Link className="fs-btn" to={APP_MODULES.play.to}><Icon name="plus" size={16} />开一局</Link></header>
        {current ? <CurrentGame summary={current} module={data.modules.find(m => m.id === current.module_id)} /> : <OpeningPoster library={data} />}
        {others.length > 0 && <section className="home-section"><div className="section-heading"><h2>其他对局</h2></div>
          <SurfaceTray density="compact"><ul className="game-rows">{others.map((g, i) => <GameRow key={g.id} game={g} index={i} />)}</ul></SurfaceTray></section>}
        <DeskLibrary worlds={worlds.data ?? []} modules={data.modules} />
        {availableSamples.length > 0 && <section className="home-section"><div className="section-heading"><h2>示例模组</h2></div>
          <div className="module-grid">{availableSamples.map((s, i) => <SampleCard key={s.name} sample={s} index={i} />)}</div></section>}
      </>;
    }}</QueryState>
  </main>;
}
