import { Annotations, CfnOutput, Duration, RemovalPolicy, Stack, type StackProps } from "aws-cdk-lib";
import * as apigw from "aws-cdk-lib/aws-apigatewayv2";
import { HttpLambdaIntegration } from "aws-cdk-lib/aws-apigatewayv2-integrations";
import * as budgets from "aws-cdk-lib/aws-budgets";
import * as cloudwatch from "aws-cdk-lib/aws-cloudwatch";
import * as cwActions from "aws-cdk-lib/aws-cloudwatch-actions";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as scheduler from "aws-cdk-lib/aws-scheduler";
import * as sns from "aws-cdk-lib/aws-sns";
import * as subs from "aws-cdk-lib/aws-sns-subscriptions";
import type { Construct } from "constructs";
import { textModelStatements } from "./bedrock";
import { backendCode, DATA_DIR_IN_BUNDLE } from "./bundle";
import { SOURCE_KEY_PARAMETERS, WATCH_KEY_PARAMETERS, WEBPUSH_KEY_PARAMETERS } from "./parameters";
import { addSite } from "./site";
import { addMediaBucket, addNightWatch, grantMedia, grantNightWatchControl } from "./v2";
import * as cr from "aws-cdk-lib/custom-resources";
import { addWatch, sesMetric, validateWatchConfig, type WatchConfig, type WatchResources } from "./watch";

export interface FogLinkConfig {
  /** Browser origins allowed to call the API, no wildcard. */
  readonly corsOrigins: string[];
  readonly weatherAirports: string;
  readonly pulseAirports: string;
  /** adsb.fi snapshot schedule on or off (their terms: personal, non-commercial; a public demo needs their OK). */
  readonly pulseEnabled: boolean;
  /** SSM path prefix of the two SecureString keys. */
  readonly ssmPrefix: string;
  /** Customer managed KMS key of the SSM parameters, if they do not use the default aws/ssm key. */
  readonly ssmKmsKeyArn?: string;
  /** Text model or inference profile id. Unset: no text model, and no Bedrock permission. */
  readonly bedrockModelId?: string;
  /** Text model for the trip conversation (POST /api/v2/chat), e.g. apac.amazon.nova-pro-v1:0. */
  readonly bedrockChatModelId?: string;
  /** Second model for the conversation when the first fails, e.g. apac.amazon.nova-pro-v1:0. */
  readonly bedrockChatFallbackModelId?: string;
  /** Monthly budget in USD. */
  readonly budgetUsd: number;
  /** Address for the budget and error alarm emails. Unset: no budget and no alarm emails. */
  readonly alertEmail?: string;
  /** "Watch my trip" (watch table, schedule group, watcher function, SES). Off by default. */
  readonly watchEnabled?: boolean;
  /** Required when watchEnabled: see lib/watch.ts. */
  readonly watch?: Partial<WatchConfig>;
  /** VAPID subject (a mailto: or https: URL) the night watch puts in web push requests. */
  readonly vapidSubject?: string;
  /** RailRadar allowances (calls), raised without a code change; unset keeps the backend defaults. */
  readonly railradarLimits?: { monthly?: number; daily?: number; perClient?: number; perWatch?: number };
}

export const DEFAULT_VAPID_SUBJECT = "mailto:alerts@example.invalid";

/** HTTP API default-route throttle. See README "Limits" for why these numbers. */
export const API_THROTTLE = { rateLimit: 25, burstLimit: 50 };

