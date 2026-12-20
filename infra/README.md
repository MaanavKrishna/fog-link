# Fog Link infrastructure

AWS CDK v2 (TypeScript), one stack named `FogLink`. It deploys the backend in `../backend` as four Lambda
functions (API, two scheduled jobs, night watch check) behind an HTTP API, with a DynamoDB cache, two EventBridge
Scheduler schedules, a private S3 media bucket and a Step Functions state machine (night watch).

```bash
npm ci
npm test                # assertions on the synthesized template, no AWS calls
npm run typecheck
npx cdk synth           # builds the Lambda bundle and the template into cdk.out/
```

**Status: never deployed.** Everything below `cdk synth` (bootstrap, deploy, curl checks) is written from the AWS
and CDK documentation and has not been run against an account yet. See "Not verified" at the end.

## What it creates

| Resource | Settings | Why |
|---|---|---|
| HTTP API (API Gateway v2) | Routes `GET, POST /api/{proxy+}` and `DELETE /api/v2/watch/{watchId}` to the API function; `$default` stage throttled to 25 requests/s, burst 50; CORS from `corsOrigins` (no wildcard, methods GET, POST and DELETE, headers `content-type` and `x-watch-token`) | See "Limits". A backend test checks every method it serves has a route |
| API function | `foglink.api.lambda_handler.handler`, Python 3.12, arm64, 512 MB, 25 s | One outside call can take up to 12 s (the backend's HTTP timeout) and a live trip assessment takes about 8 s; 25 s leaves room and stays under the HTTP API's 30 s integration limit |
| Weather job | `foglink.jobs.weather_handler`, 256 MB, 60 s, every 5 minutes | Refreshes the stored weather copy for every airport in `airports.json` (91: 3 batches, 6 calls, one retry each), which requests read; `{"job": "backfill"}` fills the fog model's report history |
| Pulse job | `foglink.jobs.pulse_handler`, 256 MB, 30 s, every minute | One adsb.fi snapshot per airport; adsb.fi allows 1 request/s and the backend polls each airport at most once a minute |
| Schedules | EventBridge Scheduler (not EventBridge rules), flexible time window off. Weather: every 5 minutes, 2 retries, dropped after 240 s. Keep-warm: every 5 minutes, the API function with `{"foglink-warm": true}`, no retry. Pulse: every minute, off by default. A custom resource also sends the warm-up event once at the end of every deployment | Each schedule has its own role that may only `lambda:InvokeFunction` its own function, trusted only by Scheduler in this account for the `default` schedule group (Scheduler sets `aws:SourceArn` to the group ARN, not the schedule ARN) |
| DynamoDB table | Partition key `pk` (string), TTL on `expires_at`, on-demand, encrypted with the DynamoDB-owned key (the default; no KMS cost), point-in-time recovery off, deleted with the stack. Defined with CDK `TableV2`, so the template type is `AWS::DynamoDB::GlobalTable` with one region | It only holds caches, API budgets and 3 hours of pulse history, all rebuilt on use. Deleting it resets the monthly budget counters (see "Limits") |
| Media bucket (`MediaBucket`) | Private (all four public-access blocks on), S3-managed encryption (SSE-S3), SSL only (bucket policy denies plain HTTP), versioning off. Lifecycle: `voice/` objects expire after 1 day, `speak/` after 7 days, incomplete multipart uploads aborted after 1 day. **Deleted with the stack, objects included** (`autoDeleteObjects`, which adds a small CDK-managed Lambda that empties the bucket on delete). Its name reaches the API and the night watch check as `FOGLINK_MEDIA_BUCKET` | Voice clips and transcripts (`voice/in/`, `voice/out/`) only live while a transcription runs; spoken answers (`speak/`) are a cache |
| Night watch check function | `foglink.v2.nightwatch.check_handler`, 512 MB, 60 s, same bundle, own role and log group. Env: the API's base env plus `FOGLINK_SSM_PREFIX`, `FOGLINK_SSM_PARAMETERS`, `FOGLINK_PULSE_AIRPORTS`, `FOGLINK_MEDIA_BUCKET`, `FOGLINK_VAPID_SUBJECT`. No `BEDROCK_MODEL_ID` | One re-check of one watched trip, then a web push if something changed |
| Night watch state machine (`NightWatch`) | Step Functions **Standard** workflow named `<stack>-night-watch` (`FogLink-night-watch`). `Check` (Lambda invoke, payload `{"watchId.$": "$.watchId"}`, output `$.Payload` = `{watchId, done, waitSeconds}`; Lambda service errors retried twice, backoff 2; anything else goes to `Failed`) then `Done?`: `done == true` goes to `Ended`, otherwise `Wait` (`SecondsPath: $.waitSeconds`) and back to `Check`. Whole execution times out after 3 days. Logs: level ERROR, no execution data, log group `/aws/vendedlogs/states/<stack>-night-watch`, 2 weeks. Tracing off. The API gets its ARN as `FOGLINK_NIGHTWATCH_ARN` | Standard, so each watched trip is one execution you can open in the console and see every check and wait |
| Log groups | One per function, JSON log format, application level INFO, system level WARN, kept 2 weeks, deleted with the stack | |
| Budget and alarms | Only when `alertEmail` is set: a monthly cost budget (`budgetUsd`, default 20 USD) emailing at 80 % actual and 100 % forecast, an alarm per function (API, weather, pulse) at 3 or more errors in 15 minutes, and an alarm on the night watch state machine's `ExecutionsFailed` at 1 or more in an hour, all emailed through SNS | The account runs on credits |

All four functions share one code bundle: the locked dependencies from `backend/uv.lock`, the `foglink` package,
and `data/out/*.json` as `data/` (`FOGLINK_DATA_DIR=/var/task/data`). boto3 is not bundled: the Lambda Python
runtime provides it.

### Permissions (least privilege)

| Role | Allowed | Resource |
|---|---|---|
| API function | `dynamodb:GetItem`, `PutItem`, `UpdateItem`, `DeleteItem` | the table |
| | `ssm:GetParameters` (Sid `ReadApiKeys`) | `<ssmPrefix>/railradar-api-key` and `<ssmPrefix>/aerodatabox-rapidapi-key` only. The names come from `lib/parameters.ts`, which also sets `FOGLINK_SSM_PARAMETERS`, so the backend asks only for names its role may read (tested on both sides) |
| | `ssm:GetParameters` (Sid `ReadWebPushKey`) | `<ssmPrefix>/vapid-private-key` only |
| | `textract:DetectDocumentText` (Sid `ReadDocuments`) | `*`: Textract defines no resource type for this action |
| | `polly:SynthesizeSpeech` (Sid `Speak`) | `*`: the only Polly resource type is a lexicon, and the backend uses none |
| | `transcribe:StartTranscriptionJob`, `GetTranscriptionJob`, `DeleteTranscriptionJob` (Sid `Transcribe`) | `transcription-job/foglink-voice-*` in this account and region |
| | `s3:GetObject`, `PutObject`, `DeleteObject` (Sid `MediaObjects`) | `<media bucket>/voice/*` and `<media bucket>/speak/*` only. Transcribe reads the clip and writes the transcript with the caller's permissions, so the API role needs these |
| | `states:StartExecution` (Sid `StartNightWatch`) | the night watch state machine only |
| | `states:StopExecution`, `DescribeExecution` (Sid `StopNightWatch`) | `execution:<stack>-night-watch:*` (executions of that state machine only) |
| | `kms:Decrypt`, only via SSM in this region | only if `ssmKmsKeyArn` is set; the default `aws/ssm` key needs no IAM grant |
| | `bedrock:InvokeModel`, `bedrock:InvokeModelWithResponseStream` | only if `bedrockModelId` is set; see below |
| | `logs:CreateLogStream`, `logs:PutLogEvents` | its own log group |
| Night watch check function | `dynamodb:GetItem`, `PutItem`, `UpdateItem`, `DeleteItem` on the table; `ReadApiKeys` and `ReadWebPushKey` as above; its own log group. No Bedrock, Textract, Polly, Transcribe, S3 or Step Functions | |
| Night watch state machine role (made by CDK) | `lambda:InvokeFunction` on the night watch check function (and its versions); the CloudWatch Logs delivery actions (`logs:CreateLogDelivery`, `GetLogDelivery`, `UpdateLogDelivery`, `DeleteLogDelivery`, `ListLogDeliveries`, `PutResourcePolicy`, `DescribeResourcePolicies`, `DescribeLogGroups`) on `*`, which Step Functions logging requires | |
| Bucket auto-delete provider (made by CDK) | Through the bucket policy: `s3:PutBucketPolicy`, `s3:GetBucket*`, `s3:List*`, `s3:DeleteObject*` on the media bucket only; the `AWSLambdaBasicExecutionRole` managed policy for its logs. Runs only on stack delete. The one role with a managed policy, and the only wildcard actions (CDK writes them; the tests exempt exactly this statement) | |
| Weather job, pulse job | `dynamodb:GetItem`, `PutItem`, `UpdateItem` and their own log group | |
| Each schedule role | `lambda:InvokeFunction` | its one function |

The functions use their own roles instead of the `AWSLambdaBasicExecutionRole` managed policy, which allows logs
on every resource.

Resource `*` appears only where no narrower resource exists: Textract `DetectDocumentText`, Polly
`SynthesizeSpeech`, the Step Functions log delivery actions, and the text-model policy for an inference profile. Converse is authorised as
`bedrock:InvokeModel` and ConverseStream as `bedrock:InvokeModelWithResponseStream`; there is no
separate Converse action. For a plain model id the policy allows the foundation model in the stack's region only.
For a cross-region inference profile id (one starting with `apac.`, `us.`, `eu.`, `global.` and so on) it allows
the profile in this account and region, plus the underlying foundation model in region `*`, because the profile
sends each request to one of several regions. That second statement only applies when the call comes through that
profile (condition `bedrock:InferenceProfileArn`).

## Context values

Set in `cdk.json` or with `-c key=value` on the command line. Personal values (the alert email) go on the command
line, not in `cdk.json`.

| Key | Default | Meaning |
|---|---|---|
| `region` | `ap-south-1` | Region to deploy to |
| `corsOrigins` | `http://localhost:5173` | Comma-separated web origins allowed to call the API. No wildcard; synth fails on `*` |
| `alertEmail` | unset | Budget and alarm emails. Unset: no budget, no alarms (synth prints a warning) |
| `budgetUsd` | `20` | Monthly budget in USD |
| `ssmPrefix` | `/foglink` | Prefix of the two SecureString parameters |
| `ssmKmsKeyArn` | unset | Only if the parameters use a customer managed KMS key |
| `bedrockModelId` | unset | Text model or inference profile id. Unset: no text model and no Bedrock permission |
| `bedrockChatModelId` | unset | Text model for the trip conversation, e.g. `global.amazon.ergo-1.0` (a global profile: it can route outside Asia-Pacific; the foundation model is allowed only through that profile) |
| `bedrockChatFallbackModelId` | unset | Second conversation model when the first fails, e.g. `apac.amazon.nova-pro-v1:0` |
| `weatherAirports` | `DEL,LKO,JAI,ATQ,VNS,PAT,IXC,CCU,BLR` | Airports the weather job refreshes |
| `pulseAirports` | `DEL` | Airports the pulse job polls |
| `watchEnabled` | `false` | `true` adds "Watch my trip" (see below). Unset: the stack has no watch resources |
| `mailSender` | unset | Watch: From address, on the verified SES identity. Required with `watchEnabled` |
| `mailIdentity` | unset | Watch: the verified SES identity, a domain (`example.com`) or the sender address itself. Required with `watchEnabled` |
| `publicBaseUrl` | unset | Watch: web app origin for the confirm and stop links, `https` (http only for localhost). Required with `watchEnabled`; should also be in `corsOrigins` |
| `mailSandboxRecipients` | unset | Watch: comma-separated verified recipient addresses, only while SES is in the sandbox (see below) |
| `vapidSubject` | `mailto:alerts@example.invalid` | Night watch: the VAPID subject (`mailto:` or `https:` URL) sent with web pushes, so a push service can contact the sender. Set a real contact address before a public demo |
| `railradarMonthly`, `railradarDaily`, `railradarPerClient`, `railradarPerWatch` | unset (backend defaults 450, 40, 20, 30) | RailRadar call allowances for the API and the night watch, e.g. `-c railradarDaily=200` after a plan upgrade. Windows are UTC days and months |
| `pulseEnabled` | `false` | `true` turns the every-minute pulse schedule on. Off by default: adsb.fi terms are personal, non-commercial use with a citation, and a public demo needs their OK first. `cdk.json` also sets `false`; turn it on with `-c pulseEnabled=true` only once adsb.fi has agreed |

## Deploy

### 1. Prerequisites

- Node.js 22 or later, `uv` (bundles the Python dependencies locally), AWS CLI v2.
- Docker is only needed if `uv` is missing: the bundle then builds in the `ghcr.io/astral-sh/uv:python3.12-bookworm-slim`
  image for `linux/arm64`.
- **Region.** A standard new AWS sign-up may be placed in Ohio, Stockholm or Sydney and block cross-region
  features; Mumbai (`ap-south-1`) may need the "advanced" sign-up. Check which region your account can use and pass
  `-c region=<region>` if it is not Mumbai.
- **EventBridge Scheduler** is not named separately in the free-plan service list. If the deploy fails on the
  schedules, that is the first thing to check.

### 2. Sign in

```bash
aws login                      # or: aws configure sso && aws sso login
aws sts get-caller-identity    # prints the account id; note it
```

### 3. Bootstrap (once per account and region)

```bash
cd infra
npm ci
npx cdk bootstrap aws://<ACCOUNT_ID>/ap-south-1
```

### 4. API keys in SSM (out of band, never in the repository)

The stack only refers to the parameters by name. Without them the API still runs: trains show the timetable and
Delhi flights the schedule, each labelled so. Read each key without echoing it, so it does not land in shell history:

```bash
read -rs RAILRADAR_KEY && aws ssm put-parameter --region ap-south-1 \
  --name /foglink/railradar-api-key --type SecureString --value "$RAILRADAR_KEY" && unset RAILRADAR_KEY
read -rs AERODATABOX_KEY && aws ssm put-parameter --region ap-south-1 \
  --name /foglink/aerodatabox-rapidapi-key --type SecureString --value "$AERODATABOX_KEY" && unset AERODATABOX_KEY
```

The web push key for the night watch: a SecureString `/foglink/vapid-private-key` holding the base64url (no padding)
raw 32-byte P-256 private key. This generates a new one and stores it without saving it to disk or printing it
(the backend derives the public key from it):

```bash
aws ssm put-parameter --region ap-south-1 --name /foglink/vapid-private-key --type SecureString --value "$(python3 -c "import base64;from cryptography.hazmat.primitives.asymmetric import ec;print(base64.urlsafe_b64encode(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32,'big')).rstrip(b'=').decode())")"
```

The inner `python3 -c "..."` alone prints a new key (43 characters) if you want to see it; it needs the `cryptography`
package. Replacing the key later invalidates every existing push subscription (browsers subscribed with the old
public key).

Add `--overwrite` to replace a key later. The API reads keys once per Lambda container, so a new key is used once
the containers are replaced (for example after the next deploy).

### 5. Deploy

The deployed stack uses these contexts (placeholders shown):

```bash
npx cdk diff
npx cdk deploy \
  -c corsOrigins="https://<distribution-domain>,http://localhost:5173" \
  -c alertEmail=<your email> \
  -c vapidSubject=mailto:<contact> \
  -c bedrockModelId=apac.amazon.nova-lite-v1:0 \
  -c bedrockChatModelId=global.amazon.ergo-1.0 \
  -c bedrockChatFallbackModelId=apac.amazon.nova-pro-v1:0 \
  -c railradarPerClient=<calls per visitor per day>
```

`corsOrigins` names the site's own CloudFront domain, known only after the first deploy (see 7d). `bedrockModelId`
turns on the text-model reader (Amazon Nova Lite on Amazon Bedrock through the APAC cross-region inference profile;
the bare model id does not work in Mumbai). The policy allows the profile, and the foundation model only in the six
regions that profile routes to (`PROFILE_REGIONS` in `lib/bedrock.ts`, read with `aws bedrock get-inference-profile`
on 20 Dec 2026), and only through the profile. Leave it out and every text is read by the rule parser.

After the deploy, confirm the SNS subscription email (alarms) if `alertEmail` was set.

The outputs include `ApiUrl`, `TableName`, `MediaBucketName`, `NightWatchStateMachineArn`, and each function's
name and log group (`NightWatchCheckFunctionName`, `NightWatchCheckLogGroup` for the night watch).

### 6. Point the web app at the API

Set `NEXT_PUBLIC_API_BASE` to the `ApiUrl` output (no trailing slash) when building the web app, for example as an
environment variable in Amplify Hosting; the web app then calls `${NEXT_PUBLIC_API_BASE}/api/...`. It must be
`https` in a production build. The server-rendered share pages (`/t/<code>`) use `FOGLINK_SERVER_API` if set,
otherwise the same variable.

Once the web app's origin is known, deploy again with it in `corsOrigins` (comma-separate several, for example the
Amplify domain and `http://localhost:5173`).

