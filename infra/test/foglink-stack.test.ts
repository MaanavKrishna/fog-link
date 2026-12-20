import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { App } from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { type FogLinkConfig, FogLinkStack } from "../lib/foglink-stack";
import { SOURCE_KEY_PARAMETERS, WATCH_KEY_PARAMETERS, WEBPUSH_KEY_PARAMETERS } from "../lib/parameters";

const BASE: FogLinkConfig = {
  corsOrigins: ["https://web.example.test"],
  weatherAirports: "DEL",
  pulseAirports: "DEL",
  pulseEnabled: true,
  ssmPrefix: "/foglink",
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

/** CDK's own provider that empties the media bucket on stack delete (autoDeleteObjects). */
// CDK's own providers: the bucket auto-delete provider and the AwsCustomResource that warms the API on deploy. Both
// use the basic execution managed policy; their only data permissions are tested on their own.
const AUTO_DELETE = /^(CustomS3AutoDeleteObjectsCustomResourceProvider|AWS679f53fac002430cb0da5b7982bd2287)/;

/** Statements of every IAM policy attached to the role of the function whose logical id starts with prefix. */
function functionStatements(t: Template, prefix: string): Statement[] {
  const fns = Object.entries(t.findResources("AWS::Lambda::Function")).filter(([id]) => id.startsWith(prefix));
  assert.equal(fns.length, 1, `one function ${prefix}`);
  const role = (fns[0][1] as any).Properties.Role["Fn::GetAtt"][0];
  return (Object.values(t.findResources("AWS::IAM::Policy")) as any[])
    .filter((p) => p.Properties.Roles.some((r: any) => r.Ref === role))
    .flatMap((p) => p.Properties.PolicyDocument.Statement as Statement[]);
}

/**
 * Every Allow statement in the template: IAM policies, inline role policies and bucket policies. The one exception
 * is the bucket-policy statement CDK writes for its auto-delete provider (s3:GetBucket*, s3:List*, s3:DeleteObject*
 * on the media bucket only), which CDK does not let us narrow.
 */
function allAllowStatements(t: Template): Statement[] {
  const out: Statement[] = [...statements(t)];
  for (const role of Object.values(t.findResources("AWS::IAM::Role")) as any[]) {
    for (const p of role.Properties.Policies ?? []) out.push(...p.PolicyDocument.Statement);
  }
  for (const bp of Object.values(t.findResources("AWS::S3::BucketPolicy")) as any[]) {
    for (const s of bp.Properties.PolicyDocument.Statement) {
      if (s.Effect !== "Allow") continue;
      if (AUTO_DELETE.test(JSON.stringify(s.Principal).match(/"Fn::GetAtt":\["([^"]+)"/)?.[1] ?? "")) continue;
      out.push(s);
    }
  }
  return out.filter((s: any) => s.Effect === undefined || s.Effect === "Allow");
}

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

test("no IAM statement uses a wildcard action; jobs Get/Put/Update, API and night watch also Delete", () => {
  const t = synth({ bedrockModelId: "apac.example-model-v1:0", alertEmail: "alerts@example.test" });
  for (const s of allAllowStatements(t)) {
    for (const action of asList(s.Action)) assert.ok(!action.includes("*"), `wildcard action ${action}`);
  }
  const dynamo = (prefix: string) =>
    [...new Set(functionStatements(t, prefix).flatMap((s) => asList(s.Action)).filter((a) => a.startsWith("dynamodb:")))].sort();
  for (const job of ["WeatherJob", "PulseJob"]) {
    assert.deepEqual(dynamo(job), ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]);
  }
  for (const fn of ["ApiFunction", "NightWatchCheck"]) {
    assert.deepEqual(dynamo(fn), ["dynamodb:DeleteItem", "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]);
  }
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

test("SSM read is limited to the two source keys and the VAPID key, for the API and the night watch only", () => {
  const all = statements(synth());
  const ssm = all.filter((s) => asList(s.Action).includes("ssm:GetParameters"));
  assert.deepEqual(ssm.map((s) => s.Sid).sort(), ["ReadApiKeys", "ReadApiKeys", "ReadWebPushKey", "ReadWebPushKey"]);
  for (const s of ssm) {
    assert.deepEqual(asList(s.Action), ["ssm:GetParameters"]);
    const names = [...JSON.stringify(s.Resource).matchAll(/parameter\/foglink\/([a-z0-9-]+)/g)].map((m) => m[1]).sort();
    if (s.Sid === "ReadApiKeys") assert.deepEqual(names, ["aerodatabox-rapidapi-key", "railradar-api-key"]);
    else assert.deepEqual(names, ["vapid-private-key"]);
  }
});

test("three schedules (pulse, weather, keep-warm), flexible window off, bounded retries, each with its own role", () => {
  const t = synth();
  const schedules = t.findResources("AWS::Scheduler::Schedule");
  assert.equal(Object.keys(schedules).length, 3);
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
  assert.equal(roles.size, 3);
  // Keep-warm: every 5 minutes, the API function, with the warm-up event and no retries.
  const warm = Object.values(schedules).find((s) => (s as any).Properties.Name.endsWith("-warm")) as any;
  assert.ok(warm);
  assert.equal(warm.Properties.ScheduleExpression, "rate(5 minutes)");
  assert.equal(warm.Properties.Target.Input, JSON.stringify({ "foglink-warm": true }));
  assert.match(JSON.stringify(warm.Properties.Target.Arn), /ApiFunction/);
  assert.equal(warm.Properties.Target.RetryPolicy.MaximumRetryAttempts, 0);
});

test("functions log JSON and log groups keep two weeks", () => {
  const t = synth();
  t.resourcePropertiesCountIs(
    "AWS::Lambda::Function",
    { LoggingConfig: Match.objectLike({ LogFormat: "JSON", ApplicationLogLevel: "INFO" }) },
    4,
  );
  // Four functions and the night watch state machine.
  t.resourcePropertiesCountIs("AWS::Logs::LogGroup", { RetentionInDays: 14 }, 5);
});

test("budget and error alarms only with an alert email", () => {
  synth().resourceCountIs("AWS::Budgets::Budget", 0);
  const t = synth({ alertEmail: "alerts@example.test" });
  t.resourceCountIs("AWS::Budgets::Budget", 1);
  t.resourceCountIs("AWS::CloudWatch::Alarm", 4);
});

test("function roles carry no managed policies; each writes only to its own log group", () => {
  const t = synth();
  for (const [id, role] of Object.entries(t.findResources("AWS::IAM::Role"))) {
    if (AUTO_DELETE.test(id)) continue; // CDK's auto-delete provider (basic execution role), see README
    assert.equal((role as any).Properties.ManagedPolicyArns, undefined, id);
  }
  for (const fn of ["ApiFunction", "WeatherJob", "PulseJob", "NightWatchCheck"]) {
    const logs = functionStatements(t, fn).filter((s) => asList(s.Action).some((a) => a.startsWith("logs:")));
    assert.equal(logs.length, 1, fn);
    assert.match(JSON.stringify(logs[0].Resource), new RegExp(`${fn}Logs[A-Z0-9]+","Arn"`));
  }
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
  t.resourceCountIs("AWS::Lambda::Function", 6); // four functions, CDK's auto-delete and warm-up providers
  t.resourceCountIs("AWS::CloudWatch::Alarm", 4);
  const all = statements(t);
  assert.equal(byText(all, /ses:|scheduler:|iam:PassRole|watch-key/).length, 0);
  for (const fn of Object.values(t.findResources("AWS::Lambda::Function"))) {
    const env = JSON.stringify((fn as any).Properties.Environment ?? {});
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
  t.resourcePropertiesCountIs("AWS::Logs::LogGroup", { RetentionInDays: 14 }, 6);
  const withWatchEnv = Object.values(t.findResources("AWS::Lambda::Function")).filter((fn) => {
    const vars = (fn as any).Properties.Environment?.Variables ?? {};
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
  const t = synth({ ...WATCH, alertEmail: "alerts@example.test", bedrockModelId: "apac.example-model-v1:0" });
  const all = statements(t);
  for (const s of allAllowStatements(t)) {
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
  t.resourceCountIs("AWS::CloudWatch::Alarm", 7);
  t.hasResourceProperties("AWS::CloudWatch::Alarm", { Namespace: "AWS/SES", MetricName: "Send", Threshold: 150 });
});

test("schedule roles trust Scheduler through the schedule group ARN (as Scheduler requires)", () => {
  for (const role of Object.values(synth().findResources("AWS::IAM::Role"))) {
    const text = JSON.stringify((role as any).Properties.AssumeRolePolicyDocument);
    if (!text.includes("scheduler.amazonaws.com")) continue;
    assert.match(text, /schedule-group\/default/);
  }
});

test("HTTP API allows DELETE on the watch paths only, and the x-watch-token header", () => {
  const routeKeys = (t: Template) =>
    Object.values(t.findResources("AWS::ApiGatewayV2::Route")).map((r) => (r as any).Properties.RouteKey as string);
  const t = synth(WATCH);
  assert.deepEqual(routeKeys(t).filter((k) => k.startsWith("DELETE")).sort(), [
    "DELETE /api/v2/watch/{watchId}",
    "DELETE /api/watch/{watchId}",
  ]);
  const plain = synth();
  assert.deepEqual(routeKeys(plain).filter((k) => k.startsWith("DELETE")), ["DELETE /api/v2/watch/{watchId}"]);
  assert.deepEqual(routeKeys(plain).sort(), ["DELETE /api/v2/watch/{watchId}", "GET /api/{proxy+}", "POST /api/{proxy+}"]);
  plain.hasResourceProperties("AWS::ApiGatewayV2::Api", {
    CorsConfiguration: Match.objectLike({
      AllowHeaders: ["content-type", "x-watch-token"],
      AllowMethods: ["GET", "POST", "DELETE"],
    }),
  });
});

// ---------- SSM names: the code asks for exactly what the role may read ----------

/** Per function: the names in FOGLINK_SSM_PARAMETERS and the parameter names its role may ssm:GetParameters. */
function ssmByFunction(t: Template): { id: string; requested: string[]; granted: string[] }[] {
  const policies = Object.values(t.findResources("AWS::IAM::Policy")) as any[];
  return Object.entries(t.findResources("AWS::Lambda::Function")).map(([id, fn]: [string, any]) => {
    const vars = fn.Properties.Environment?.Variables ?? {};
    const requested = vars.FOGLINK_SSM_PREFIX ? String(vars.FOGLINK_SSM_PARAMETERS ?? "").split(",").filter(Boolean) : [];
    const role = fn.Properties.Role["Fn::GetAtt"][0];
    const granted = policies
      .filter((p) => p.Properties.Roles.some((r: any) => r.Ref === role))
      .flatMap((p) => p.Properties.PolicyDocument.Statement as Statement[])
      .filter((s) => asList(s.Action).includes("ssm:GetParameters"))
      .flatMap((s) => [...JSON.stringify(s.Resource).matchAll(/parameter\/foglink\/([a-z0-9-]+)/g)].map((m) => m[1]));
    return { id, requested: requested.sort(), granted: [...new Set(granted)].sort() };
  });
}

for (const [label, overrides] of [
  ["default", {}],
  ["watch", WATCH],
] as const) {
  test(`ssm (${label}): each function requests exactly the parameters its role may read`, () => {
    const all = ssmByFunction(synth(overrides));
    for (const { id, requested, granted } of all) assert.deepEqual(requested, granted, id);
    // Every function that may read a parameter says which ones in FOGLINK_SSM_PARAMETERS.
    const reading = all.filter((f) => f.granted.length > 0).map((f) => f.id.replace(/[A-F0-9]{8}$/, "")).sort();
    const expected = label === "watch" ? ["ApiFunction", "NightWatchCheck", "WatchCheck"] : ["ApiFunction", "NightWatchCheck"];
    assert.deepEqual(reading, expected);
    const api = all.find((f) => f.id.startsWith("ApiFunction"))!;
    const night = all.find((f) => f.id.startsWith("NightWatchCheck"))!;
    assert.deepEqual(night.requested, [...SOURCE_KEY_PARAMETERS, ...WEBPUSH_KEY_PARAMETERS].sort());
    assert.deepEqual(
      api.requested,
      [...SOURCE_KEY_PARAMETERS, ...WEBPUSH_KEY_PARAMETERS, ...(label === "watch" ? WATCH_KEY_PARAMETERS : [])].sort(),
    );
    if (label === "watch") {
      const watcher = all.find((f) => f.id.startsWith("WatchCheck"))!;
      assert.deepEqual(watcher.requested, [...SOURCE_KEY_PARAMETERS, ...WATCH_KEY_PARAMETERS].sort());
    }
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
  assert.deepEqual(block("WEBPUSH_PARAMETERS"), [...WEBPUSH_KEY_PARAMETERS]);
});

// ---------- v2: media bucket, documents, speech, transcription ----------

test("media bucket: private, S3-encrypted, SSL only, unversioned, short lifecycles, deleted with the stack", () => {
  const t = synth();
  t.resourceCountIs("AWS::S3::Bucket", 2); // media and site
  t.hasResource("AWS::S3::Bucket", {
    DeletionPolicy: "Delete",
    Properties: Match.objectLike({
      PublicAccessBlockConfiguration: {
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      },
      BucketEncryption: {
        ServerSideEncryptionConfiguration: [{ ServerSideEncryptionByDefault: { SSEAlgorithm: "AES256" } }],
      },
      LifecycleConfiguration: {
        Rules: Match.arrayWith([
          Match.objectLike({ Prefix: "voice/", ExpirationInDays: 1, Status: "Enabled" }),
          Match.objectLike({ Prefix: "speak/", ExpirationInDays: 7, Status: "Enabled" }),
          Match.objectLike({ AbortIncompleteMultipartUpload: { DaysAfterInitiation: 1 }, Status: "Enabled" }),
        ]),
      },
    }),
  });
  const bucket = Object.entries(t.findResources("AWS::S3::Bucket")).find(([id]) => id.startsWith("MediaBucket"))![1] as any;
  assert.equal(bucket.Properties.VersioningConfiguration, undefined);
  t.hasResourceProperties("AWS::S3::BucketPolicy", {
    PolicyDocument: {
      Statement: Match.arrayWith([
        Match.objectLike({ Effect: "Deny", Action: "s3:*", Condition: { Bool: { "aws:SecureTransport": "false" } } }),
      ]),
    },
  });
  t.resourceCountIs("Custom::S3AutoDeleteObjects", 2); // media and site buckets
  // The bucket name reaches the API and the night watch check.
  const withBucket = Object.values(t.findResources("AWS::Lambda::Function")).filter(
    (fn: any) => fn.Properties.Environment?.Variables?.FOGLINK_MEDIA_BUCKET,
  );
  assert.equal(withBucket.length, 2);
});

test("API media statements: Textract and Polly on *, Transcribe on foglink-voice-*, S3 on voice/ and speak/ only", () => {
  const t = synth();
  const api = functionStatements(t, "ApiFunction");
  const bySid = (sid: string) => {
    const found = api.filter((s) => s.Sid === sid);
    assert.equal(found.length, 1, sid);
    return found[0];
  };
  const docs = bySid("ReadDocuments");
  assert.deepEqual(asList(docs.Action), ["textract:DetectDocumentText"]);
  assert.deepEqual(docs.Resource, "*");
  const speak = bySid("Speak");
  assert.deepEqual(asList(speak.Action), ["polly:SynthesizeSpeech"]);
  assert.deepEqual(speak.Resource, "*");
  const tr = bySid("Transcribe");
  assert.deepEqual(asList(tr.Action).sort(), [
    "transcribe:DeleteTranscriptionJob",
    "transcribe:GetTranscriptionJob",
    "transcribe:StartTranscriptionJob",
  ]);
  const trText = JSON.stringify(tr.Resource);
  assert.match(trText, /:transcribe:ap-south-1:111111111111:transcription-job\/foglink-voice-\*"/);
  assert.ok(!Array.isArray(tr.Resource) || tr.Resource.length === 1);
  const media = bySid("MediaObjects");
  assert.deepEqual(asList(media.Action).sort(), ["s3:DeleteObject", "s3:GetObject", "s3:PutObject"]);
  const resources = asList(media.Resource as any).map((r) => JSON.stringify(r));
  assert.equal(resources.length, 2);
  assert.match(resources[0], /MediaBucket[A-Z0-9]+","Arn"\]},"\/voice\/\*"/);
  assert.match(resources[1], /MediaBucket[A-Z0-9]+","Arn"\]},"\/speak\/\*"/);
  // No other S3 access for any function role, and no media services outside the API.
  const s3 = statements(t).filter((s) => asList(s.Action).some((a) => a.startsWith("s3:")));
  assert.deepEqual(s3.map((s) => s.Sid), ["MediaObjects"]);
  const media2 = statements(t).filter((s) => asList(s.Action).some((a) => /^(textract|polly|transcribe):/.test(a)));
  assert.equal(media2.length, 3);
});

// ---------- v2: night watch (Step Functions) ----------

test("night watch check: handler, size, env, and no text model, document, speech or transcription access", () => {
  const t = synth({ bedrockModelId: "apac.example-model-v1:0", vapidSubject: "mailto:ops@example.test" });
  t.hasResourceProperties("AWS::Lambda::Function", {
    Handler: "foglink.v2.nightwatch.check_handler",
    MemorySize: 512,
    Timeout: 60,
    Environment: {
      Variables: Match.objectLike({
        FOGLINK_STORE: "dynamodb",
        FOGLINK_SSM_PREFIX: "/foglink",
        FOGLINK_PULSE_AIRPORTS: "DEL",
        FOGLINK_MEDIA_BUCKET: Match.anyValue(),
        FOGLINK_VAPID_SUBJECT: "mailto:ops@example.test",
      }),
    },
  });
  const actions = functionStatements(t, "NightWatchCheck").flatMap((s) => asList(s.Action));
  for (const a of actions) assert.ok(!/^(textract|polly|transcribe|bedrock|s3|states):/.test(a), a);
  const env = (Object.entries(t.findResources("AWS::Lambda::Function")).find(([id]) => id.startsWith("NightWatchCheck"))![1] as any)
    .Properties.Environment.Variables;
  assert.equal(env.BEDROCK_MODEL_ID, undefined);
  // Default subject when the context value is unset.
  synth().hasResourceProperties("AWS::Lambda::Function", {
    Handler: "foglink.v2.nightwatch.check_handler",
    Environment: { Variables: Match.objectLike({ FOGLINK_VAPID_SUBJECT: "mailto:alerts@example.invalid" }) },
  });
});

test("night watch state machine: Standard, Check -> Done? -> Wait (SecondsPath) or Ended, errors retry later, 10-day timeout, ERROR logs", () => {
  const t = synth();
  t.resourceCountIs("AWS::StepFunctions::StateMachine", 1);
  t.hasResourceProperties("AWS::StepFunctions::StateMachine", {
    StateMachineName: "Test-night-watch",
    StateMachineType: "STANDARD",
    TracingConfiguration: { Enabled: false },
    LoggingConfiguration: Match.objectLike({ Level: "ERROR", IncludeExecutionData: false }),
  });
  const sm = Object.values(t.findResources("AWS::StepFunctions::StateMachine"))[0] as any;
  const parts = sm.Properties.DefinitionString["Fn::Join"][1] as unknown[];
  const def = JSON.parse(parts.map((p) => (typeof p === "string" ? p : "X")).join(""));
  assert.equal(def.StartAt, "Check");
  assert.equal(def.TimeoutSeconds, 10 * 24 * 3600);
  const { Check, Wait, "Done?": done, Ended, RetryLater } = def.States;
  assert.equal(def.States.Failed, undefined); // no path ends the run silently on an error
  assert.equal(Check.Type, "Task");
  assert.match(Check.Resource, /:states:::lambda:invoke$/);
  assert.deepEqual(Check.Parameters.Payload, { "watchId.$": "$.watchId" });
  assert.equal(Check.OutputPath, "$.Payload");
  assert.equal(Check.Next, "Done?");
  assert.equal(Check.Retry.length, 1);
  assert.equal(Check.Retry[0].MaxAttempts, 2);
  assert.equal(Check.Retry[0].BackoffRate, 2);
  assert.ok(Check.Retry[0].ErrorEquals.every((e: string) => e.startsWith("Lambda.")));
  assert.deepEqual(Check.Catch, [{ ErrorEquals: ["States.ALL"], ResultPath: "$.error", Next: "RetryLater" }]);
  assert.deepEqual(RetryLater, { Type: "Wait", Seconds: 600, Next: "Check" });
  assert.equal(done.Type, "Choice");
  assert.deepEqual(done.Choices, [{ Variable: "$.done", BooleanEquals: true, Next: "Ended" }]);
  assert.equal(done.Default, "Wait");
  assert.equal(Ended.Type, "Succeed");
  assert.deepEqual(Wait, { Type: "Wait", SecondsPath: "$.waitSeconds", Next: "Check" });
  t.hasResourceProperties("AWS::Logs::LogGroup", {
    LogGroupName: "/aws/vendedlogs/states/Test-night-watch",
    RetentionInDays: 14,
  });
  // The state machine's role may invoke the check function only.
  const smRole = sm.Properties.RoleArn["Fn::GetAtt"][0];
  const smStatements = (Object.values(t.findResources("AWS::IAM::Policy")) as any[])
    .filter((p) => p.Properties.Roles.some((r: any) => r.Ref === smRole))
    .flatMap((p) => p.Properties.PolicyDocument.Statement as Statement[]);
  const invoke = smStatements.filter((s) => asList(s.Action).includes("lambda:InvokeFunction"));
  assert.equal(invoke.length, 1);
  assert.match(JSON.stringify(invoke[0].Resource), /NightWatchCheck[A-Z0-9]+","Arn"/);
  assert.ok(!JSON.stringify(invoke[0].Resource).includes("ApiFunction"));
});

test("night watch: the API starts only this state machine and stops or reads only its executions", () => {
  const t = synth();
  const api = functionStatements(t, "ApiFunction");
  const start = api.filter((s) => s.Sid === "StartNightWatch");
  assert.equal(start.length, 1);
  assert.deepEqual(asList(start[0].Action), ["states:StartExecution"]);
  assert.match(JSON.stringify(start[0].Resource), /^\{"Ref":"NightWatch[A-Z0-9]+"\}$/);
  const stop = api.filter((s) => s.Sid === "StopNightWatch");
  assert.equal(stop.length, 1);
  assert.deepEqual(asList(stop[0].Action).sort(), ["states:DescribeExecution", "states:StopExecution"]);
  assert.match(JSON.stringify(stop[0].Resource), /:states:ap-south-1:111111111111:execution:Test-night-watch:\*"/);
  // Nothing else may use Step Functions.
  const states = statements(t).filter((s) => asList(s.Action).some((a) => a.startsWith("states:")));
  assert.equal(states.length, 2);
  const apiFn = Object.entries(t.findResources("AWS::Lambda::Function")).find(([id]) => id.startsWith("ApiFunction"))![1] as any;
  assert.match(JSON.stringify(apiFn.Properties.Environment.Variables.FOGLINK_NIGHTWATCH_ARN), /^\{"Ref":"NightWatch[A-Z0-9]+"\}$/);
});

test("night watch: failed-executions alarm (1 or more in an hour) to the alert topic", () => {
  synth().resourceCountIs("AWS::CloudWatch::Alarm", 0);
  const t = synth({ alertEmail: "alerts@example.test" });
  t.hasResourceProperties("AWS::CloudWatch::Alarm", {
    Namespace: "AWS/States",
    MetricName: "ExecutionsFailed",
    Statistic: "Sum",
    Period: 3600,
    Threshold: 1,
    ComparisonOperator: "GreaterThanOrEqualToThreshold",
    AlarmActions: [{ Ref: Match.stringLikeRegexp("^Alarms") }],
  });
});


test("RailRadar allowances come from context, on the API and the night watch only", () => {
  const plain = synth();
  for (const fn of Object.values(plain.findResources("AWS::Lambda::Function"))) {
    assert.ok(!JSON.stringify((fn as any).Properties.Environment ?? {}).includes("FOGLINK_RAILRADAR_"));
  }
  const raised = synth({ railradarLimits: { monthly: 9000, daily: 400, perClient: 60, perWatch: 50 } });
  const withEnv = Object.entries(raised.findResources("AWS::Lambda::Function")).filter(([, fn]) =>
    JSON.stringify((fn as any).Properties.Environment ?? {}).includes("FOGLINK_RAILRADAR_DAILY"),
  );
  assert.deepEqual(withEnv.map(([id]) => id.replace(/[0-9A-F]{8}$/, "")).sort(), ["ApiFunction", "NightWatchCheck"]);
  const vars = (withEnv[0][1] as any).Properties.Environment.Variables;
  assert.equal(vars.FOGLINK_RAILRADAR_MONTHLY, "9000");
  assert.equal(vars.FOGLINK_RAILRADAR_PER_CLIENT, "60");
});


test("warm-up on deploy: invokes only the API function with the warm event, asynchronously", () => {
  const t = synth();
  const res = Object.values(t.findResources("Custom::AWS")) as any[];
  assert.equal(res.length, 1);
  const create = JSON.stringify(res[0].Properties.Create);
  assert.match(create, /\\"action\\":\\"invoke\\"/);
  assert.match(create, /foglink-warm/);
  assert.match(create, /Event/);
  const invoke = statements(t).filter((s) => asList(s.Action).includes("lambda:InvokeFunction"));
  const fromCustom = invoke.filter((s) => JSON.stringify(s.Resource).includes("ApiFunction"));
  assert.ok(fromCustom.length >= 1);
  for (const s of fromCustom) assert.doesNotMatch(JSON.stringify(s.Resource), /\*/);
});


// ---------- the web app on S3 and CloudFront ----------

test("site: private bucket, no website hosting, CloudFront with origin access control", () => {
  const t = synth();
  const [, site] = Object.entries(t.findResources("AWS::S3::Bucket")).find(([id]) => id.startsWith("SiteBucket")) as [string, any];
  assert.deepEqual(site.Properties.PublicAccessBlockConfiguration, {
    BlockPublicAcls: true, BlockPublicPolicy: true, IgnorePublicAcls: true, RestrictPublicBuckets: true,
  });
  assert.equal(site.Properties.WebsiteConfiguration, undefined);
  assert.equal(site.Properties.BucketEncryption.ServerSideEncryptionConfiguration[0].ServerSideEncryptionByDefault.SSEAlgorithm, "AES256");
  t.resourceCountIs("AWS::CloudFront::OriginAccessControl", 1);
  const dist = Object.values(t.findResources("AWS::CloudFront::Distribution"))[0] as any;
  const cfg = dist.Properties.DistributionConfig;
  assert.equal(cfg.DefaultRootObject, "index.html");
  assert.equal(cfg.HttpVersion, "http2and3");
  assert.equal(cfg.PriceClass, "PriceClass_200");
  assert.equal(cfg.DefaultCacheBehavior.ViewerProtocolPolicy, "redirect-to-https");
  assert.equal(cfg.DefaultCacheBehavior.Compress, true);
  assert.deepEqual(cfg.CustomErrorResponses.map((e: any) => [e.ErrorCode, e.ResponseCode, e.ResponsePagePath]), [
    [403, 404, "/404.html"],
    [404, 404, "/404.html"],
  ]);
  assert.equal(cfg.DefaultCacheBehavior.FunctionAssociations[0].EventType, "viewer-request");
  // Only CloudFront (this distribution) may read the site bucket, over TLS.
  const policy = Object.values(t.findResources("AWS::S3::BucketPolicy")).map((p: any) => JSON.stringify(p.Properties)).find((p) => p.includes("cloudfront.amazonaws.com"));
  assert.ok(policy && policy.includes("AWS:SourceArn") && policy.includes("s3:GetObject"));
  assert.match(JSON.stringify(Object.values(t.findResources("AWS::S3::BucketPolicy"))), /aws:SecureTransport/);
});

test("site: security headers as the app sets them, CSP names this stack's API, cache follows the files", () => {
  const t = synth();
  const policy = (Object.values(t.findResources("AWS::CloudFront::ResponseHeadersPolicy"))[0] as any).Properties.ResponseHeadersPolicyConfig;
  const csp = JSON.stringify(policy.SecurityHeadersConfig.ContentSecurityPolicy.ContentSecurityPolicy);
  assert.match(csp, /connect-src 'self' /);
  assert.match(csp, /HttpApi/); // the API URL is a reference to the stack's own HttpApi, not a fixed string
  assert.match(csp, /media-src 'self' blob: /);
  assert.match(csp, /frame-ancestors 'none'/);
  assert.equal(policy.SecurityHeadersConfig.FrameOptions.FrameOption, "DENY");
  assert.equal(policy.SecurityHeadersConfig.ReferrerPolicy.ReferrerPolicy, "strict-origin-when-cross-origin");
  assert.equal(policy.SecurityHeadersConfig.StrictTransportSecurity.AccessControlMaxAgeSec, 365 * 24 * 3600);
  assert.ok(policy.SecurityHeadersConfig.ContentTypeOptions.Override);
  const custom = Object.fromEntries(policy.CustomHeadersConfig.Items.map((h: any) => [h.Header, h.Value]));
  assert.match(custom["Permissions-Policy"], /microphone=\(self\)/);
  assert.equal(custom["Cross-Origin-Opener-Policy"], "same-origin");
  const cache = (Object.values(t.findResources("AWS::CloudFront::CachePolicy"))[0] as any).Properties.CachePolicyConfig;
  assert.equal(cache.MinTTL, 0);
  for (const key of ["SiteUrl", "SiteBucketName", "DistributionId"]) t.hasOutput(key, {});
});

test("site router: receiver page, folders and extensionless paths", () => {
  const { ROUTER_CODE } = require("../lib/site");
  // eslint-disable-next-line no-new-func
  const handler = new Function(`${ROUTER_CODE}; return handler;`)();
  const route = (uri: string) => handler({ request: { uri } }).uri;
  assert.equal(route("/t/abc123"), "/t/index.html");
  assert.equal(route("/t/abc123/"), "/t/index.html");
  assert.equal(route("/t/"), "/t/index.html");
  assert.equal(route("/"), "/index.html");
  assert.equal(route("/how/"), "/how/index.html");
  assert.equal(route("/how"), "/how/index.html");
  assert.equal(route("/_next/static/chunks/app.js"), "/_next/static/chunks/app.js");
  assert.equal(route("/sw.js"), "/sw.js");
  assert.equal(route("/manifest.webmanifest"), "/manifest.webmanifest");
});

test("text model: Nova Lite through its APAC profile, foundation model only in the regions the profile routes to", () => {
  const t = synth({ bedrockModelId: "apac.amazon.nova-lite-v1:0" });
  const fn = Object.values(t.findResources("AWS::Lambda::Function")).find(
    (f: any) => f.Properties.Environment?.Variables?.BEDROCK_MODEL_ID,
  ) as any;
  assert.equal(fn.Properties.Environment.Variables.BEDROCK_MODEL_ID, "apac.amazon.nova-lite-v1:0");
  const bedrock = statements(t).filter((s) => asList(s.Action).some((a) => a.startsWith("bedrock:")));
  const text = JSON.stringify(bedrock);
  assert.match(text, /inference-profile\/apac\.amazon\.nova-lite-v1:0/);
  for (const region of ["ap-south-1", "ap-southeast-1", "ap-southeast-2", "ap-northeast-1", "ap-northeast-2", "ap-northeast-3"]) {
    assert.ok(text.includes(`bedrock:${region}::foundation-model/amazon.nova-lite-v1:0`), region);
  }
  assert.ok(!text.includes("bedrock:*::foundation-model"), "no wildcard region for a known profile");
  assert.match(text, /bedrock:InferenceProfileArn/);
});

test("conversation model: Nova Pro env and its own profile statements next to the reader's", () => {
  const t = synth({ bedrockModelId: "apac.amazon.nova-lite-v1:0", bedrockChatModelId: "apac.amazon.nova-pro-v1:0" });
  const fn = Object.values(t.findResources("AWS::Lambda::Function")).find(
    (f: any) => f.Properties.Environment?.Variables?.BEDROCK_CHAT_MODEL_ID,
  ) as any;
  assert.equal(fn.Properties.Environment.Variables.BEDROCK_CHAT_MODEL_ID, "apac.amazon.nova-pro-v1:0");
  const text = JSON.stringify(statements(t).filter((s) => asList(s.Action).some((a) => a.startsWith("bedrock:"))));
  assert.match(text, /inference-profile\/apac\.amazon\.nova-pro-v1:0/);
  assert.match(text, /bedrock:ap-northeast-3::foundation-model\/amazon\.nova-pro-v1:0/);
  assert.match(text, /inference-profile\/apac\.amazon\.nova-lite-v1:0/);
  assert.ok(!text.includes("bedrock:*::foundation-model"));
});

test("conversation with Ergo (global profile) and Nova Pro fallback: env and only-through-profile access", () => {
  const t = synth({
    bedrockModelId: "apac.amazon.nova-lite-v1:0",
    bedrockChatModelId: "global.amazon.ergo-1.0",
    bedrockChatFallbackModelId: "apac.amazon.nova-pro-v1:0",
  });
  const fn = Object.values(t.findResources("AWS::Lambda::Function")).find(
    (f: any) => f.Properties.Environment?.Variables?.BEDROCK_CHAT_MODEL_ID,
  ) as any;
  assert.equal(fn.Properties.Environment.Variables.BEDROCK_CHAT_MODEL_ID, "global.amazon.ergo-1.0");
  assert.equal(fn.Properties.Environment.Variables.BEDROCK_CHAT_FALLBACK_MODEL_ID, "apac.amazon.nova-pro-v1:0");
  const bedrock = statements(t).filter((s) => asList(s.Action).some((a) => a.startsWith("bedrock:")));
  const text = JSON.stringify(bedrock);
  assert.match(text, /inference-profile\/global\.amazon\.ergo-1\.0/);
  assert.match(text, /bedrock:::foundation-model\/amazon\.ergo-1\.0/);
  const ergo = bedrock.filter((s) => JSON.stringify(s.Resource).includes("foundation-model/amazon.ergo-1.0"));
  assert.ok(ergo.length && ergo.every((s) => JSON.stringify(s.Condition ?? {}).includes("bedrock:InferenceProfileArn")));
  assert.match(text, /inference-profile\/apac\.amazon\.nova-pro-v1:0/);
});