export class FogLinkStack extends Stack {
  constructor(scope: Construct, id: string, config: FogLinkConfig, props?: StackProps) {
    super(scope, id, props);

    if (config.corsOrigins.length === 0 || config.corsOrigins.some((o) => o.includes("*"))) {
      throw new Error("corsOrigins must list explicit origins, with no wildcard");
    }

    // ---------- cache table ----------
    // Caches, monthly API budgets and pulse history. Everything in it can be rebuilt, so: on-demand, no
    // point-in-time recovery, and DESTROY on stack delete (a hackathon stack). Encrypted with the DynamoDB-owned key.
    const table = new dynamodb.TableV2(this, "Cache", {
      partitionKey: { name: "pk", type: dynamodb.AttributeType.STRING },
      billing: dynamodb.Billing.onDemand(),
      encryption: dynamodb.TableEncryptionV2.dynamoOwnedKey(),
      timeToLiveAttribute: "expires_at",
      pointInTimeRecoverySpecification: { pointInTimeRecoveryEnabled: false },
      removalPolicy: RemovalPolicy.DESTROY,
    });

    // ---------- functions ----------
    const code = backendCode({});
    const baseEnv: Record<string, string> = {
      FOGLINK_STORE: "dynamodb",
      FOGLINK_TABLE: table.tableName,
      FOGLINK_DATA_DIR: DATA_DIR_IN_BUNDLE,
    };

    const makeFunction = (
      name: string,
      handler: string,
      opts: {
        memoryMB: number;
        timeout: Duration;
        env: Record<string, string>;
        description: string;
        functionName?: string;
      },
    ): lambda.Function => {
      const logGroup = new logs.LogGroup(this, `${name}Logs`, {
        retention: logs.RetentionDays.TWO_WEEKS,
        removalPolicy: RemovalPolicy.DESTROY,
      });
      // Own role instead of the AWSLambdaBasicExecutionRole managed policy (logs on every resource):
      // this function may write to its own log group only.
      const role = new iam.Role(this, `${name}Role`, {
        description: `${opts.description}: execution role`,
        assumedBy: new iam.ServicePrincipal("lambda.amazonaws.com"),
      });
      logGroup.grantWrite(role);
      return new lambda.Function(this, name, {
        role,
        functionName: opts.functionName,
        description: opts.description,
        runtime: lambda.Runtime.PYTHON_3_12,
        architecture: lambda.Architecture.ARM_64,
        code,
        handler,
        memorySize: opts.memoryMB,
        timeout: opts.timeout,
        environment: { ...baseEnv, ...opts.env },
        logGroup,
        loggingFormat: lambda.LoggingFormat.JSON,
        applicationLogLevelV2: lambda.ApplicationLogLevel.INFO,
        systemLogLevelV2: lambda.SystemLogLevel.WARN,
      });
    };

    // ---------- media bucket (voice clips, transcripts, spoken answers) ----------
    const mediaBucket = addMediaBucket(this);

    // RailRadar allowances from context, for the API and the night watch (backend reads FOGLINK_RAILRADAR_*).
    const limits = config.railradarLimits ?? {};
    const railradarEnv: Record<string, string> = Object.fromEntries(
      (
        [
          ["FOGLINK_RAILRADAR_MONTHLY", limits.monthly],
          ["FOGLINK_RAILRADAR_DAILY", limits.daily],
          ["FOGLINK_RAILRADAR_PER_CLIENT", limits.perClient],
          ["FOGLINK_RAILRADAR_PER_WATCH", limits.perWatch],
        ] as const
      )
        .filter(([, v]) => v !== undefined && Number.isInteger(v) && v > 0)
        .map(([k, v]) => [k, String(v)]),
    );
    const apiEnv: Record<string, string> = {
      ...railradarEnv,
      FOGLINK_SSM_PREFIX: config.ssmPrefix,
      // Exactly the parameters the role may read (ReadApiKeys, ReadWebPushKey, and ReadWatchKeys with the watch);
      // the backend requests only these. Set again below once the watch is known.
      FOGLINK_SSM_PARAMETERS: [...SOURCE_KEY_PARAMETERS, ...WEBPUSH_KEY_PARAMETERS].join(","),
      FOGLINK_CORS_ORIGINS: config.corsOrigins.join(","),
      // The API serves the pulse only for the airports the pulse job polls.
      FOGLINK_PULSE_AIRPORTS: config.pulseAirports,
      // No interactive API docs on the public endpoint.
      FOGLINK_DOCS: "0",
      FOGLINK_MEDIA_BUCKET: mediaBucket.bucketName,
    };
    if (config.bedrockModelId) apiEnv.BEDROCK_MODEL_ID = config.bedrockModelId;
    if (config.bedrockChatModelId) apiEnv.BEDROCK_CHAT_MODEL_ID = config.bedrockChatModelId;
    if (config.bedrockChatFallbackModelId) apiEnv.BEDROCK_CHAT_FALLBACK_MODEL_ID = config.bedrockChatFallbackModelId;

    // One outside call can take up to 11 s (3 s connect + 8 s read, no retries), so 25 s leaves room for a few:
    // long enough for that, still under the HTTP API's 30 s integration limit.
    const apiFn = makeFunction("ApiFunction", "foglink.api.lambda_handler.handler", {
      memoryMB: 512,
      timeout: Duration.seconds(25),
      env: apiEnv,
      description: "Fog Link API (FastAPI via Mangum)",
    });
    // Refreshes reports and forecasts for the airport set: two outside calls at most, 12 s each.
    const weatherFn = makeFunction("WeatherJob", "foglink.jobs.weather_handler", {
      memoryMB: 256,
      timeout: Duration.seconds(60),
      env: { FOGLINK_WEATHER_AIRPORTS: config.weatherAirports },
      description: "Fog Link job: refresh airport weather every 5 minutes",
    });
    // One adsb.fi call per airport, at most one a second.
    const pulseFn = makeFunction("PulseJob", "foglink.jobs.pulse_handler", {
      memoryMB: 256,
      timeout: Duration.seconds(30),
      env: { FOGLINK_PULSE_AIRPORTS: config.pulseAirports },
      description: "Fog Link job: one adsb.fi snapshot a minute",
    });

    // Night watch check: one re-check of one watched trip, called by the NightWatch state machine.
    const nightWatchCheckFn = makeFunction("NightWatchCheck", "foglink.v2.nightwatch.check_handler", {
      memoryMB: 512,
      timeout: Duration.seconds(60),
      env: {
        FOGLINK_SSM_PREFIX: config.ssmPrefix,
        FOGLINK_SSM_PARAMETERS: [...SOURCE_KEY_PARAMETERS, ...WEBPUSH_KEY_PARAMETERS].join(","),
        FOGLINK_PULSE_AIRPORTS: config.pulseAirports,
        FOGLINK_MEDIA_BUCKET: mediaBucket.bucketName,
        FOGLINK_VAPID_SUBJECT: config.vapidSubject ?? DEFAULT_VAPID_SUBJECT,
        ...railradarEnv,
      },
      description: "Fog Link night watch: re-check one watched trip and push what changed",
    });

    // Jobs run again on the next tick, so Lambda's own async retries are off.
    for (const fn of [weatherFn, pulseFn]) {
      fn.configureAsyncInvoke({ retryAttempts: 0, maxEventAge: Duration.minutes(2) });
    }

    // ---------- least-privilege permissions ----------
    // The store uses GetItem, PutItem and UpdateItem only (backend/src/foglink/store/dynamo.py).
    // The API and the night watch check also delete (the store's delete(): night watches and v2 records).
    for (const fn of [weatherFn, pulseFn]) {
      table.grant(fn, "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem");
    }
    for (const fn of [apiFn, nightWatchCheckFn]) {
      table.grant(fn, "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem");
    }

    // Only the API reads the two keys (backend/src/foglink/secrets.py). Parameters are created out of band.
    const prefix = config.ssmPrefix.replace(/\/+$/, "");
    const parameterArns = SOURCE_KEY_PARAMETERS.map(
      (name) => `arn:${this.partition}:ssm:${this.region}:${this.account}:parameter${prefix}/${name}`,
    );
    const grantApiKeys = (fn: lambda.Function): void => {
      fn.addToRolePolicy(
        new iam.PolicyStatement({ sid: "ReadApiKeys", actions: ["ssm:GetParameters"], resources: parameterArns }),
      );
      // The default aws/ssm key needs no IAM grant (its key policy allows use through SSM in the account).
      // A customer managed key does: decrypt only through SSM in this region.
      if (config.ssmKmsKeyArn) {
        fn.addToRolePolicy(
          new iam.PolicyStatement({
            sid: "DecryptApiKeys",
            actions: ["kms:Decrypt"],
            resources: [config.ssmKmsKeyArn],
            conditions: { StringEquals: { "kms:ViaService": `ssm.${this.region}.amazonaws.com` } },
          }),
        );
      }
    };
    grantApiKeys(apiFn);
    grantApiKeys(nightWatchCheckFn);

    // Web push VAPID key: the API (subscribe, test push) and the night watch check (sends the pushes).
    const webPushKeyArns = WEBPUSH_KEY_PARAMETERS.map(
      (name) => `arn:${this.partition}:ssm:${this.region}:${this.account}:parameter${prefix}/${name}`,
    );
    for (const fn of [apiFn, nightWatchCheckFn]) {
      fn.addToRolePolicy(
        new iam.PolicyStatement({ sid: "ReadWebPushKey", actions: ["ssm:GetParameters"], resources: webPushKeyArns }),
      );
    }

    // Documents, speech, transcription and the media objects: the API only.
    grantMedia(this, apiFn, mediaBucket);

    // ---------- night watch (Step Functions) ----------
    const nightWatch = addNightWatch(this, nightWatchCheckFn);
    apiFn.addEnvironment("FOGLINK_NIGHTWATCH_ARN", nightWatch.stateMachine.stateMachineArn);
    grantNightWatchControl(apiFn, nightWatch);

    // Only the API may call the text model, and only that one model.
    const models = [config.bedrockModelId, config.bedrockChatModelId, config.bedrockChatFallbackModelId].filter(
      (m): m is string => Boolean(m),
    );
    [...new Set(models)].forEach((modelId, i) => {
      // Statement ids stay unique when several models are set.
      for (const statement of textModelStatements(this, modelId, i === 0 ? "" : `Chat${i}`)) {
        apiFn.addToRolePolicy(statement);
      }
    });

    // ---------- "Watch my trip" (off unless watchEnabled) ----------
    let watch: WatchResources | undefined;
    if (config.watchEnabled) {
      const watchConfig = validateWatchConfig(config.watch ?? {});
      if (!config.corsOrigins.includes(watchConfig.publicBaseUrl)) {
        Annotations.of(this).addWarningV2(
          "foglink:watch-origin-not-in-cors",
          `publicBaseUrl ${watchConfig.publicBaseUrl} is not in corsOrigins: the confirm and stop pages could not call the API.`,
        );
      }
      watch = addWatch(this, {
        config: watchConfig,
        ssmPrefix: config.ssmPrefix,
        apiFn,
        makeFunction,
        // No BEDROCK_MODEL_ID: the watcher uses the template text, and has no Bedrock permission.
        assessEnv: {
          FOGLINK_SSM_PREFIX: config.ssmPrefix,
          FOGLINK_SSM_PARAMETERS: SOURCE_KEY_PARAMETERS.join(","),
          FOGLINK_PULSE_AIRPORTS: config.pulseAirports,
        },
        grantCache: (fn) => table.grant(fn, "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"),
        grantApiKeys,
      });
    }
    // addWatch sets the API's list to the source and watch keys; the API also reads the web push key.
    apiFn.addEnvironment(
      "FOGLINK_SSM_PARAMETERS",
      [...SOURCE_KEY_PARAMETERS, ...(watch ? WATCH_KEY_PARAMETERS : []), ...WEBPUSH_KEY_PARAMETERS].join(","),
    );

    // ---------- HTTP API ----------
    const api = new apigw.HttpApi(this, "HttpApi", {
      description: "Fog Link API",
      createDefaultStage: false,
      corsPreflight: {
        allowOrigins: config.corsOrigins,
        // DELETE (stop a watch) and the x-watch-token header (view, stop): the v2 night watch is always deployed.
        allowMethods: [apigw.CorsHttpMethod.GET, apigw.CorsHttpMethod.POST, apigw.CorsHttpMethod.DELETE],
        allowHeaders: ["content-type", "x-watch-token"],
        maxAge: Duration.hours(1),
      },
    });
    // The web app (static export) on S3 and CloudFront. Its CSP names this API's URL, so the distribution depends on
    // the API: the API's CORS list cannot name the distribution in the same deploy (circular). Pass the site origin
    // in corsOrigins on the next deploy (see README, "Publish the web app").
    addSite(this, api);
    new apigw.HttpStage(this, "DefaultStage", {
      httpApi: api,
      stageName: "$default",
      autoDeploy: true,
      throttle: API_THROTTLE,
    });
    api.addRoutes({
      path: "/api/{proxy+}",
      methods: [apigw.HttpMethod.GET, apigw.HttpMethod.POST],
      integration: new HttpLambdaIntegration("ApiIntegration", apiFn),
    });
    // DELETE only on the watch paths, not on every /api route (backend/tests/test_routes.py checks every method the
    // backend serves has a route here).
    api.addRoutes({
      path: "/api/v2/watch/{watchId}",
      methods: [apigw.HttpMethod.DELETE],
      integration: new HttpLambdaIntegration("NightWatchStopIntegration", apiFn),
    });
    if (watch) {
      api.addRoutes({
        path: "/api/watch/{watchId}",
        methods: [apigw.HttpMethod.DELETE],
        integration: new HttpLambdaIntegration("WatchStopIntegration", apiFn),
      });
    }

    // ---------- schedules (EventBridge Scheduler) ----------
    const schedule = (
      name: string,
      fn: lambda.Function,
      rate: string,
      retry: { attempts: number; maxAgeSeconds: number },
      enabled: boolean,
      input?: Record<string, unknown>,
    ): void => {
      const scheduleName = `${this.stackName}-${name}`;
      const role = new iam.Role(this, `${name}ScheduleRole`, {
        description: `EventBridge Scheduler: invoke the ${name} job only`,
        assumedBy: new iam.ServicePrincipal("scheduler.amazonaws.com", {
          conditions: {
            StringEquals: {
              "aws:SourceAccount": this.account,
              // Scheduler sets aws:SourceArn to the schedule GROUP ARN; these schedules are in the default group.
              "aws:SourceArn": `arn:${this.partition}:scheduler:${this.region}:${this.account}:schedule-group/default`,
            },
          },
        }),
      });
      role.addToPolicy(
        new iam.PolicyStatement({ actions: ["lambda:InvokeFunction"], resources: [fn.functionArn] }),
      );
      new scheduler.CfnSchedule(this, `${name}Schedule`, {
        name: scheduleName,
        description: `Fog Link ${name} job`,
        scheduleExpression: rate,
        flexibleTimeWindow: { mode: "OFF" },
        state: enabled ? "ENABLED" : "DISABLED",
        target: {
          arn: fn.functionArn,
          roleArn: role.roleArn,
          retryPolicy: { maximumRetryAttempts: retry.attempts, maximumEventAgeInSeconds: retry.maxAgeSeconds },
          ...(input ? { input: JSON.stringify(input) } : {}),
        },
      });
    };
    // A missed pulse snapshot is replaced by the next one a minute later: no retry.
    schedule("pulse", pulseFn, "rate(1 minute)", { attempts: 0, maxAgeSeconds: 60 }, config.pulseEnabled);
    schedule("weather", weatherFn, "rate(5 minutes)", { attempts: 2, maxAgeSeconds: 240 }, true);
    // Keep one API container warm so a judge's first click is not a cold start. The handler loads keys, data and
    // the parser index and makes no RailRadar or AeroDataBox call (backend/src/foglink/api/lambda_handler.py).
    schedule("warm", apiFn, "rate(5 minutes)", { attempts: 0, maxAgeSeconds: 60 }, true, { "foglink-warm": true });
    // ...and once at the end of every deployment, so the first visitor after a deploy is not the cold start.
    // The call runs on each deploy and may only invoke the API function.
    const warmOnDeploy = new cr.AwsCustomResource(this, "WarmOnDeploy", {
      onCreate: warmCall(apiFn),
      onUpdate: warmCall(apiFn),
      policy: cr.AwsCustomResourcePolicy.fromStatements([
        new iam.PolicyStatement({ actions: ["lambda:InvokeFunction"], resources: [apiFn.functionArn] }),
      ]),
      installLatestAwsSdk: false,
      timeout: Duration.minutes(2),
    });
    warmOnDeploy.node.addDependency(apiFn);

    // ---------- cost and error alarms ----------
    if (config.alertEmail) {
      new budgets.CfnBudget(this, "MonthlyBudget", {
        budget: {
          budgetName: `${this.stackName}-monthly`,
          budgetType: "COST",
          timeUnit: "MONTHLY",
          budgetLimit: { amount: config.budgetUsd, unit: "USD" },
        },
        notificationsWithSubscribers: [
          {
            notification: {
              notificationType: "ACTUAL",
              comparisonOperator: "GREATER_THAN",
              threshold: 80,
              thresholdType: "PERCENTAGE",
            },
            subscribers: [{ subscriptionType: "EMAIL", address: config.alertEmail }],
          },
          {
            notification: {
              notificationType: "FORECASTED",
              comparisonOperator: "GREATER_THAN",
              threshold: 100,
              thresholdType: "PERCENTAGE",
            },
            subscribers: [{ subscriptionType: "EMAIL", address: config.alertEmail }],
          },
        ],
      });

      const topic = new sns.Topic(this, "Alarms", { enforceSSL: true });
      topic.addSubscription(new subs.EmailSubscription(config.alertEmail));
      for (const [name, fn] of [["Api", apiFn], ["Weather", weatherFn], ["Pulse", pulseFn]] as const) {
        const alarm = new cloudwatch.Alarm(this, `${name}Errors`, {
          alarmDescription: `${name} function errors (unhandled exceptions or timeouts) in 15 minutes`,
          metric: fn.metricErrors({ period: Duration.minutes(15), statistic: "Sum" }),
          threshold: 3,
          evaluationPeriods: 1,
          comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
          treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
        });
        alarm.addAlarmAction(new cwActions.SnsAction(topic));
      }
      new cloudwatch.Alarm(this, "NightWatchFailed", {
        alarmDescription: "Night watch: one or more executions failed in an hour",
        metric: nightWatch.stateMachine.metricFailed({ period: Duration.hours(1), statistic: "Sum" }),
        threshold: 1,
        evaluationPeriods: 1,
        comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }).addAlarmAction(new cwActions.SnsAction(topic));
      if (watch) {
        const alarms = [
          new cloudwatch.Alarm(this, "WatchCheckErrors", {
            alarmDescription: "Watch check function errors (unhandled exceptions or timeouts) in 15 minutes",
            metric: watch.checkFn.metricErrors({ period: Duration.minutes(15), statistic: "Sum" }),
            threshold: 3,
            evaluationPeriods: 1,
            comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
          }),
          // The SES sandbox allows 200 messages per 24 hours; warn at three quarters of that.
          new cloudwatch.Alarm(this, "WatchMailVolume", {
            alarmDescription: "SES: 150 or more emails sent in a day (sandbox limit is 200 per 24 hours)",
            metric: sesMetric("Send", Duration.days(1), "Sum"),
            threshold: 150,
            evaluationPeriods: 1,
            comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
          }),
          // A high bounce rate can put the SES account under review; warn early (unverified threshold choice).
          new cloudwatch.Alarm(this, "WatchMailBounces", {
            alarmDescription: "SES account bounce rate at 2 % or more",
            metric: sesMetric("Reputation.BounceRate", Duration.hours(1), "Maximum"),
            threshold: 0.02,
            evaluationPeriods: 1,
            comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
          }),
        ];
        for (const alarm of alarms) alarm.addAlarmAction(new cwActions.SnsAction(topic));
      }
    } else {
      Annotations.of(this).addWarningV2(
        "foglink:no-alert-email",
        "No alertEmail context value: the monthly budget and error alarm emails are not created.",
      );
    }

    // ---------- outputs ----------
    new CfnOutput(this, "ApiUrl", { value: api.apiEndpoint, description: "Set NEXT_PUBLIC_API_BASE to this" });
    new CfnOutput(this, "TableName", { value: table.tableName });
    new CfnOutput(this, "MediaBucketName", { value: mediaBucket.bucketName });
    new CfnOutput(this, "NightWatchStateMachineArn", { value: nightWatch.stateMachine.stateMachineArn });
    new CfnOutput(this, "NightWatchCheckFunctionName", { value: nightWatchCheckFn.functionName });
    new CfnOutput(this, "NightWatchCheckLogGroup", { value: nightWatchCheckFn.logGroup.logGroupName });
    for (const [name, fn] of [["Api", apiFn], ["WeatherJob", weatherFn], ["PulseJob", pulseFn]] as const) {
      new CfnOutput(this, `${name}FunctionName`, { value: fn.functionName });
      new CfnOutput(this, `${name}LogGroup`, { value: fn.logGroup.logGroupName });
    }
    if (watch) {
      new CfnOutput(this, "WatchTableName", { value: watch.table.tableName });
      new CfnOutput(this, "WatchScheduleGroupName", { value: watch.group.name! });
      new CfnOutput(this, "WatchCheckFunctionName", { value: watch.checkFn.functionName });
      new CfnOutput(this, "WatchCheckLogGroup", { value: watch.checkFn.logGroup.logGroupName });
      new CfnOutput(this, "WatchMailConfigurationSetName", { value: watch.configurationSet.configurationSetName });
    }
  }
}


/** Invoke the API function with the warm-up event; asynchronous, so a slow start never fails the deployment. */
function warmCall(fn: lambda.Function): cr.AwsSdkCall {
  return {
    service: "Lambda",
    action: "invoke",
    parameters: {
      FunctionName: fn.functionName,
      InvocationType: "Event",
      Payload: JSON.stringify({ "foglink-warm": true }),
    },
    // A new id on every synth makes CloudFormation run the call on every deployment.
    physicalResourceId: cr.PhysicalResourceId.of(`warm-${Date.now()}`),
  };
}