### 7. Verify

```bash
API=<ApiUrl output>
ORIGIN=https://<web app origin>

curl -s "$API/api/health"                     # {"ok":true,"store":"dynamodb",...}
curl -si -H "Origin: $ORIGIN" "$API/api/health" | grep -i access-control-allow-origin
curl -si -X OPTIONS "$API/api/trip/assess" -H "Origin: $ORIGIN" \
  -H "Access-Control-Request-Method: POST" -H "Access-Control-Request-Headers: content-type" | head -12

aws lambda invoke --function-name <WeatherJobFunctionName> /dev/stdout   # {"job":"weather","ok":true,...}
aws logs tail <PulseJobLogGroup> --since 10m                           # one line a minute
aws scheduler get-schedule --name FogLink-pulse --query State
```

`/api/health` reports `liveSources.railradar` and `aerodatabox` as true once the keys are found, and `dataFiles`
as `data/out` for every file.

### 7a. Backfill the fog model's report history (once, after the first deploy)

The fog model issues at 18:00 IST from the 168 hours of reports before it. The weather job keeps that history and
fills it on its own when an airport has none, but to be sure it is there straight after a deploy, run the backfill
by hand (safe to re-run; it only merges):

```bash
aws lambda invoke --region ap-south-1 --function-name "$(aws cloudformation describe-stacks --region ap-south-1 --stack-name FogLink --query "Stacks[0].Outputs[?OutputKey=='WeatherJobFunctionName'].OutputValue" --output text)" --cli-binary-format raw-in-base64-out --payload '{"job":"backfill"}' /dev/stdout
```

