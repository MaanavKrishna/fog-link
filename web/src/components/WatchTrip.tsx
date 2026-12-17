import { useId, useState } from "react";
import type { Health, Leg } from "../api/types";
import { ApiError, api } from "../api/client";
import { useI18n } from "../i18n/i18n";
import { formatIST, istDate, toMs } from "../lib/time";

/** The watch feature is offered only when the API says it is configured (email sending set up). */
export function watchEnabled(h: Health | null): boolean {
  if (!h) return false;
  // The API reports features.watch (true only when it can send email). An older API without the flag gets the
  // form, which hides itself if the endpoint answers 404/501/503.
  const x = h as Health & { features?: { watch?: boolean } };
  return x.features ? x.features.watch === true : true;
}

type State =
  | { s: "idle" }
  | { s: "sending" }
  | { s: "done" }
  | { s: "error"; kind: "busy" | "invalid" | "off" | "over" | "limit" | "rejected" | "other" };

/**
 * "Watch my trip": the traveller leaves an email address to hear when the verdict changes or a deadline is near.
 * The consent line says exactly what is sent and when it stops. The address is not kept on this device.
 */
export function WatchTrip({ legs, transferMinutes, onUnavailable }: { legs: Leg[]; transferMinutes?: number; onUnavailable: () => void }) {
  const { t, lang } = useI18n();
  const id = useId();
  const [email, setEmail] = useState("");
  const [consent, setConsent] = useState(false);
  const [state, setState] = useState<State>({ s: "idle" });
  const lastArr = legs.reduce((m, l) => Math.max(m, toMs(l.scheduledArr)), 0);
  const until = `${istDate(lastArr)} ${formatIST(lastArr)}`;
  const valid = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.trim());

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!valid || !consent) {
      setState({ s: "error", kind: "invalid" });
      return;
    }
    setState({ s: "sending" });
    try {
      await api.watch({ email: email.trim(), trip: { legs, transferMinutes }, lang });
      setState({ s: "done" });
      setEmail("");
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501 || err.status === 503)) {
        setState({ s: "error", kind: "off" });
        onUnavailable();
      } else if (err instanceof ApiError && err.status === 429) setState({ s: "error", kind: err.message === "watch-limit" ? "limit" : "busy" });
      else if (err instanceof ApiError && err.status === 400)
        setState({ s: "error", kind: err.detail === "trip-over" ? "over" : err.detail === "bad-address" ? "invalid" : "rejected" });
      else setState({ s: "error", kind: "other" });
    }
  };

  if (state.s === "done") {
    return (
      <section className="panel" aria-labelledby={`${id}-h`}>
        <h2 id={`${id}-h`}>{t("watchTitle")}</h2>
        <p role="status" className="mt-2">
          {t("watchDone")}
        </p>
      </section>
    );
  }

  return (
    <section className="panel" aria-labelledby={`${id}-h`}>
      <div className="panel-head">
        <h2 id={`${id}-h`}>{t("watchTitle")}</h2>
      </div>
      <form onSubmit={submit} noValidate className="stack-s">
        <div className="field">
          <label htmlFor={`${id}-e`}>{t("watchEmail")}</label>
          <input
            id={`${id}-e`}
            type="email"
            inputMode="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={state.s === "error" && state.kind === "invalid" && !valid ? true : undefined}
            aria-describedby={`${id}-c`}
          />
        </div>
        <label className="consent" htmlFor={`${id}-ok`}>
          <input id={`${id}-ok`} type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          <span id={`${id}-c`} className="small">
            {t("watchConsent", { until })}
          </span>
        </label>
        <div className="row">
          <button type="submit" className="btn btn-primary" disabled={state.s === "sending"}>
            {state.s === "sending" ? t("watchSending") : t("watchSubmit")}
          </button>
        </div>
        <p role="status" className={state.s === "error" ? "err" : "small muted"}>
          {state.s === "error"
            ? t(
                state.kind === "busy"
                  ? "errorBusy"
                  : state.kind === "invalid"
                    ? "watchInvalid"
                    : state.kind === "off"
                      ? "watchOff"
                      : state.kind === "over"
                        ? "watchOver"
                        : state.kind === "limit"
                          ? "watchLimit"
                          : state.kind === "rejected"
                            ? "watchRejected"
                            : "watchError",
              )
            : ""}
        </p>
      </form>
    </section>
  );
}
