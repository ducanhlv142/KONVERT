/** Pure helpers for the page-organiser (kept free of React so they are easy to test). */

export type PageItem = { page: number; rotate: 0 | 90 | 180 | 270 };

export const initialPages = (count: number): PageItem[] =>
  Array.from({ length: count }, (_, i) => ({ page: i + 1, rotate: 0 }));

export function move<T>(list: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list;
  const next = list.slice();
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

export function rotateAt(list: PageItem[], index: number, delta: 90 | -90): PageItem[] {
  return list.map((p, i) =>
    i === index ? { ...p, rotate: ((((p.rotate + delta) % 360) + 360) % 360) as PageItem["rotate"] } : p,
  );
}

export const removeAt = (list: PageItem[], index: number): PageItem[] => list.filter((_, i) => i !== index);

export function duplicateAt(list: PageItem[], index: number): PageItem[] {
  const next = list.slice();
  next.splice(index + 1, 0, { ...list[index] });
  return next;
}

/** True when the arrangement equals the untouched document. */
export const isUnchanged = (list: PageItem[], count: number): boolean =>
  list.length === count && list.every((p, i) => p.page === i + 1 && p.rotate === 0);
