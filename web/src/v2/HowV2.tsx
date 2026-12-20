// How it works: the four steps of a trip check (reads, looks up, decides, tells) as one line, the AWS services and
// what each does here, what it cannot do, then the details (leave time, labels, fog numbers, the fog model, privacy).
import { useEffect, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v3RightsStrings } from "../i18n/pages/v3-rights";
import { api } from "../api/client";
import type { SourceRef } from "../api/types";
import { v2api } from "./api";
import type { FogModelCard } from "./types";
import { Credits, Tag } from "./ui";
import { nth, useReveal } from "./FogRecord";

/** The services in the deployed stack, as listed from it. Names are product names and stay in English. */
const AWS = [
  ["apigw", "Amazon API Gateway (HTTP API)"],
  ["lambda", "AWS Lambda"],
  ["ddb", "Amazon DynamoDB"],
  ["sched", "Amazon EventBridge Scheduler"],
  ["sfn", "AWS Step Functions"],
  ["s3", "Amazon S3"],
  ["textract", "Amazon Textract"],
  ["bedrock", "Amazon Bedrock (Nova Lite)"],
  ["transcribe", "Amazon Transcribe"],
  ["polly", "Amazon Polly"],
  ["ssm", "AWS Systems Manager Parameter Store"],
  ["logs", "Amazon CloudWatch Logs"],
  ["iam", "AWS IAM"],
] as const;

const STEPS = [
  ["s1H", "s1"],
  ["s2H", "s2"],
  ["s3H", "s3"],
  ["s4H", "s4"],
] as const;

/** Each limit is backed by the code or the API: flight caveat text, live-data fallback, train-data allowance,
 * the 120 km / 3 hour fog rule, no booking routes, PII stripping on parse, and WATCH_MAX_DAYS_AHEAD. */
const LIMITS = ["lim1", "lim2", "lim3", "lim4", "lim5", "lim6", "lim7"] as const;

const ICAO_CITY: Record<string, string> = {
  VIDP: "Delhi",
  VILK: "Lucknow",
  VIAR: "Amritsar",
  VEPT: "Patna",
  VEGY: "Gaya",
};

export function HowV2() {
  const t = usePageT(v3RightsStrings);
  const t2 = usePageT(v2Strings);
  const { lang, t: tg } = useI18n();
  const [card, setCard] = useState<FogModelCard | null | "none">(null);
  const [sources, setSources] = useState<SourceRef[]>([]);
  const steps = useReveal<HTMLOListElement>();
  const aws = useReveal<HTMLDListElement>();
  useEffect(() => {
    v2api.model(lang).then(setCard, () => setCard("none"));
  }, [lang]);
  useEffect(() => {
    api.sources().then(
      (r) => r.origin === "api" && setSources(r.data),
      () => {},
    );
  }, []);
  return (
    <main id="main" className="page h3" tabIndex={-1}>
      <header className="r3-head">
        <h1 className="page-title">{t2("hwTitle", { app: tg("appName") })}</h1>
        <p className="page-lead">{t("hLead")}</p>
      </header>

      <section aria-labelledby="h3-steps">
        <h2 id="h3-steps" className="r3-h">
          {t("hStepsH")}
        </h2>
        <ol ref={steps.ref} className={`h3-line ${steps.cls}`}>
          {STEPS.map(([h, body], i) => (
            <li key={h} className="h3-step" style={nth(i)}>
              <span className="h3-dot" aria-hidden="true">
                {i + 1}
              </span>
              <h3 className="h3-sh">{t(h)}</h3>
              <p className="h3-sp">{t(body)}</p>
            </li>
          ))}
        </ol>
      </section>

      <div className="h3-cols">
        <section className="h3-awsbox" aria-labelledby="h3-aws">
          <h2 id="h3-aws" className="r3-h">
            {t2("hwAwsH")}
          </h2>
          <p className="r3-note">{t2("hwAwsLead")}</p>
          <dl ref={aws.ref} className={`h3-aws ${aws.cls}`}>
            <div className="h3-aws-head" aria-hidden="true">
              <span>{t("hService")}</span>
              <span>{t("hDoes")}</span>
            </div>
            {AWS.map(([k, name], i) => (
              <div key={k} className="h3-aws-row" style={nth(i)}>
                <dt lang="en">{name}</dt>
                <dd>{t2(`aws_${k}`)}</dd>
              </div>
            ))}
          </dl>
        </section>

        <aside className="h3-side" aria-labelledby="h3-limits">
          <h2 id="h3-limits" className="r3-h">
            {t("hLimitsH")}
          </h2>
          <ul className="h3-limits">
            {LIMITS.map((k) => (
              <li key={k}>{t(k)}</li>
            ))}
          </ul>
        </aside>

        <section className="h3-details" aria-labelledby="h3-details">
          <h2 id="h3-details" className="r3-h">
            {t("hDetailsH")}
          </h2>
          <ul className="r3-rows">
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwLeaveH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    <ol className="h3-ol">
                      <li>{t2("hwLeave1")}</li>
                      <li>{t2("hwLeave2")}</li>
                      <li>{t2("hwLeave3")}</li>
                      <li>{t2("hwLeave4")}</li>
                    </ol>
                    <p>{t2("hwPlain")}</p>
                  </div>
                </div>
              </details>
            </li>
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwLabelsH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    <dl className="h3-labels">
                      {(["live", "forecast", "history", "estimate", "schedule", "sample"] as const).map((l) => (
                        <div key={l}>
                          <dt>
                            <Tag label={l} />
                          </dt>
                          <dd>{t2(`lab_${l}`)}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                </div>
              </details>
            </li>
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwFogH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    <p>{t2("hwFog1")}</p>
                    <p>{t2("hwFog2")}</p>
                    <p>{t2("hwFog3")}</p>
                  </div>
                </div>
              </details>
            </li>
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwModelH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    {card === null ? (
                      <p className="r3-skel-text" role="status">
                        {t("hModelLoading")}
                      </p>
                    ) : card !== "none" ? (
                      <>
                        <p>
                          {t2("hwModelAt", {
                            cities: card.modelAirports.map((c) => place(ICAO_CITY[c] ?? c, lang)).join(", "),
                          })}
                        </p>
                        {card.selectionNoteShort && <p>{card.selectionNoteShort}</p>}
                      </>
                    ) : (
                      <p>{t2("hwModelNone")}</p>
                    )}
                    <a className="textbtn r3-link" href="/record/">
                      {t2("hwRecordLink")}
                    </a>
                  </div>
                </div>
              </details>
            </li>
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwPrivacyH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    <p>{t2("hwPrivacy")}</p>
                  </div>
                </div>
              </details>
            </li>
          </ul>
        </section>
      </div>

      <Credits sources={sources} />
    </main>
  );
}