The answer lists the airports and report counts; `GET /api/v2/model` then shows `history` per airport (backfilled
versus live, and `ready` for the next 18:00 issue).

### 7b. Read the API allowance counters

`GET /api/health` shows `allowances` (used and limit, day and month; no client ids). The raw counters are in the
cache table, one item per window; the day is the UTC calendar day (resets 00:00 UTC = 05:30 IST):

```bash
TABLE=$(aws cloudformation describe-stacks --region ap-south-1 --stack-name FogLink --query "Stacks[0].Outputs[?OutputKey=='TableName'].OutputValue" --output text)
aws dynamodb get-item --region ap-south-1 --table-name "$TABLE" --key "{\"pk\":{\"S\":\"budget#railradar:$(date -u +%Y-%m-%d)\"}}" --query Item.n.N
aws dynamodb get-item --region ap-south-1 --table-name "$TABLE" --key "{\"pk\":{\"S\":\"budget#railradar:$(date -u +%Y-%m)\"}}" --query Item.n.N
```

### 7c. Clear today's per-visitor allowance counters (a test address locked out)

Per-visitor counters are `budget#railradar:<UTC date>:<hashed client>` (the hash rotates daily; no address is
stored). This deletes only those for today, never the day or month totals:

```bash
TABLE=$(aws cloudformation describe-stacks --region ap-south-1 --stack-name FogLink --query "Stacks[0].Outputs[?OutputKey=='TableName'].OutputValue" --output text)
PREFIX="budget#railradar:$(date -u +%Y-%m-%d):"
aws dynamodb scan --region ap-south-1 --table-name "$TABLE" --filter-expression "begins_with(pk, :p)" --expression-attribute-values "{\":p\":{\"S\":\"$PREFIX\"}}" --projection-expression pk --query "Items[].pk.S" --output text | tr '\t' '\n' | while read -r pk; do [ -n "$pk" ] && aws dynamodb delete-item --region ap-south-1 --table-name "$TABLE" --key "{\"pk\":{\"S\":\"$pk\"}}"; done
```

