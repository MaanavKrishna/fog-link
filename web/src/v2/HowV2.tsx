// How it works, for the whole-trip product: what it reads, how the leave time is worked out (plain code), what the
// labels mean, where the fog numbers come from and their limits, the model's record, privacy, and where it runs.
import { useEffect, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { api } from "../api/client";
import type { SourceRef } from "../api/types";
import { v2api } from "./api";
import type { FogModelCard } from "./types";
import { Credits, Tag } from "./ui";

/** The services in the deployed stack, as listed from it. Names are product names and stay in English. */
const AWS = [
  ["apigw", "Amazon API Gateway (HTTP API)"],
  ["lambda", "AWS Lambda"],
  ["ddb", "Amazon DynamoDB"],
  ["sched", "Amazon EventBridge Scheduler"],
  ["sfn", "AWS Step Functions"],
  ["s3", "Amazon S3"],
  ["textract", "Amazon Textract"],
  ["transcribe", "Amazon Transcribe"],
  ["polly", "Amazon Polly"],
  ["ssm", "AWS Systems Manager Parameter Store"],
  ["logs", "Amazon CloudWatch Logs"],
  ["iam", "AWS IAM"],
] as const;

const ICAO_CITY: Record<string, string> = { VIDP: "Delhi", VILK: "Lucknow", VIAR: "Amritsar", VEPT: "Patna", VEGY: "Gaya" };

export function HowV2() {
  const t = usePageT(v2Strings);
  const { lang, t: tg } = useI18n();
  const [card, setCard] = useState<FogModelCard | null | "none">(null);
  const [sources, setSources] = useState<SourceRef[]>([]);
  useEffect(() => {
    v2api.model(lang).then(setCard, () => setCard("none"));
  }, [lang]);
  useEffect(() => {
    api.sources().then((r) => r.origin === "api" && setSources(r.data), () => {});
  }, []);
  return (
    <main id="main" className="page v2-page how2" tabIndex={-1}>
      <h1 className="page-title">{t("hwTitle", { app: tg("appName") })}</h1>
      <p className="page-lead">{t("hwLead")}</p>

      <section className="how2-s">
        <h2>{t("hwReadH")}</h2>
        <p>{t("hwRead")}</p>
      </section>

      <section className="how2-s">
        <h2>{t("hwLeaveH")}</h2>
        <ol className="how2-steps">
          <li>{t("hwLeave1")}</li>
          <li>{t("hwLeave2")}</li>
          <li>{t("hwLeave3")}</li>
          <li>{t("hwLeave4")}</li>
        </ol>
        <p>{t("hwPlain")}</p>
      </section>

      <section className="how2-s">
        <h2>{t("hwLabelsH")}</h2>
        <dl className="how2-labels">
          {(["live", "forecast", "history", "estimate", "schedule", "sample"] as const).map((l) => (
            <div key={l}>
              <dt>
                <Tag label={l} />
              </dt>
              <dd>{t(`lab_${l}`)}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="how2-s">
        <h2>{t("hwFogH")}</h2>
        <p>{t("hwFog1")}</p>
        <p>{t("hwFog2")}</p>
        <p>{t("hwFog3")}</p>
      </section>

      <section className="how2-s">
        <h2>{t("hwModelH")}</h2>
        {card && card !== "none" ? (
          <>
            <p>{t("hwModelAt", { cities: card.modelAirports.map((c) => place(ICAO_CITY[c] ?? c, lang)).join(", ") })}</p>
            {card.selectionNoteShort && <p>{card.selectionNoteShort}</p>}
          </>
        ) : (
          <p>{t("hwModelNone")}</p>
        )}
        <a className="textbtn" href="/record/">
          {t("hwRecordLink")}
        </a>
      </section>

      <section className="how2-s">
        <h2>{t("hwPrivacyH")}</h2>
        <p>{t("hwPrivacy")}</p>
      </section>

      <section className="how2-s" aria-labelledby="hw-aws">
        <h2 id="hw-aws">{t("hwAwsH")}</h2>
        <p>{t("hwAwsLead")}</p>
        <dl className="how2-aws">
          {AWS.map(([k, name]) => (
            <div key={k}>
              <dt lang="en">{name}</dt>
              <dd>{t(`aws_${k}`)}</dd>
            </div>
          ))}
        </dl>
      </section>

      <Credits sources={sources} />
    </main>
  );
}
