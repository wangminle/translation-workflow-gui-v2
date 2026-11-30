export function decodeRoutePart(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export function unitPath(prefix: "w" | "candidates" | "wizard", wid: string, unitId: string,
                         blockId?: string): string {
  const unit = unitId.split("/").map(encodeURIComponent).join("/");
  const base = `/${prefix}/${encodeURIComponent(wid)}/${unit}`;
  return blockId ? `${base}?block=${encodeURIComponent(blockId)}` : base;
}