### 7d. Publish the web app (S3 and CloudFront)

The stack creates a private site bucket and a CloudFront distribution (outputs `SiteUrl`, `SiteBucketName`,
`DistributionId`). Publishing the files is separate from `cdk deploy`, so synth and tests never need `web/out`.

```bash
OUT() { aws cloudformation describe-stacks --region ap-south-1 --stack-name FogLink --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
API=$(OUT ApiUrl); BUCKET=$(OUT SiteBucketName); DIST=$(OUT DistributionId); SITE=$(OUT SiteUrl)

# 1. Build the static export against the deployed API.
(cd ../web && NEXT_PUBLIC_API_BASE="$API" pnpm build)

# 2. Upload: hashed build files a year and immutable; everything else (HTML, sw.js, manifest, icons) no-cache.
aws s3 sync ../web/out "s3://$BUCKET" --delete --exclude "*" --include "_next/static/*" --cache-control "public, max-age=31536000, immutable"
aws s3 sync ../web/out "s3://$BUCKET" --delete --exclude "_next/static/*" --cache-control "no-cache"

# 3. Make CloudFront fetch the new files.
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/*"
echo "$SITE"
```

The API's CORS list cannot name the distribution in the same deployment: the site's Content-Security-Policy names
the API's URL, so the distribution depends on the API (naming the distribution in the API would be circular). After
the first deploy, deploy once more with the site origin:

