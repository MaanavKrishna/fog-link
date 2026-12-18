import { ArnFormat, Duration, RemovalPolicy, Stack } from "aws-cdk-lib";
import * as cloudwatch from "aws-cdk-lib/aws-cloudwatch";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as iam from "aws-cdk-lib/aws-iam";
import * as kms from "aws-cdk-lib/aws-kms";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as scheduler from "aws-cdk-lib/aws-scheduler";
import * as ses from "aws-cdk-lib/aws-ses";
import { SOURCE_KEY_PARAMETERS, WATCH_KEY_PARAMETERS } from "./parameters";

/** "Watch my trip": settings that only matter when the feature is on. */
export interface WatchConfig {
  /** From address of every email, on the verified SES identity. */
  readonly mailSender: string;
  /** The verified SES identity the sender belongs to: a domain (example.com) or the sender address itself. */
  readonly mailIdentity: string;
  /** Web app origin used in the confirm and stop links, for example https://foglink.example.com. */
  readonly publicBaseUrl: string;
  /**
   * While the SES account is in the sandbox, recipients must be verified identities too. Listing them here adds
   * their identity ARNs to the send permission. Leave empty once the account has production access.
   */
  readonly sandboxRecipients: string[];
}

const EMAIL_RE = /^[^\s@]+@([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+)$/;
const DOMAIN_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$/;

/** Fails synth with a clear message when a required value is missing or does not fit together. */
export function validateWatchConfig(raw: Partial<WatchConfig>): WatchConfig {
  const missing = (["mailSender", "mailIdentity", "publicBaseUrl"] as const).filter((k) => !raw[k]);
  if (missing.length) {
    throw new Error(
      `watchEnabled=true needs ${missing.join(", ")} (for example -c mailSender=alerts@example.com ` +
        "-c mailIdentity=example.com -c publicBaseUrl=https://foglink.example.com)",
    );
  }
  const sender = raw.mailSender!.trim();
  const identity = raw.mailIdentity!.trim();
  const baseUrl = raw.publicBaseUrl!.trim().replace(/\/+$/, "");
  const senderMatch = EMAIL_RE.exec(sender);
  if (!senderMatch) throw new Error(`mailSender is not an email address: ${sender}`);
  const identityIsAddress = identity.includes("@");
  if (identityIsAddress ? identity.toLowerCase() !== sender.toLowerCase() : !DOMAIN_RE.test(identity)) {
    throw new Error("mailIdentity must be a domain or the mailSender address itself");
  }
  if (!identityIsAddress && senderMatch[1].toLowerCase() !== identity.toLowerCase()) {
    throw new Error(`mailSender ${sender} is not on the identity ${identity}`);
  }
  let url: URL;
  try {
    url = new URL(baseUrl);
  } catch {
    throw new Error(`publicBaseUrl is not a URL: ${baseUrl}`);
  }
  const local = url.hostname === "localhost" || url.hostname === "127.0.0.1";
  if (url.protocol !== "https:" && !(local && url.protocol === "http:")) {
    throw new Error("publicBaseUrl must be https (http only for localhost)");
  }
  if (url.pathname !== "/" || url.search || url.hash) {
    throw new Error("publicBaseUrl must be an origin only, with no path, query or fragment");
  }
  const sandboxRecipients = (raw.sandboxRecipients ?? []).map((r) => r.trim()).filter(Boolean);
  for (const r of sandboxRecipients) {
    if (!EMAIL_RE.test(r) && !DOMAIN_RE.test(r)) throw new Error(`mailSandboxRecipients: not an address or domain: ${r}`);
  }
  return { mailSender: sender, mailIdentity: identity, publicBaseUrl: url.origin, sandboxRecipients };
}

export interface WatchResources {
  readonly table: dynamodb.TableV2;
  readonly key: kms.Key;
  readonly group: scheduler.CfnScheduleGroup;
  readonly checkFn: lambda.Function;
  readonly configurationSet: ses.ConfigurationSet;
}

export interface WatchDeps {
  readonly config: WatchConfig;
  readonly ssmPrefix: string;
  /** The API function: creates watches, sends the confirmation email, books the first check. */
  readonly apiFn: lambda.Function;
  /** Builds a function the same way as the others (own role and log group, JSON logs, shared bundle). */
  readonly makeFunction: (
    name: string,
    handler: string,
    opts: {
      memoryMB: number;
      timeout: Duration;
      env: Record<string, string>;
      description: string;
      functionName?: string;
    },
  ) => lambda.Function;
  /** Environment shared with the API (store, data, SSM prefix) that the watcher also needs to assess a trip. */
  readonly assessEnv: Record<string, string>;
  /** Grants the cache-table access the assessment needs. */
  readonly grantCache: (fn: lambda.Function) => void;
  /** Grants read of the two data-source API keys (live train and flight status during an assessment). */
  readonly grantApiKeys: (fn: lambda.Function) => void;
}

/** The watch table, its KMS key, the schedule group, the scheduler role, the watcher function and SES sending. */
export function addWatch(stack: Stack, deps: WatchDeps): WatchResources {
  const { config, apiFn } = deps;

  // ---------- table ----------
  // Holds encrypted addresses, address HMACs, token hashes and trip legs without names or fares. A customer
  // managed key (rotated yearly by KMS) on top of the app's own AES-GCM, so access to the data needs this key
  // too and every use of it is in CloudTrail.
  const key = new kms.Key(stack, "WatchKey", {
    description: "Fog Link watch table encryption at rest",
    enableKeyRotation: true,
    // Hackathon stack: the key is scheduled for deletion with the stack (after the 7-day waiting period).
    removalPolicy: RemovalPolicy.DESTROY,
    pendingWindow: Duration.days(7),
  });
  const table = new dynamodb.TableV2(stack, "Watches", {
    partitionKey: { name: "pk", type: dynamodb.AttributeType.STRING },
    billing: dynamodb.Billing.onDemand(),
    encryption: dynamodb.TableEncryptionV2.customerManagedKey(key),
    // Pending watches expire after 24 h, active ones a day after the last arrival (set by the backend).
    timeToLiveAttribute: "expires_at",
    pointInTimeRecoverySpecification: { pointInTimeRecoveryEnabled: false },
    // Hackathon stack: watches are deleted with the stack. For a real launch use RETAIN.
    removalPolicy: RemovalPolicy.DESTROY,
  });

  // ---------- schedule group and the role EventBridge Scheduler uses ----------
  const groupName = `${stack.stackName}-watch`;
  const group = new scheduler.CfnScheduleGroup(stack, "WatchScheduleGroup", { name: groupName });
  const groupArn = stack.formatArn({
    service: "scheduler",
    resource: "schedule-group",
    resourceName: groupName,
    arnFormat: ArnFormat.SLASH_RESOURCE_NAME,
  });
  const watchSchedulesArn = `arn:${stack.partition}:scheduler:${stack.region}:${stack.account}:schedule/${groupName}/watch-*`;

  // Fixed name, so the function's own ARN can go into its environment without a circular reference.
  const checkFnName = `${stack.stackName}-watch-check`;
  const checkFnArn = stack.formatArn({
    service: "lambda",
    resource: "function",
    resourceName: checkFnName,
    arnFormat: ArnFormat.COLON_RESOURCE_NAME,
  });

  // Scheduler requires aws:SourceArn to be the schedule GROUP ARN (not a schedule or a name prefix).
  const schedulerRole = new iam.Role(stack, "WatchSchedulerRole", {
    description: "EventBridge Scheduler: invoke the watch check function only",
    assumedBy: new iam.ServicePrincipal("scheduler.amazonaws.com", {
      conditions: { StringEquals: { "aws:SourceAccount": stack.account, "aws:SourceArn": groupArn } },
    }),
  });
  schedulerRole.addToPolicy(
    new iam.PolicyStatement({ sid: "InvokeWatchCheck", actions: ["lambda:InvokeFunction"], resources: [checkFnArn] }),
  );

  // ---------- SES ----------
  // Reputation metrics (bounce and complaint rates per configuration set) on, sending on.
  const configurationSet = new ses.ConfigurationSet(stack, "WatchMail", {
    reputationMetrics: true,
    sendingEnabled: true,
  });
  const sesArn = (resource: string, name: string) =>
    stack.formatArn({ service: "ses", resource, resourceName: name, arnFormat: ArnFormat.SLASH_RESOURCE_NAME });

  // ---------- watcher function ----------
  const ssmPrefix = deps.ssmPrefix.replace(/\/+$/, "");
  const watchEnv: Record<string, string> = {
    // The API and the watcher may read the source keys and the two watch keys (see ReadWatchKeys below).
    FOGLINK_SSM_PARAMETERS: [...SOURCE_KEY_PARAMETERS, ...WATCH_KEY_PARAMETERS].join(","),
    FOGLINK_WATCH_TABLE: table.tableName,
    FOGLINK_WATCH_SCHEDULER: "eventbridge",
    FOGLINK_WATCH_SCHEDULE_GROUP: groupName,
    FOGLINK_WATCH_TARGET_ARN: checkFnArn,
    FOGLINK_WATCH_ROLE_ARN: schedulerRole.roleArn,
    FOGLINK_MAIL_MODE: "ses",
    FOGLINK_MAIL_SENDER: config.mailSender,
    FOGLINK_MAIL_CONFIGURATION_SET: configurationSet.configurationSetName,
    FOGLINK_PUBLIC_BASE_URL: config.publicBaseUrl,
  };
  // One live assessment takes about 8 s; 30 s leaves room for a slow source and the email.
  const checkFn = deps.makeFunction("WatchCheck", "foglink.watch.handler.check_handler", {
    memoryMB: 512,
    timeout: Duration.seconds(30),
    env: { ...deps.assessEnv, ...watchEnv },
    description: "Fog Link watch: re-check one watched trip and email what changed",
    functionName: checkFnName,
  });
  // Scheduler already retries (backend: 2 attempts within 15 minutes). A Lambda retry on top could send the same
  // alert twice, so Lambda's own async retries are off.
  checkFn.configureAsyncInvoke({ retryAttempts: 0, maxEventAge: Duration.minutes(15) });
  deps.grantCache(checkFn);
  deps.grantApiKeys(checkFn);
  for (const [name, value] of Object.entries(watchEnv)) apiFn.addEnvironment(name, value);

  // ---------- permissions shared by the API and the watcher ----------
  const watchKeyArns = WATCH_KEY_PARAMETERS.map(
    (name) => `arn:${stack.partition}:ssm:${stack.region}:${stack.account}:parameter${ssmPrefix}/${name}`,
  );
  const identities = [config.mailIdentity, ...config.sandboxRecipients].map((i) => sesArn("identity", i));
  for (const fn of [apiFn, checkFn]) {
    // The store uses GetItem, PutItem, UpdateItem (counters) and DeleteItem (stop, expiry).
    table.grant(fn, "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem");
    // DynamoDB uses the table key on the caller's behalf; only through DynamoDB in this region.
    fn.addToRolePolicy(
      new iam.PolicyStatement({
        sid: "UseWatchTableKey",
        actions: ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey", "kms:DescribeKey"],
        resources: [key.keyArn],
        conditions: { StringEquals: { "kms:ViaService": `dynamodb.${stack.region}.amazonaws.com` } },
      }),
    );
    fn.addToRolePolicy(
      new iam.PolicyStatement({ sid: "ReadWatchKeys", actions: ["ssm:GetParameters"], resources: watchKeyArns }),
    );
    fn.addToRolePolicy(
      new iam.PolicyStatement({
        sid: "ManageWatchSchedules",
        actions: [
          "scheduler:CreateSchedule",
          "scheduler:UpdateSchedule",
          "scheduler:DeleteSchedule",
          "scheduler:GetSchedule",
        ],
        resources: [watchSchedulesArn],
      }),
    );
    fn.addToRolePolicy(
      new iam.PolicyStatement({
        sid: "PassWatchSchedulerRole",
        actions: ["iam:PassRole"],
        resources: [schedulerRole.roleArn],
        conditions: { StringEquals: { "iam:PassedToService": "scheduler.amazonaws.com" } },
      }),
    );
    // SES v2 SendEmail is authorised as ses:SendEmail on the identity (required) and the configuration set.
    fn.addToRolePolicy(
      new iam.PolicyStatement({
        sid: "SendWatchMail",
        actions: ["ses:SendEmail"],
        resources: [...identities, sesArn("configuration-set", configurationSet.configurationSetName)],
        conditions: { StringEquals: { "ses:FromAddress": config.mailSender } },
      }),
    );
  }

  return { table, key, group, checkFn, configurationSet };
}

/** SES account-level metrics (namespace AWS/SES, no dimensions) for the sending-volume and bounce alarms. */
export function sesMetric(metricName: "Send" | "Reputation.BounceRate", period: Duration, statistic: string) {
  return new cloudwatch.Metric({ namespace: "AWS/SES", metricName, period, statistic });
}
