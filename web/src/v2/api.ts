// The whole-trip endpoints (/api/v2). Reading a ticket, assessing the journey, the spoken answer, sharing.
import { API_BASE, ApiError, apiHttp } from "../api/client";
import type { FogModelCard, FogTrackRecord, Journey, JourneyAssessment, Lang, ParseResult, ReceiverView, StationBoard, StationHit, TrackRecord, TrainHit, VoiceJob } from "./types";
import type { Reader } from "./Start";
import { redactTicket } from "../lib/privacy";

async function upload<T>(path: string, body: Blob): Promise<{ status: number; json: T }> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "content-type": body.type || "application/octet-stream" },
    referrerPolicy: "no-referrer",
    body,
  });
  const ct = res.headers.get("content-type") ?? "";
  if (!ct.includes("json")) throw new ApiError(`HTTP ${res.status}`, res.ok ? 503 : res.status);
  const json = await res.json();
  if (!res.ok) throw new ApiError(json?.error ?? `HTTP ${res.status}`, res.status, typeof json?.detail === "string" ? json.detail : undefined);
  return { status: res.status, json: json as T };
}

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Voice is read in the background: ask about the job every 3 s (the poll shares a strict rate limit) and give up
 *  after 60 s, which shows the "could not read that" state. */
async function voice(b: Blob, lang: Lang): Promise<ParseResult> {
  const { json } = await upload<VoiceJob>(`/v2/parse/voice?lang=${lang}`, b);
  let job = json;
  const until = Date.now() + 60_000;
  while (job.status === "pending" && Date.now() < until) {
    await wait(3000);
    job = await apiHttp<VoiceJob>("GET", `/v2/parse/voice/${encodeURIComponent(job.jobId)}?lang=${lang}`);
  }
  if (job.status !== "done" || !job.result) throw new ApiError(job.error ?? "voice failed", 422);
  return job.result;
}

export function makeReader(lang: Lang): Reader {
  return {
    // PNR, phone numbers, emails and booking references are removed here, before the text leaves the device.
    text: (text) => apiHttp<ParseResult>("POST", "/v2/parse", { text: redactTicket(text), lang }),
    file: async (f) => (await upload<ParseResult>(`/v2/parse/upload?lang=${lang}`, f)).json,
    voice: (b) => voice(b, lang),
  };
}

export const v2api = {
  assess: (journey: Journey) => apiHttp<JourneyAssessment>("POST", "/v2/assess", { journey }),
  speakUrl: (audioKey: string, lang: Lang) => (audioKey ? `${API_BASE}/v2/speak/${encodeURIComponent(audioKey)}?lang=${lang}` : null),
  share: (journey: Journey) => apiHttp<{ code: string }>("POST", "/v2/share", { journey }),
  receiver: (code: string, travel: number | null, lang: Lang) =>
    apiHttp<ReceiverView>("GET", `/v2/share/${encodeURIComponent(code)}?lang=${lang}${travel ? `&travel=${travel}` : ""}`),
  board: (code: string, hours: 2 | 4 | 6 | 8 = 4) => apiHttp<StationBoard>("GET", `/v2/stations/${encodeURIComponent(code)}/board?hours=${hours}`),
  trains: (q: string) => apiHttp<TrainHit[]>("GET", `/v2/search/trains?q=${encodeURIComponent(q)}`),
  stations: (q: string, lang: Lang) => apiHttp<StationHit[]>("GET", `/v2/search/stations?q=${encodeURIComponent(q)}&lang=${lang}`),
  record: (lang: Lang) => apiHttp<TrackRecord>("GET", `/v2/track-record?lang=${lang}`),
  model: (lang: Lang) => apiHttp<FogModelCard>("GET", `/v2/model?lang=${lang}`),
  fogRecord: (lang: Lang) => apiHttp<FogTrackRecord>("GET", `/v2/track-record/fog?lang=${lang}`),
  pushKey: () => apiHttp<{ vapidPublicKey: string | null }>("GET", "/v2/push/key"),
};