```bash
npx cdk deploy -c corsOrigins="$SITE,http://localhost:5173" -c vapidSubject=mailto:<contact>
```

Routing (a CloudFront Function): `/t/<code>` serves `/t/index.html`; a path ending in `/` gets `index.html`; a path
with no file extension gets `/index.html`; a missing file is the export's `404.html` with status 404. The browser
calls the API directly (not through CloudFront), so the per-visitor allowances still key on the visitor's address.

### 8. Tear down

```bash
npx cdk destroy
aws ssm delete-parameter --name /foglink/railradar-api-key
aws ssm delete-parameter --name /foglink/aerodatabox-rapidapi-key
aws ssm delete-parameter --name /foglink/vapid-private-key
```

The table, the media bucket (emptied first by the auto-delete provider) and the log groups are deleted with the
stack (RemovalPolicy DESTROY, fine for a hackathon cache). Running night watch executions are not stopped by the
template; stop them first (`aws stepfunctions list-executions --state-machine-arn <NightWatchStateMachineArn>
--status-filter RUNNING`, then `stop-execution`) or deleting the state machine may wait on them. The
CDK bootstrap stack (`CDKToolkit`, with its S3 bucket and ECR repository) stays until you delete it yourself.

## Watch my trip

Off unless `-c watchEnabled=true`. Without it the template has no watch resources and no SES, Scheduler-management
or watch-key permissions. Synth fails with a message naming the missing value if `mailSender`, `mailIdentity` or
`publicBaseUrl` is missing, if the sender is not on the identity, or if the URL is not an `https` origin.

