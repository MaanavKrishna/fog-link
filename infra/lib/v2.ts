import { Duration, RemovalPolicy, type Stack } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";
import type * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as sfn from "aws-cdk-lib/aws-stepfunctions";
import * as tasks from "aws-cdk-lib/aws-stepfunctions-tasks";

/** Transcription jobs the backend starts are named with this prefix (backend/src/foglink/adapters/aws_media.py). */
export const VOICE_JOB_PREFIX = "foglink-voice-";
/** Object key prefixes in the media bucket: voice clips and transcripts, and cached spoken answers. */
export const MEDIA_PREFIXES = ["voice/", "speak/"] as const;

/**
 * Private bucket for short-lived media: voice clips and their transcripts under voice/ (gone after a day), spoken
 * answers under speak/ (gone after a week). Nothing in it is public or needs to survive the stack.
 */
export function addMediaBucket(stack: Stack): s3.Bucket {
  return new s3.Bucket(stack, "MediaBucket", {
    blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
    encryption: s3.BucketEncryption.S3_MANAGED,
    enforceSSL: true,
    versioned: false,
    // Hackathon stack: the bucket and every object in it are deleted with the stack.
    removalPolicy: RemovalPolicy.DESTROY,
    autoDeleteObjects: true,
    lifecycleRules: [
      { id: "voice-1-day", prefix: "voice/", expiration: Duration.days(1) },
      { id: "speak-7-days", prefix: "speak/", expiration: Duration.days(7) },
      { id: "abort-multipart", abortIncompleteMultipartUploadAfter: Duration.days(1) },
    ],
  });
}

/** Reading a ticket photo or PDF, speaking an answer, transcribing a spoken trip, and the media objects for these. */
export function grantMedia(stack: Stack, fn: lambda.Function, bucket: s3.Bucket): void {
  fn.addToRolePolicy(
    new iam.PolicyStatement({
      sid: "ReadDocuments",
      // Textract defines no resource types for DetectDocumentText, so only "*" can be named.
      actions: ["textract:DetectDocumentText"],
      resources: ["*"],
    }),
  );
  fn.addToRolePolicy(
    new iam.PolicyStatement({
      sid: "Speak",
      // The only Polly resource type is a lexicon. The backend passes no lexicons, so there is no resource to name
      // and the request is authorised against "*".
      actions: ["polly:SynthesizeSpeech"],
      resources: ["*"],
    }),
  );
  fn.addToRolePolicy(
    new iam.PolicyStatement({
      sid: "Transcribe",
      // Scoped to jobs named foglink-voice-*. Unverified at runtime: if StartTranscriptionJob is refused with this
      // resource, it may need "*" (keep Get and Delete scoped).
      actions: [
        "transcribe:StartTranscriptionJob",
        "transcribe:GetTranscriptionJob",
        "transcribe:DeleteTranscriptionJob",
      ],
      resources: [
        `arn:${stack.partition}:transcribe:${stack.region}:${stack.account}:transcription-job/${VOICE_JOB_PREFIX}*`,
      ],
    }),
  );
  fn.addToRolePolicy(
    new iam.PolicyStatement({
      sid: "MediaObjects",
      // Transcribe reads the clip and writes the transcript with the caller's permissions, so the API role needs
      // these; nothing outside voice/ and speak/.
      actions: ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      resources: MEDIA_PREFIXES.map((p) => bucket.arnForObjects(`${p}*`)),
    }),
  );
}

export interface NightWatchResources {
  readonly checkFn: lambda.Function;
  readonly stateMachine: sfn.StateMachine;
  /** ARN pattern of every execution of the state machine. */
  readonly executionsArn: string;
}

/**
 * Night watch: one Standard workflow execution per watched trip (visible in the console), re-checking the trip
 * until the check function says it is done.
 *
 *   Check (Lambda) -> Done? -- done == true --> Ended
 *                         \-- otherwise --> Wait (waitSeconds) -> Check
 */
export function addNightWatch(stack: Stack, checkFn: lambda.Function): NightWatchResources {
  const name = `${stack.stackName}-night-watch`;

  const check = new tasks.LambdaInvoke(stack, "Check", {
    lambdaFunction: checkFn,
    payload: sfn.TaskInput.fromObject({ watchId: sfn.JsonPath.stringAt("$.watchId") }),
    // The function returns { watchId, done, waitSeconds }.
    outputPath: "$.Payload",
    // Replaced by the bounded retry below (the default retries Lambda service errors 6 times).
    retryOnServiceExceptions: false,
  });
  check.addRetry({
    errors: [
      "Lambda.ServiceException",
      "Lambda.AWSLambdaException",
      "Lambda.SdkClientException",
      "Lambda.TooManyRequestsException",
      "Lambda.ClientExecutionTimeoutException",
    ],
    interval: Duration.seconds(2),
    maxAttempts: 2,
    backoffRate: 2,
  });
  // Any error (a Lambda timeout, an uncaught exception) waits 10 minutes and checks again instead of failing the run.
  // The check counts failures in the watch record and ends the watch, with its status set, after six in a row.
  // ResultPath keeps $.watchId for the retry.
  const retryLater = new sfn.Wait(stack, "RetryLater", { time: sfn.WaitTime.duration(Duration.minutes(10)) });
  check.addCatch(retryLater, { errors: ["States.ALL"], resultPath: "$.error" });
  retryLater.next(check);

  const wait = new sfn.Wait(stack, "Wait", { time: sfn.WaitTime.secondsPath("$.waitSeconds") });
  const done = new sfn.Choice(stack, "Done?")
    .when(sfn.Condition.booleanEquals("$.done", true), new sfn.Succeed(stack, "Ended"))
    .otherwise(wait.next(check));

  const logGroup = new logs.LogGroup(stack, "NightWatchLogs", {
    // The vendedlogs prefix keeps the CloudWatch Logs resource policy small (Step Functions guidance).
    logGroupName: `/aws/vendedlogs/states/${name}`,
    retention: logs.RetentionDays.TWO_WEEKS,
    removalPolicy: RemovalPolicy.DESTROY,
  });

  const stateMachine = new sfn.StateMachine(stack, "NightWatch", {
    stateMachineName: name,
    stateMachineType: sfn.StateMachineType.STANDARD,
    definitionBody: sfn.DefinitionBody.fromChainable(check.next(done)),
    // A watch starts at most 7 days before the first departure (backend MAX_DAYS_AHEAD) and the trip itself lasts
    // under 2 days, so 10 days covers every run with room.
    timeout: Duration.days(10),
    tracingEnabled: false,
    logs: { destination: logGroup, level: sfn.LogLevel.ERROR, includeExecutionData: false },
  });

  return {
    checkFn,
    stateMachine,
    executionsArn: `arn:${stack.partition}:states:${stack.region}:${stack.account}:execution:${name}:*`,
  };
}

/** Lets the API start a night watch, and stop or look at one of its executions. */
export function grantNightWatchControl(fn: lambda.Function, nightWatch: NightWatchResources): void {
  fn.addToRolePolicy(
    new iam.PolicyStatement({
      sid: "StartNightWatch",
      actions: ["states:StartExecution"],
      resources: [nightWatch.stateMachine.stateMachineArn],
    }),
  );
  fn.addToRolePolicy(
    new iam.PolicyStatement({
      sid: "StopNightWatch",
      actions: ["states:StopExecution", "states:DescribeExecution"],
      resources: [nightWatch.executionsArn],
    }),
  );
}
