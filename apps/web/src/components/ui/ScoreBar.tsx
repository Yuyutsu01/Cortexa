/** 0-100 score with a liquid fill; the number is always shown as text. */
export function ScoreBar({ score }: { score: number | null | undefined }) {
  if (score === null || score === undefined) return <span className="muted">—</span>;
  const tone = score >= 70 ? "good" : score >= 55 ? "info" : score >= 30 ? "warning" : "critical";
  return (
    <span className="scorebar" title={`Score ${score}/100`}>
      <span className="scorebar-track">
        <span className={`scorebar-fill tone-${tone}`} style={{ width: `${score}%` }} />
      </span>
      <b>{score}</b>
    </span>
  );
}