### What it adds

| Resource | Settings |
|---|---|
| Watch table | Partition key `pk`, TTL on `expires_at`, on-demand, encrypted at rest with its own customer managed KMS key (yearly rotation on). Separate from the cache table because it holds encrypted addresses. **RemovalPolicy DESTROY on both the table and the key** (hackathon choice: `cdk destroy` deletes every watch; the key is scheduled for deletion after 7 days). Use RETAIN for a real launch |
| Schedule group | `<stack>-watch` (`FogLink-watch`). The backend creates one `at()` schedule per watch, named `watch-<id>`, deleted by Scheduler after it runs |
| Scheduler role | Trusted only by `scheduler.amazonaws.com` with `aws:SourceAccount` = this account and `aws:SourceArn` = the group ARN; may only `lambda:InvokeFunction` the watch check function |
| Watch check function | `foglink.watch.handler.check_handler`, named `<stack>-watch-check`, 512 MB, 30 s, same bundle, own role and log group (JSON, 2 weeks). Lambda async retries off (Scheduler already retries; a second retry layer could send an alert twice) |
| SES configuration set | Reputation metrics on, sending on. Its name goes to the functions as `FOGLINK_MAIL_CONFIGURATION_SET` |
| HTTP API | Adds `DELETE /api/watch/{watchId}` (stop) and allows the `x-watch-token` header and `DELETE` in CORS |
| Alarms (with `alertEmail`) | Watch check errors (3 in 15 minutes), SES `Send` of 150 or more in a day (sandbox limit 200), SES account bounce rate of 2 % or more |

Environment on the API and the watch function: `FOGLINK_WATCH_TABLE`, `FOGLINK_WATCH_SCHEDULER=eventbridge`,
`FOGLINK_WATCH_SCHEDULE_GROUP`, `FOGLINK_WATCH_TARGET_ARN`, `FOGLINK_WATCH_ROLE_ARN`, `FOGLINK_MAIL_MODE=ses`,
`FOGLINK_MAIL_SENDER`, `FOGLINK_MAIL_CONFIGURATION_SET`, `FOGLINK_PUBLIC_BASE_URL`. The watch function also gets
`FOGLINK_SSM_PREFIX` and the cache table, so it can run a trip assessment; it gets no `BEDROCK_MODEL_ID`.

Permissions added to the API and the watch function (nothing else gets them):

| Allowed | Resource |
|---|---|
| `dynamodb:GetItem`, `PutItem`, `UpdateItem`, `DeleteItem` | the watch table |
| `kms:Decrypt`, `Encrypt`, `GenerateDataKey`, `DescribeKey`, only via DynamoDB in this region | the watch table key |
| `ssm:GetParameters` | `<ssmPrefix>/watch-key` and `<ssmPrefix>/watch-hmac-key` only |
| `scheduler:CreateSchedule`, `UpdateSchedule`, `DeleteSchedule`, `GetSchedule` | `schedule/<group>/watch-*` |
| `iam:PassRole`, only when passed to `scheduler.amazonaws.com` | the scheduler role only |
| `ses:SendEmail` (SES v2 `SendEmail` is authorised by this action), only with `ses:FromAddress` = `mailSender` | the `mailIdentity` identity, any `mailSandboxRecipients` identities, and the configuration set |

The watch function also gets the cache-table actions and the two data-source keys, like the API.

### 1. Verify the sender in SES (same region as the stack)

Either a domain (recommended: DKIM-signed mail is less likely to land in spam):

```bash
aws sesv2 create-email-identity --region ap-south-1 --email-identity example.com
aws sesv2 get-email-identity --region ap-south-1 --email-identity example.com \
  --query 'DkimAttributes.Tokens' --output text
# Add one CNAME per token at your DNS host:
#   <token>._domainkey.example.com  CNAME  <token>.dkim.amazonses.com
aws sesv2 get-email-identity --region ap-south-1 --email-identity example.com \
  --query '[VerifiedForSendingStatus, DkimAttributes.Status]'     # wait for true, SUCCESS
```

