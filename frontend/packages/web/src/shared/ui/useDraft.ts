import { useState, type Dispatch, type SetStateAction } from "react";

/**
 * 可编辑的本地草稿：初值取自 source；source 变化（比如服务端数据刷新）时草稿随之重置。
 * 采用 React 文档推荐的"渲染中比较上一次的值"写法，而不是在 effect 里 setState。
 */
export function useDraft<T>(source: T): [T, Dispatch<SetStateAction<T>>] {
  const [draft, setDraft] = useState(source);
  const [prevSource, setPrevSource] = useState(source);
  if (!Object.is(source, prevSource)) {
    setPrevSource(source);
    setDraft(source);
  }
  return [draft, setDraft];
}
