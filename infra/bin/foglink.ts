import { App } from "aws-cdk-lib";
import { type FogLinkConfig, FogLinkStack } from "../lib/foglink-stack";

const app = new App();

/** Context values come from cdk.json or `-c key=value`; command-line values are strings. */
function ctx(key: string): string | undefined {
  const value: unknown = app.node.tryGetContext(key);
  if (value === undefined || value === null || value === "") return undefined;
  return String(value);
}

function flag(key: string, fallback: boolean): boolean {
  const value = ctx(key);
  return value === undefined ? fallback : value === "true";
}

function num(key: string): number | undefined {
  const value = ctx(key);
  return value === undefined ? undefined : Number(value);
}

const config: FogLinkConfig = {
  corsOrigins: (ctx("corsOrigins") ?? "http://localhost:5173").split(",").map((o) => o.trim()).filter(Boolean),
  weatherAirports: ctx("weatherAirports") ?? "DEL,LKO,JAI,ATQ,VNS,PAT,IXC,CCU,BLR",
  pulseAirports: ctx("pulseAirports") ?? "DEL",
  pulseEnabled: flag("pulseEnabled", false),
  ssmPrefix: ctx("ssmPrefix") ?? "/foglink",
  ssmKmsKeyArn: ctx("ssmKmsKeyArn"),
  bedrockModelId: ctx("bedrockModelId"),
  bedrockChatModelId: ctx("bedrockChatModelId"),
  bedrockChatFallbackModelId: ctx("bedrockChatFallbackModelId"),
  budgetUsd: Number(ctx("budgetUsd") ?? 20),
  alertEmail: ctx("alertEmail"),
  watchEnabled: flag("watchEnabled", false),
  vapidSubject: ctx("vapidSubject"),
  railradarLimits: {
    monthly: num("railradarMonthly"),
    daily: num("railradarDaily"),
    perClient: num("railradarPerClient"),
    perWatch: num("railradarPerWatch"),
  },
  watch: {
    mailSender: ctx("mailSender"),
    mailIdentity: ctx("mailIdentity"),
    publicBaseUrl: ctx("publicBaseUrl"),
    sandboxRecipients: (ctx("mailSandboxRecipients") ?? "").split(",").map((r) => r.trim()).filter(Boolean),
  },
};

new FogLinkStack(app, "FogLink", config, {
  description: "Fog Link: API, scheduled jobs and cache",
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: ctx("region") ?? process.env.CDK_DEFAULT_REGION ?? "ap-south-1",
  },
});
