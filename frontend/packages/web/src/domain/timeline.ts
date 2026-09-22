// timeline 域：与 backend/packages/fireside-timeline 一一对应（ADR-0001）。
// 术语包装（P6）：branch → 平行线 / 番外，commit → 这一幕定稿，canon → 正传。

/** ref：一条平行线，指向 tip 幕的指针 */
export interface Branch {
  id: string;
  channel_id: string;
  name: string;
  tip_act_id: string | null;
}
