import { useI18n } from "../i18n/i18n";

/** Loading: one line saying what is happening, and a thin sodium sweep (still under reduced motion). */
export function Loading({ text }: { text: string }) {
  return (
    <div className="state" data-kind="loading" role="status" aria-live="polite">
      <p>{text}</p>
      <div className="loading-line" aria-hidden="true" />
    </div>
  );
}

/** Nothing to show: say so plainly, and offer the way on. */
export function Empty({ text, action }: { text: string; action?: React.ReactNode }) {
  return (
    <div className="state" data-kind="empty">
      <p>{text}</p>
      {action}
    </div>
  );
}

/** Something failed: name what is missing and offer a retry. Never invents a value in its place. */
export function Failed({ text, onRetry }: { text?: string; onRetry?: () => void }) {
  const { t } = useI18n();
  return (
    <div className="state" data-kind="error" role="alert">
      <p>{text ?? t("serviceDown")}</p>
      {onRetry && (
        <button type="button" className="outline" onClick={onRetry}>
          {t("tryAgain")}
        </button>
      )}
    </div>
  );
}
