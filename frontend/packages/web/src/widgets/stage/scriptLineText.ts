// 稿纸一行的文字规则（事件与正在写的块共用，D-070）。
import type { Event } from "@fireside/api-client";
import type { LiveBlockState } from "../../shared/api/qk";

const unquote = (text: string) => text.replace(/^[“"「]|[”"」]$/g, "");
/** 稿纸上显示的文字：去掉首尾空白，台词再去掉首尾引号（排版自带「」）。 */
export const lineText = (kind: string, text: string) => (kind === "speech" ? unquote(text.trim()) : text.trim());
export const authorSeatOf = (event: Event) => ("seat_id" in event.author ? event.author.seat_id : null);

const blockOrder = (blockId: string) => (blockId.startsWith("inner:") ? Number(blockId.slice("inner:".length)) : blockId === "action" ? 10_001 : 10_000);
/** 一组块按落库后的顺序排：念头在前，然后台词、动作。 */
export const sortBlocks = (blocks: readonly LiveBlockState[]) => [...blocks].sort((a, b) => (a.unitId === b.unitId ? blockOrder(a.blockId) - blockOrder(b.blockId) : 0));
