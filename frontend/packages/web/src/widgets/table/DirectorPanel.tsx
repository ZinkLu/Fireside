import { requestDirector } from "@/entities/play";
import type { GameDetail } from "@fireside/api-client";
import {
  Banner,
  Button,
  Dialog,
  EmptyState,
  Field,
  PanelSection,
  TextArea,
} from "@fireside/ui";
import { useState } from "react";
import { errorText } from "@/shared/i18n/errors";
import { useGameAction } from "./api";
import { StateList } from "./CardPanel";
import { MarkdownText } from "./KnowledgePanel";

export function DirectorRequestDialog({ game, onClose }: { game: GameDetail; onClose: () => void }) {
  const [key] = useState(() => crypto.randomUUID());
  const [instruction, setInstruction] = useState("");

  const ask = useGameAction<undefined>(game.id, (client) => requestDirector(client, game.id, { instruction: instruction.trim(), client_key: key }), {
    onDone: onClose,
    successText: "幕后开始准备了",
  });

  return (
    <Dialog open onClose={onClose} title="请幕后准备" footer={<Button variant="primary" disabled={!instruction.trim()} loading={ask.isPending} onClick={() => { ask.mutate(undefined); }}>交给幕后</Button>}>
      <Field label="要准备什么" hint="幕后读完资料后更新简报，只给你参考，不会改动牌桌。">
        <TextArea autoFocus value={instruction} onChange={setInstruction} rows={4} maxLength={2000} placeholder="例如：玩家绕开了码头，替我铺好去磨坊的路" />
      </Field>
      {ask.error ? <Banner tone="danger">{errorText(ask.error)}</Banner> : null}
    </Dialog>
  );
}

/** The shared World Interpreter persona (Narrator and Director), chosen in the lobby and fixed once the game opens. */
export function GmPersonaSection({ game }: { game: GameDetail }) {
  const persona = game.gm_persona?.trim() ?? "";

  return (
    <PanelSection title="主持风格" meta="开局时定下">
      {persona ? (
        <div className="fs-note-card"><MarkdownText text={persona} /></div>
      ) : (
        <p className="fs-field__hint">沿用默认的主持风格。</p>
      )}
    </PanelSection>
  );
}

/** The backstage brief: written only by the Director, read here; a human GM may ask it to prepare. */
export function DirectorBriefSection({ game, onAsk }: { game: GameDetail; onAsk?: () => void }) {
  const brief = game.gm?.director_brief.trim() ?? "";

  return (
    <PanelSection
      title="幕后简报"
      meta={game.working_phase === "preparing" ? "正在更新…" : undefined}
      actions={onAsk ? <Button variant="ghost" size="sm" onClick={onAsk}>请幕后准备</Button> : undefined}
    >
      {brief ? (
        <div className="fs-note-card"><MarkdownText text={brief} /></div>
      ) : (
        <EmptyState tone="quiet" icon="quill" title="幕后还在读模组，简报稍后送到。" />
      )}
    </PanelSection>
  );
}

/** The live attributes of the unseated documents that changed at this table. */
export function TableStates({ game }: { game: GameDetail }) {
  const documents = game.gm?.documents ?? [];

  if (!documents.length) return <StateList items={[]} />;

  return (
    <div className="fs-panel-stack">
      {documents.map((doc) => (
        <div key={doc.doc_key} className="fs-sheet__section">
          <h4>{doc.name}</h4>
          <StateList items={doc.state} />
        </div>
      ))}
    </div>
  );
}
