// Keep watching (web push) and send to whoever meets you (a link, also as a WhatsApp link). One tap each.
import { useEffect, useState } from "react";
import { Sheet } from "../components/Sheet";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { ApiError, apiHttp } from "../api/client";
import { v2api } from "./api";
import type { Journey, NightWatchCreated } from "./types";
import { AIRPORT_CITY, dayText } from "./ui";

/** One watch per trip: the key carries the journey's legs. */
function watchKey(j: Journey | null): string {
  if (!j) return "foglink.v2.watch";
  const legs = j.legs.map((l) => (l.kind === "train" || l.kind === "flight" ? `${l.number}@${l.date}` : l.kind === "appointment" ? `by@${l.by}` : `g${l.minutes}`));
  return `foglink.v2.watch:${legs.join("|")}`;
}

function urlB64ToUint8Array(b64: string): Uint8Array<ArrayBuffer> {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

/** iPhones and iPads show web notifications only for a site added to the Home Screen. */
export function needsHomeScreen(): boolean {
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const standalone = matchMedia("(display-mode: standalone)").matches || (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return ios && !standalone;
}

type WState = "idle" | "working" | "done" | "stopped" | "stopFailed" | "denied" | "nopush" | "ios" | "failed" | "off";

export function WatchSheet({
  open,
  onClose,
  journey,
  sample,
  opensAt,
}: {
  open: boolean;
  onClose: () => void;
  journey: Journey | null;
  sample: boolean;
  /** The earliest a watch can start for this trip (seven days before it); before then no watch is offered. */
  opensAt?: string | null;
}) {
  const t = usePageT(v2Strings);
  const { t: tg, lang } = useI18n();
  const [st, setSt] = useState<WState>("idle");
  const [saved, setSaved] = useState<{ id: string; token: string } | null>(null);
  useEffect(() => {
    try {
      const s = JSON.parse(localStorage.getItem(watchKey(journey)) ?? "null");
      if (s?.id && s?.token) {
        setSaved(s);
        setSt("done");
      } else {
        setSaved(null);
        setSt("idle");
      }
    } catch {
      /* ignore */
    }
  }, [open, journey]);

  const turnOn = async () => {
    if (!journey) return;
    if (needsHomeScreen()) return setSt("ios");
    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return setSt("nopush");
    setSt("working");
    try {
      const { vapidPublicKey } = await v2api.pushKey();
      if (!vapidPublicKey) return setSt("off");
      const reg = await navigator.serviceWorker.register("/sw.js");
      const perm = await Notification.requestPermission();
      if (perm !== "granted") return setSt("denied");
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64ToUint8Array(vapidPublicKey) });
      const j = sub.toJSON() as { endpoint: string; keys: { p256dh: string; auth: string } };
      const w = await apiHttp<NightWatchCreated>("POST", "/v2/watch", { journey, push: { endpoint: j.endpoint, keys: j.keys } });
      const s = { id: w.id, token: w.token };
      localStorage.setItem(watchKey(journey), JSON.stringify(s));
      setSaved(s);
      setSt("done");
    } catch (e) {
      setSt(e instanceof ApiError && e.status === 404 ? "off" : "failed");
    }
  };
  const stop = async () => {
    if (!saved) return;
    try {
      await apiHttp<void>("DELETE", `/v2/watch/${encodeURIComponent(saved.id)}`, undefined, { "X-Watch-Token": saved.token });
    } catch (e) {
      // Already gone (404) is fine; anything else means it may still be running, so say so and keep it.
      if (!(e instanceof ApiError && e.status === 404)) return setSt("stopFailed");
    }
    localStorage.removeItem(watchKey(journey));
    setSaved(null);
    setSt("stopped");
  };

  const early = !saved && !!opensAt && Date.parse(opensAt) > Date.now();
  const msg: Partial<Record<WState, string>> = {
    done: t("wDone"),
    stopped: t("wStopped"),
    denied: t("wDenied"),
    nopush: t("wNoPush"),
    ios: t("wIos", { app: tg("appName") }),
    failed: t("wFailed"),
    off: t("wOff"),
    stopFailed: t("wStopFailed"),
  };
  return (
    <Sheet open={open} title={t("wTitle")} onClose={onClose}>
      <div className="keep">
        <p>{sample ? t("wSample") : t("wLead")}</p>
        {early && (
          <p className="keep-msg keep-early" role="status">
            {t("wOpens", { day: dayText(opensAt!, lang) })}
          </p>
        )}
        {msg[st] && (
          <p className={`keep-msg keep-${st}`} role={st === "done" || st === "stopped" ? "status" : "alert"}>
            {msg[st]}
          </p>
        )}
        {!sample && !early && st !== "done" && st !== "stopFailed" && (
          <button type="button" className="board" disabled={st === "working"} onClick={turnOn}>
            <span className="label">{st === "working" ? t("wWorking") : t("wOn")}</span>
          </button>
        )}
        {(st === "done" || st === "stopFailed") && saved && (
          <button type="button" className="textbtn keep-stop" onClick={stop}>
            {t("wStop")}
          </button>
        )}
      </div>
    </Sheet>
  );
}

export function ShareSheet({
  open,
  onClose,
  journey,
  fixedCode,
  arrivalPlace,
  arrivalPlaceName,
}: {
  open: boolean;
  onClose: () => void;
  journey: Journey | null;
  /** The sample and the recorded answer have their own receiver pages; nothing is sent to the API. */
  fixedCode?: string;
  arrivalPlace: string;
  /** The arrival place by name, as the API gives it (the airport's city for a flight, the station for a train). */
  arrivalPlaceName?: string;
}) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const [url, setUrl] = useState<string | null>(null);
  const [st, setSt] = useState<"idle" | "making" | "failed" | "copied">("idle");
  useEffect(() => {
    if (!open || url) return;
    if (fixedCode) return setUrl(`${location.origin}/t/${fixedCode}`);
    if (!journey) return;
    setSt("making");
    v2api
      .share(journey)
      .then((r) => {
        setUrl(`${location.origin}/t/${encodeURIComponent(r.code)}`);
        setSt("idle");
      })
      .catch(() => setSt("failed"));
  }, [open, url, journey, fixedCode]);
  const where = place(arrivalPlaceName ?? AIRPORT_CITY[arrivalPlace] ?? arrivalPlace, lang);
  const text = url ? t("sMessage", { place: where, url }) : "";
  return (
    <Sheet open={open} title={t("sTitle")} onClose={onClose}>
      <div className="keep">
        <p>{t("sLead")}</p>
        {st === "making" && <p role="status">{t("sMaking")}</p>}
        {st === "failed" && <p role="alert">{t("sFailed")}</p>}
        {url && (
          <>
            <a className="board wa" href={`https://wa.me/?text=${encodeURIComponent(text)}`} target="_blank" rel="noreferrer">
              <span className="label">{t("sWhatsApp")}</span>
            </a>
            <p className="share-url time">{url}</p>
            <button
              type="button"
              className="textbtn"
              onClick={() =>
                navigator.clipboard.writeText(url).then(
                  () => setSt("copied"),
                  () => setSt("idle"),
                )
              }
            >
              {st === "copied" ? t("sCopied") : t("sCopy")}
            </button>
          </>
        )}
      </div>
    </Sheet>
  );
}
