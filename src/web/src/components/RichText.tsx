import { useMemo } from "react";
import { segmentWithMarks, type Marked } from "../lib/text";

export function RichText({ text, marks }: { text: string; marks: Marked[] }) {
  const segments = useMemo(() => segmentWithMarks(text, marks), [text, marks]);
  return (
    <>
      {segments.map((seg, i) =>
        seg.className ? (
          <span key={i} className={seg.className} data-start={seg.start}>{seg.text}</span>
        ) : (
          <span key={i}>{seg.text}</span>
        ),
      )}
    </>
  );
}
