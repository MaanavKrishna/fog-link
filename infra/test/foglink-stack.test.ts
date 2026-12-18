import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { App } from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { type FogLinkConfig, FogLinkStack } from "../lib/foglink-stack";
import { SOURCE_KEY_PARAMETERS, WATCH_KEY_PARAMETERS } from "../lib/parameters";

const BASE: FogLinkConfig = {
  corsOrigins: ["https://web.example.test"],
  weatherAirports: "DEL",
  pulseAirports: "DEL",
  pulseEnabled: true,
  ssmPrefix: "/foglink",
  bundleStrands: false,
  budgetUsd: 20,
};

function synth(overrides: Partial<FogLinkConfig> = {}): Template {
  // Skip bundling: these tests read the template only.
  const app = new App({ context: { "aws:cdk:bundling-stacks": [] } });
  const stack = new FogLinkStack(app, "Test", { ...BASE, ...overrides }, {
    env: { account: "111111111111", region: "ap-south-1" },
  });
  return Template.fromStack(stack);
}

type Statement = { Action: string | string[]; Resource: unknown; Condition?: unknown; Sid?: string };

function statements(template: Template): Statement[] {
  return Object.values(template.findResources("AWS::IAM::Policy")).flatMap(
    (p) => (p as { Properties: { PolicyDocument: { Statement: Statement[] } } }).Properties.PolicyDocument.Statement,
  );
}

const asList = (a: string | string[]): string[] => (Array.isArray(a) ? a : [a]);

test("HTTP API default stage is throttled and CORS has no wildcard", () => {
  const t = synth();
  t.hasResourceProperties("AWS::ApiGatewayV2::Stage", {
    StageName: "$default",
    DefaultRouteSettings: { ThrottlingRateLimit: 25, ThrottlingBurstLimit: 50 },
  });
  t.hasResourceProperties("AWS::ApiGatewayV2::Api", {
    CorsConfiguration: { AllowOrigins: ["https://web.example.test"] },
  });
});

test("a wildcard CORS origin is refused", () => {
  assert.throws(() => synth({ corsOrigins: ["*"] }), /no wildcard/);
});

test("table: on-demand, TTL on expires_at, encrypted, destroyed with the stack", () => {
  const t = synth();
  t.hasResource("AWS::DynamoDB::GlobalTable", {
    DeletionPolicy: "Delete",
    Properties: Match.objectLike({
      BillingMode: "PAY_PER_REQUEST",
      KeySchema: [{ AttributeName: "pk", KeyType: "HASH" }],
      TimeToLiveSpecification: { AttributeName: "expires_at", Enabled: true },
      SSESpecification: { SSEEnabled: false }, // false = DynamoDB-owned key; data is still encrypted at rest
    }),
  });
});

test("no IAM statement uses a wildcard action, and table access is Get/Put/Update only", () => {
  const all = statements(synth({ bedrockModelId: "apac.example-model-v1:0" }));
  for (const s of all) {
    for (const action of asList(s.Action)) assert.ok(!action.includes("*"), `wildcard action ${action}`);
  }
  const dynamo = new Set(all.flatMap((s) => asList(s.Action)).filter((a) => a.startsWith("dynamodb:")));
  assert.deepEqual([...dynamo].sort(), ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]);
});

test("no Bedrock permission without a model id", () => {
  const actions = statements(synth()).flatMap((s) => asList(s.Action));
  assert.ok(!actions.some((a) => a.startsWith("bedrock:")));
});

test("Bedrock policy is scoped to the one model (plain id)", () => {
  const bedrock = statements(synth({ bedrockModelId: "example.model-v1:0" })).filter((s) =>
    asList(s.Action).some((a) => a.startsWith("bedrock:")),
  );
  assert.equal(bedrock.length, 1);
  assert.match(JSON.stringify(bedrock[0].Resource), /foundation-model\/example\.model-v1:0/);
});