Or a single address (fine for a demo): `aws sesv2 create-email-identity --region ap-south-1 --email-identity
alerts@example.com`, then click the link in the email SES sends. Then use `-c mailIdentity=alerts@example.com`.

### 2. The SES sandbox

Every new account is in the SES sandbox, per region. In the sandbox SES sends **only to verified addresses and
domains** (or the mailbox simulator), **at most 200 messages per 24 hours and 1 message per second**. Until
production access is granted, the demo works only for recipients you have verified:

```bash
aws sesv2 create-email-identity --region ap-south-1 --email-identity you@example.org   # click the link
```

and deploy with `-c mailSandboxRecipients=you@example.org` (comma-separate several) so the send permission covers
those recipient identities as well (see "Not verified").

For real travellers, request production access (per region): SES console, Account dashboard, "View Get set up
page", "Request production access"; mail type **Transactional**, the web app URL, contact addresses, language, and
the acknowledgement. Or:

```bash
aws sesv2 put-account-details --region ap-south-1 --production-access-enabled --mail-type TRANSACTIONAL \
  --website-url https://<web app origin> --additional-contact-email-addresses <your email> --contact-language EN
```

AWS gives a first answer within 96 hours and may ask for more detail. Have a use-case description ready, for
example: "Travellers opt in on the website to get alerts about fog delays on a trip they entered. Each address
first gets one confirmation email (double opt-in) and nothing more until it is confirmed; every email has a
one-click stop link; watches and addresses are deleted a day after the trip; daily caps per address and per
service; bounces and complaints are watched with CloudWatch alarms. Volume: a few emails per trip."
Afterwards, drop `mailSandboxRecipients` and deploy again.

### 3. Create the two watch keys (out of band, never in the template)

32 random bytes, base64, for AES-256-GCM (addresses) and HMAC-SHA256 (counting per address). Generate each without
printing it:

```bash
aws ssm put-parameter --region ap-south-1 --name /foglink/watch-key \
  --type SecureString --value "$(openssl rand -base64 32)"
aws ssm put-parameter --region ap-south-1 --name /foglink/watch-hmac-key \
  --type SecureString --value "$(openssl rand -base64 32)"
```

Do not rotate `watch-key` while watches exist: stored addresses can only be decrypted with the key they were
written with. Changing `watch-hmac-key` resets the per-address caps.

### 4. Deploy

```bash
npx cdk diff -c watchEnabled=true -c mailSender=alerts@example.com -c mailIdentity=example.com \
  -c publicBaseUrl=https://<web app origin> -c corsOrigins=https://<web app origin>
npx cdk deploy -c watchEnabled=true -c mailSender=alerts@example.com -c mailIdentity=example.com \
  -c publicBaseUrl=https://<web app origin> -c corsOrigins=https://<web app origin> \
  -c alertEmail=<your email> [-c mailSandboxRecipients=you@example.org]
```

New outputs: `WatchTableName`, `WatchScheduleGroupName`, `WatchCheckFunctionName`, `WatchCheckLogGroup`,
`WatchMailConfigurationSetName`.

### 5. Test

```bash
API=<ApiUrl output>
# A trip that ends in the future; the address must be verified while in the sandbox.
curl -s -X POST "$API/api/watch" -H 'content-type: application/json' -d @watch.json   # 202 {"id":"...","status":"pending"}
```

The request body is the one the web app sends (`backend/src/foglink/api/requests.py`, `watch_request`). Then:

1. Open the confirmation email and click the confirm link (`<publicBaseUrl>/watch/confirm?id=...&token=...`).
2. See the next check in the group:
   ```bash
   aws scheduler list-schedules --region ap-south-1 --group-name FogLink-watch
   aws scheduler get-schedule --region ap-south-1 --group-name FogLink-watch --name watch-<id>
   ```
3. Run a check now instead of waiting:
   ```bash
   aws lambda invoke --region ap-south-1 --function-name FogLink-watch-check \
     --cli-binary-format raw-in-base64-out --payload '{"watchId":"<id>"}' /dev/stdout
   aws logs tail <WatchCheckLogGroup> --since 10m
   ```
4. Stop it with the stop link in any email (or `curl -X DELETE "$API/api/watch/<id>" -H "x-watch-token: <token>"`).

### Tear down

`cdk destroy` deletes the watch table and schedules the key for deletion. One-off schedules left in the group are
deleted with the group. Delete the two keys: `aws ssm delete-parameter --name /foglink/watch-key` and
`/foglink/watch-hmac-key`. The SES identities stay until you delete them.

## Limits

