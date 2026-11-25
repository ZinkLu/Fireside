export interface NavigableChoice { label: string; disabled?: boolean; }

/** Return an enabled index without committing a value; Escape can still cancel. */
export function moveChoice(options: readonly NavigableChoice[], current: number, direction: 1 | -1): number {
  if (!options.length) return -1;
  const start = current < 0 ? direction === 1 ? -1 : 0 : current;

  for (let step = 1; step <= options.length; step += 1) {
    const index = (start + direction * step + options.length * 2) % options.length;

    if (!options[index]?.disabled) return index;
  }

  return -1;
}

export function boundaryChoice(options: readonly NavigableChoice[], end = false): number {
  return moveChoice(options, end ? 0 : -1, end ? -1 : 1);
}

export function matchChoice(options: readonly NavigableChoice[], text: string, current: number): number {
  const query = text.toLocaleLowerCase();

  for (let step = 1; step <= options.length; step += 1) {
    const index = (current + step + options.length) % options.length;
    const option = options.at(index);

    if (option && !option.disabled && option.label.toLocaleLowerCase().startsWith(query)) return index;
  }

  return -1;
}
