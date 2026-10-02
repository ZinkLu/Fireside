import type { DirectionSuggestions } from "@fireside/api-client";
import { Button, List, Select } from "@fireside/ui";
import { useState } from "react";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";

const AXES = [
  { value: "information", label: "知道了什么" },
  { value: "agency", label: "谁说了算" },
  { value: "life", label: "生死" },
  { value: "outcome", label: "结果" },
  { value: "cost", label: "代价" },
];

/** 沿分歧轴给 2–3 个方向，点选填入。 */
export function DirectionSuggest({ actId, onPick }: { actId: string; onPick: (text: string) => void }) {
  const c = useClient();
  const [axis, setAxis] = useState("information");
  const suggest = useAction(() => c.POST<DirectionSuggestions>(`/acts/${actId}/directions/suggest`, { body: { axis } }));
  return (
    <div>
      <Select aria-label="分歧轴" value={axis} options={AXES} onChange={setAxis} />{" "}
      <Button loading={suggest.isPending} onClick={() => { suggest.mutate(); }}>给几个方向</Button>
      {suggest.data ? (
        <List
          items={suggest.data.suggestions}
          itemKey={(s) => s.axis_value + s.text}
          empty="这次没想出来"
          render={(s) => (
            <>
              {s.text} <Button onClick={() => { onPick(s.text); }}>用这个</Button>
            </>
          )}
        />
      ) : null}
    </div>
  );
}