test("Bedrock policy for an inference profile: the profile, and the model only through it", () => {
  const bedrock = statements(synth({ bedrockModelId: "apac.example-model-v1:0" })).filter((s) =>
    asList(s.Action).some((a) => a.startsWith("bedrock:")),
  );
  const text = JSON.stringify(bedrock);
  assert.match(text, /inference-profile\/apac\.example-model-v1:0/);
  assert.match(text, /foundation-model\/example-model-v1:0/);
  assert.match(text, /bedrock:InferenceProfileArn/);
});

test("SSM read is limited to the two parameters", () => {
  const ssm = statements(synth()).filter((s) => asList(s.Action).includes("ssm:GetParameters"));
  assert.equal(ssm.length, 1);
  const text = JSON.stringify(ssm[0].Resource);
  assert.match(text, /parameter\/foglink\/railradar-api-key/);
  assert.match(text, /parameter\/foglink\/aerodatabox-rapidapi-key/);
});

test("two schedules, flexible window off, bounded retries, each with its own role", () => {
  const t = synth();
  const schedules = t.findResources("AWS::Scheduler::Schedule");
  assert.equal(Object.keys(schedules).length, 2);
  t.hasResourceProperties("AWS::Scheduler::Schedule", {
    ScheduleExpression: "rate(1 minute)",
    FlexibleTimeWindow: { Mode: "OFF" },
    Target: Match.objectLike({ RetryPolicy: { MaximumRetryAttempts: 0, MaximumEventAgeInSeconds: 60 } }),
  });
  t.hasResourceProperties("AWS::Scheduler::Schedule", {
    ScheduleExpression: "rate(5 minutes)",
    FlexibleTimeWindow: { Mode: "OFF" },
  });
  const roles = new Set(Object.values(schedules).map((s) => JSON.stringify((s as any).Properties.Target.RoleArn)));
  assert.equal(roles.size, 2);
});

test("functions log JSON and log groups keep two weeks", () => {
  const t = synth();
  t.resourcePropertiesCountIs(
    "AWS::Lambda::Function",
    { LoggingConfig: Match.objectLike({ LogFormat: "JSON", ApplicationLogLevel: "INFO" }) },
    3,
  );
  t.resourcePropertiesCountIs("AWS::Logs::LogGroup", { RetentionInDays: 14 }, 3);
});

test("budget and error alarms only with an alert email", () => {
  synth().resourceCountIs("AWS::Budgets::Budget", 0);
  const t = synth({ alertEmail: "alerts@example.test" });
  t.resourceCountIs("AWS::Budgets::Budget", 1);
  t.resourceCountIs("AWS::CloudWatch::Alarm", 3);
});

