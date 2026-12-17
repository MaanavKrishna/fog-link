import assert from "node:assert/strict";
import { test } from "node:test";
import { App } from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { type FogLinkConfig, FogLinkStack } from "../lib/foglink-stack";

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
    DefaultRouteSettings: { ThrottlingRateLimit: 10, ThrottlingBurstLimit: 20 },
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