- **Throttle: 25 requests/s, burst 50, for the whole stage.** The backend allows one client (an IPv4 address or an
  IPv6 /64) at most 300 requests a minute across all routes (5/s; see `backend/README.md` for the per-route groups),
  so it takes at least five clients at full speed to fill the stage, while a stuck client or a scraper gets HTTP 429
  instead of a Lambda bill. It is not what protects the paid quotas: the backend stops calling RailRadar at 450 of its
  500 calls/month and AeroDataBox at 400 units/month, caches both, and counts both in the table. HTTP APIs cannot
  throttle per client (that would need a REST API with usage plans, or WAF, which HTTP APIs do not support).
- **Budget counters live in the table.** `cdk destroy` and a new deploy start the month's counts at zero, while
  the providers keep counting. Do not redeploy from scratch late in a month without checking the providers'
  dashboards.
- **Budgets and the pulse poll are not atomic** across Lambda instances (see `backend/README.md`): a burst could
  overshoot by a call or two.
- **No reserved concurrency.** Reserving it takes it away from the rest of the account; at demo traffic the jobs and
  the API fit in the account's default pool.
- **Bundle**: about 15 MB unzipped; the Lambda limit is 250 MB.

## Cost (estimates, not checked against a bill)

Per month, with the default schedules: about 43,200 pulse invocations and 8,640 weather invocations, plus API
traffic; a few writes per invocation to an on-demand table; small JSON logs kept two weeks. At demo scale this is
expected to cost little next to the account's $100 credits, but none of it has been measured. A text model, if
enabled, is billed per token and is the item most likely to grow. The budget email is the guard: set `alertEmail`.

- **Night watch (Step Functions Standard)** is billed per state transition. Each recheck enters three states
  (Check, Done?, Wait), so a watch costs about 3 transitions per check: about 30 for a night watched for 5 hours at
  a 30-minute recheck (10 checks), about 75 for 12 hours. The price per 1,000 transitions and whether the free tier
  covers it were not checked: **unverified**. Each check is also one Lambda invocation of up to 60 s at 512 MB.
- **Textract, Polly, Transcribe** are billed per page, per character and per second of audio respectively; prices
  not checked (**unverified**). The media bucket holds little: voice objects live a day, spoken answers a week.

## Not verified

- Deployed and checked (19 Dec 2026): bootstrap, deploy, the API, the weather and keep-warm schedules, the backfill,
  the v2 IAM policies in use (Textract, Polly, Transcribe with the `foglink-voice-*` scope and the S3 prefixes, Step
  Functions start and stop). Not checked: the budget and alarm emails (no `alertEmail` set).
- The bundle's dependencies were checked by importing the API handler and answering a `GET /api/health` HTTP API
  v2 event with the same locked requirements installed for macOS. The Linux arm64 wheels themselves were not
  loaded (Docker was not running), and the Docker bundling fallback was not run.
- The `bedrock:InferenceProfileArn` condition and the region `*` model ARN follow the Bedrock documentation for
  inference profiles; untested. If a profile call is denied, check that statement first.
- Whether Bedrock cross-region inference and EventBridge Scheduler work on a free-plan account.
- Cost figures above are estimates.
- Watch: nothing deployed or sent. In particular: whether DynamoDB with a customer managed key needs more than
  `kms:Decrypt`, `Encrypt`, `GenerateDataKey` and `DescribeKey` for the caller; whether a sandboxed account also
  needs `ses:SendEmail` on the recipient identity ARNs (why `mailSandboxRecipients` exists); that the account-level
  `AWS/SES` `Send` and `Reputation.BounceRate` metrics appear without dimensions; that the 2 % bounce threshold is a
  sensible early warning (a choice, not an SES figure). The `FOGLINK_MAIL_CONFIGURATION_SET` name is set here; the
  backend wiring must read that exact name.
- v2 resources, still not checked: a night watch running to its end and the `ExecutionsFailed` alarm firing; that
  Polly `SynthesizeSpeech` without lexicons and Textract `DetectDocumentText` have no narrower resource than `*`
  (from the service authorization reference as remembered); the Step Functions price per transition and free-tier
  coverage. Transcribe worked with the `foglink-voice-*` scope and the `voice/` S3 grants on the deployed stack.
- The VAPID key one-liner was run locally (it prints a 43-character key); storing it in SSM was not.

## Known limits

- The HTTP API throttle (25 requests/s, burst 50) is shared by every caller. One client is held to 5/s by the
  backend, but five or more addresses acting together could still fill the shared stage throttle. HTTP APIs cannot take an
  AWS WAF; for a public launch, put CloudFront with a WAF rate-based rule in front, or move to a REST API with usage
  plans.
- Reserved concurrency is not set: new accounts often have a total of 10, and reserving from it can fail the deploy.
