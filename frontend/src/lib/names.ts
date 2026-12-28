/** "George", "George and Ann", "George and 4 others". `count` may be more than the names given. */
export function nameList(names: string[], count = names.length): string {
  if (count <= 1) return names[0] ?? "";
  if (count === 2 && names.length === 2) return `${names[0]} and ${names[1]}`;
  return `${names[0]} and ${count - 1} other${count === 2 ? "" : "s"}`;
}