test("function roles carry no managed policies; each writes only to its own log group", () => {
  const t = synth();
  for (const role of Object.values(t.findResources("AWS::IAM::Role"))) {
    assert.equal((role as any).Properties.ManagedPolicyArns, undefined);
  }
  const logs = statements(t).filter((s) => asList(s.Action).some((a) => a.startsWith("logs:")));
  assert.equal(logs.length, 3);
  for (const s of logs) assert.match(JSON.stringify(s.Resource), /Logs[A-Z0-9]+","Arn"/);
});

// ---------- "Watch my trip" ----------

const WATCH: Partial<FogLinkConfig> = {
  watchEnabled: true,
  corsOrigins: ["https://foglink.example.com"],
  watch: { mailSender: "alerts@example.com", mailIdentity: "example.com", publicBaseUrl: "https://foglink.example.com" },
};

const byText = (all: Statement[], re: RegExp) => all.filter((s) => re.test(JSON.stringify(s)));
const withAction = (all: Statement[], action: string) => all.filter((s) => asList(s.Action).includes(action));

test("watch: no watch resources by default", () => {
  const t = synth({ alertEmail: "alerts@example.test" });
  t.resourceCountIs("AWS::KMS::Key", 0);
  t.resourceCountIs("AWS::Scheduler::ScheduleGroup", 0);
  t.resourceCountIs("AWS::SES::ConfigurationSet", 0);
  t.resourceCountIs("AWS::DynamoDB::GlobalTable", 1);
  t.resourceCountIs("AWS::Lambda::Function", 3);
  t.resourceCountIs("AWS::CloudWatch::Alarm", 3);
  const all = statements(t);
  assert.equal(byText(all, /ses:|scheduler:|iam:PassRole|watch-key/).length, 0);
  for (const fn of Object.values(t.findResources("AWS::Lambda::Function"))) {
    const env = JSON.stringify((fn as any).Properties.Environment);
    assert.ok(!env.includes("FOGLINK_WATCH"), env);
    assert.ok(!env.includes("FOGLINK_MAIL"), env);
  }
});

test("watch: synth fails clearly without the required values", () => {
  assert.throws(() => synth({ watchEnabled: true }), /mailSender, mailIdentity, publicBaseUrl/);
  assert.throws(
    () => synth({ ...WATCH, watch: { ...WATCH.watch, mailIdentity: "other.example" } }),
    /not on the identity/,
  );
  assert.throws(
    () => synth({ ...WATCH, watch: { ...WATCH.watch, publicBaseUrl: "http://foglink.example.com" } }),
    /must be https/,
  );
});

test("watch: table on its own customer managed key with rotation, TTL, on-demand", () => {
  const t = synth(WATCH);
  t.resourceCountIs("AWS::DynamoDB::GlobalTable", 2);
  t.hasResourceProperties("AWS::KMS::Key", { EnableKeyRotation: true });
  t.hasResource("AWS::DynamoDB::GlobalTable", {
    DeletionPolicy: "Delete",
    Properties: Match.objectLike({
      BillingMode: "PAY_PER_REQUEST",
      KeySchema: [{ AttributeName: "pk", KeyType: "HASH" }],
      TimeToLiveSpecification: { AttributeName: "expires_at", Enabled: true },
      SSESpecification: { SSEEnabled: true, SSEType: "KMS" },
    }),
  });
});

test("watch: watcher function, env on API and watcher", () => {
  const t = synth(WATCH);
  t.hasResourceProperties("AWS::Lambda::Function", {
    Handler: "foglink.watch.handler.check_handler",
    Timeout: 30,
    FunctionName: "Test-watch-check",
    LoggingConfig: Match.objectLike({ LogFormat: "JSON" }),
  });
  t.resourcePropertiesCountIs("AWS::Logs::LogGroup", { RetentionInDays: 14 }, 4);
  const withWatchEnv = Object.values(t.findResources("AWS::Lambda::Function")).filter((fn) => {
    const vars = (fn as any).Properties.Environment.Variables;
    return (
      vars.FOGLINK_WATCH_TABLE &&
      vars.FOGLINK_WATCH_SCHEDULER === "eventbridge" &&
      vars.FOGLINK_WATCH_SCHEDULE_GROUP === "Test-watch" &&
      vars.FOGLINK_WATCH_TARGET_ARN &&
      vars.FOGLINK_WATCH_ROLE_ARN &&
      vars.FOGLINK_MAIL_MODE === "ses" &&
      vars.FOGLINK_MAIL_SENDER === "alerts@example.com" &&
      vars.FOGLINK_PUBLIC_BASE_URL === "https://foglink.example.com"
    );
  });
  assert.equal(withWatchEnv.length, 2); // the API and the watcher
  t.hasResourceProperties("AWS::Scheduler::ScheduleGroup", { Name: "Test-watch" });
});

test("watch: scheduler role trusted only by Scheduler for this account and group, invokes only the watcher", () => {
  const t = synth(WATCH);
  const roles = Object.values(t.findResources("AWS::IAM::Role")).filter((r) =>
    JSON.stringify(r).includes("schedule-group/Test-watch"),
  );
  assert.equal(roles.length, 1);
  const trust = (roles[0] as any).Properties.AssumeRolePolicyDocument.Statement;
  assert.equal(trust.length, 1);
  assert.deepEqual(trust[0].Principal, { Service: "scheduler.amazonaws.com" });
  assert.equal(trust[0].Condition.StringEquals["aws:SourceAccount"], "111111111111");
  const invoke = withAction(statements(t), "lambda:InvokeFunction").filter((s) => s.Sid === "InvokeWatchCheck");
  assert.equal(invoke.length, 1);
  assert.deepEqual(asList(invoke[0].Action), ["lambda:InvokeFunction"]);
  assert.match(JSON.stringify(invoke[0].Resource), /:function:Test-watch-check"/);
});

test("watch: PassRole only on the scheduler role, only to Scheduler", () => {
  const pass = withAction(statements(synth(WATCH)), "iam:PassRole");
  assert.equal(pass.length, 2); // API and watcher
  for (const s of pass) {
    assert.deepEqual(s.Condition, { StringEquals: { "iam:PassedToService": "scheduler.amazonaws.com" } });
    assert.match(JSON.stringify(s.Resource), /WatchSchedulerRole/);
    assert.ok(!JSON.stringify(s.Resource).includes("*"));
  }
});

test("watch: SES send scoped to the identity and configuration set, From address fixed", () => {
  const send = withAction(statements(synth(WATCH)), "ses:SendEmail");
  assert.equal(send.length, 2);
  for (const s of send) {
    assert.deepEqual(asList(s.Action), ["ses:SendEmail"]);
    const resources = JSON.stringify(s.Resource);
    assert.match(resources, /:identity\/example\.com"/);
    assert.match(resources, /:configuration-set\//);
    assert.ok(!resources.includes("*"));
    assert.deepEqual(s.Condition, { StringEquals: { "ses:FromAddress": "alerts@example.com" } });
  }
});

test("watch: schedule permissions limited to watch-* in the group; SSM keys exact", () => {
  const all = statements(synth(WATCH));
  const sched = all.filter((s) => asList(s.Action).some((a) => a.startsWith("scheduler:")));
  assert.equal(sched.length, 2);
  for (const s of sched) {
    assert.deepEqual(asList(s.Action).sort(), [
      "scheduler:CreateSchedule",
      "scheduler:DeleteSchedule",
      "scheduler:GetSchedule",
      "scheduler:UpdateSchedule",
    ]);
    assert.match(JSON.stringify(s.Resource), /:schedule\/Test-watch\/watch-\*"/);
  }
  const keys = all.filter((s) => s.Sid === "ReadWatchKeys");
  assert.equal(keys.length, 2);
  for (const s of keys) {
    const text = JSON.stringify(s.Resource);
    assert.match(text, /parameter\/foglink\/watch-key"/);
    assert.match(text, /parameter\/foglink\/watch-hmac-key"/);
  }
});

test("watch: no wildcard actions anywhere, KMS use only via DynamoDB", () => {
  const all = statements(synth({ ...WATCH, alertEmail: "alerts@example.test", bedrockModelId: "apac.example-model-v1:0" }));
  for (const s of all) {
    for (const action of asList(s.Action)) assert.ok(!action.includes("*"), `wildcard action ${action}`);
  }
  const kms = all.filter((s) => s.Sid === "UseWatchTableKey");
  assert.equal(kms.length, 2);
  for (const s of kms) {
    assert.deepEqual(s.Condition, { StringEquals: { "kms:ViaService": "dynamodb.ap-south-1.amazonaws.com" } });
  }
});

test("watch: error alarm for the watcher and SES volume and bounce alarms with an alert email", () => {
  const t = synth({ ...WATCH, alertEmail: "alerts@example.test" });
  t.resourceCountIs("AWS::CloudWatch::Alarm", 6);
  t.hasResourceProperties("AWS::CloudWatch::Alarm", { Namespace: "AWS/SES", MetricName: "Send", Threshold: 150 });
});

test("schedule roles trust Scheduler through the schedule group ARN (as Scheduler requires)", () => {
  for (const role of Object.values(synth().findResources("AWS::IAM::Role"))) {
    const text = JSON.stringify((role as any).Properties.AssumeRolePolicyDocument);
    if (!text.includes("scheduler.amazonaws.com")) continue;
    assert.match(text, /schedule-group\/default/);
  }
});

test("watch: HTTP API allows DELETE on the watch path only, and the x-watch-token header", () => {
  const t = synth(WATCH);
  t.hasResourceProperties("AWS::ApiGatewayV2::Route", { RouteKey: "DELETE /api/watch/{watchId}" });
  const keys = Object.values(t.findResources("AWS::ApiGatewayV2::Route")).map((r) => (r as any).Properties.RouteKey);
  assert.deepEqual(keys.filter((k: string) => k.startsWith("DELETE")), ["DELETE /api/watch/{watchId}"]);
  t.hasResourceProperties("AWS::ApiGatewayV2::Api", {
    CorsConfiguration: Match.objectLike({ AllowHeaders: ["content-type", "x-watch-token"] }),
  });
  const plain = synth();
  plain.hasResourceProperties("AWS::ApiGatewayV2::Api", {
    CorsConfiguration: Match.objectLike({ AllowHeaders: ["content-type"], AllowMethods: ["GET", "POST"] }),
  });
});

// ---------- SSM names: the code asks for exactly what the role may read ----------

/** Per function: the names in FOGLINK_SSM_PARAMETERS and the parameter names its role may ssm:GetParameters. */
function ssmByFunction(t: Template): { requested: string[]; granted: string[] }[] {
  const policies = Object.values(t.findResources("AWS::IAM::Policy")) as any[];
  return Object.values(t.findResources("AWS::Lambda::Function")).map((fn: any) => {
    const vars = fn.Properties.Environment?.Variables ?? {};
    const requested = vars.FOGLINK_SSM_PREFIX ? String(vars.FOGLINK_SSM_PARAMETERS ?? "").split(",").filter(Boolean) : [];
    const role = fn.Properties.Role["Fn::GetAtt"][0];
    const granted = policies
      .filter((p) => p.Properties.Roles.some((r: any) => r.Ref === role))
      .flatMap((p) => p.Properties.PolicyDocument.Statement as Statement[])
      .filter((s) => asList(s.Action).includes("ssm:GetParameters"))
      .flatMap((s) => [...JSON.stringify(s.Resource).matchAll(/parameter\/foglink\/([a-z0-9-]+)/g)].map((m) => m[1]));
    return { requested: requested.sort(), granted: [...new Set(granted)].sort() };
  });
}

for (const [label, overrides] of [
  ["default", {}],
  ["watch", WATCH],
] as const) {
  test(`ssm (${label}): each function requests exactly the parameters its role may read`, () => {
    const all = ssmByFunction(synth(overrides));
    for (const { requested, granted } of all) assert.deepEqual(requested, granted);
    assert.ok(all.some((f) => f.requested.length > 0));
    if (label === "default") for (const f of all) assert.ok(!f.requested.includes("watch-key"), "no watch-key without watch");
  });
}

test("ssm: parameter names match the backend's secrets.py", () => {
  const text = readFileSync(join(__dirname, "../../backend/src/foglink/secrets.py"), "utf8");
  const block = (name: string) =>
    [...(text.match(new RegExp(`^${name} = \\{([\\s\\S]*?)^\\}`, "m"))?.[1] ?? "").matchAll(/^\s+"([a-z0-9-]+)":/gm)].map(
      (m) => m[1],
    );
  assert.deepEqual(block("SOURCE_PARAMETERS"), [...SOURCE_KEY_PARAMETERS]);
  assert.deepEqual(block("WATCH_PARAMETERS"), [...WATCH_KEY_PARAMETERS]);
});
