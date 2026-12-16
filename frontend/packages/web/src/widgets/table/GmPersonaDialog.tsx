import { Button, Dialog, Field, TextArea } from "@fireside/ui";
import { useState } from "react";

/** The server's length limit for the World Interpreter persona (`gm_persona`). */
const HOST_PERSONA_MAX_LENGTH = 4000;

const HOST_PERSONA_PLACEHOLDER = "例如：冷静克制，多用环境细节，少替玩家下结论";

/** Write the World Interpreter persona before a game exists; the caller keeps it until the game opens, which fixes it. */
export function GmPersonaDialog({ persona, onSave, onClose }: { persona: string; onSave: (next: string) => void; onClose: () => void }) {
  const [draft, setDraft] = useState(persona);

  return (
    <Dialog open title="主持风格" onClose={onClose} footer={<Button variant="primary" onClick={() => { onSave(draft.trim()); }}>确定</Button>}>
      <Field label="风格说明" hint="旁白和幕后共用这段说明；留空则沿用默认风格。开局后这一局就一直用它，不能再改。">
        <TextArea autoFocus value={draft} onChange={setDraft} rows={6} maxLength={HOST_PERSONA_MAX_LENGTH} placeholder={HOST_PERSONA_PLACEHOLDER} />
      </Field>
    </Dialog>
  );
}
