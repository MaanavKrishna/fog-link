
/** Loading: one line saying what is happening, and a thin sodium sweep (still under reduced motion). */
export function Loading({ text }: { text: string }) {
  return (
    <div className="state" data-kind="loading" role="status" aria-live="polite">
      <p>{text}</p>
      <div className="loading-line" aria-hidden="true" />
    </div>
  );
}

