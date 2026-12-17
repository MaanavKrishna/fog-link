# Fog Link infrastructure

AWS CDK v2 (TypeScript), one stack named `FogLink`. It deploys the backend in `../backend` as three Lambda
functions behind an HTTP API, with a DynamoDB cache and two EventBridge Scheduler schedules.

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
| HTTP API (API Gateway v2) | Route `GET, POST /api/{proxy+}` to the API function; `$default` stage throttled to 10 requests/s, burst 20; CORS from `corsOrigins` (no wildcard, methods GET and POST, header `content-type`) | See "Limits" |
| API function | `foglink.api.lambda_handler.handler`, Python 3.12, arm64, 512 MB, 25 s | One outside call can take up to 12 s (the backend's HTTP timeout) and a live trip assessment takes about 8 s; 25 s leaves room and stays under the HTTP API's 30 s integration limit |
| Weather job | `foglink.jobs.weather_handler`, 256 MB, 60 s, every 5 minutes | Two outside calls at most (reports and forecasts for the whole airport set); the backend caches them 5 minutes |
| Pulse job | `foglink.jobs.pulse_handler`, 256 MB, 30 s, every minute | One adsb.fi snapshot per airport; adsb.fi allows 1 request/s and the backend polls each airport at most once a minute |
| Schedules | EventBridge Scheduler (not EventBridge rules), flexible time window off. Pulse: no retry, event dropped after 60 s (the next minute replaces it). Weather: 2 retries, dropped after 240 s | Each schedule has its own role that may only `lambda:InvokeFunction` its own function, trusted only for that schedule's ARN in this account |
| DynamoDB table | Partition key `pk` (string), TTL on `expires_at`, on-demand, encrypted with the DynamoDB-owned key (the default; no KMS cost), point-in-time recovery off, deleted with the stack. Defined with CDK `TableV2`, so the template type is `AWS::DynamoDB::GlobalTable` with one region | It only holds caches, API budgets and 3 hours of pulse history, all rebuilt on use. Deleting it resets the monthly budget counters (see "Limits") |
| Log groups | One per function, JSON log format, application level INFO, system level WARN, kept 2 weeks, deleted with the stack | |
| Budget and alarms | Only when `alertEmail` is set: a monthly cost budget (`budgetUsd`, default 20 USD) emailing at 80 % actual and 100 % forecast, and an alarm per function at 3 or more errors in 15 minutes, emailed through SNS | The account runs on credits |

All three functions share one code bundle: the locked dependencies from `backend/uv.lock`, the `foglink` package,
and `data/out/*.json` as `data/` (`FOGLINK_DATA_DIR=/var/task/data`). boto3 is not bundled: the Lambda Python
runtime provides it.

### Permissions (least privilege)

| Role | Allowed | Resource |
|---|---|---|
| API function | `dynamodb:GetItem`, `PutItem`, `UpdateItem` | the table |
| | `ssm:GetParameters` | `<ssmPrefix>/railradar-api-key` and `<ssmPrefix>/aerodatabox-rapidapi-key` only |
| | `kms:Decrypt`, only via SSM in this region | only if `ssmKmsKeyArn` is set; the default `aws/ssm` key needs no IAM grant |
| | `bedrock:InvokeModel`, `bedrock:InvokeModelWithResponseStream` | only if `bedrockModelId` is set; see below |
| | `logs:CreateLogStream`, `logs:PutLogEvents` | its own log group |
| Weather job, pulse job | the same three table actions and their own log group | |
| Each schedule role | `lambda:InvokeFunction` | its one function |

The functions use their own roles instead of the `AWSLambdaBasicExecutionRole` managed policy, which allows logs
on every resource.

The only wildcard is in the text-model policy for an inference profile. Converse is authorised as
`bedrock:InvokeModel` and ConverseStream (used by Strands) as `bedrock:InvokeModelWithResponseStream`; there is no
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
| `bundleStrands` | `false` | `true` bundles the backend's optional `aws` extra (Strands Agents and its own boto3). Bundle grows from about 15 MB to about 79 MB. With `false` and a model id set, the backend uses the plain Bedrock Converse client |
| `weatherAirports` | `DEL,LKO,JAI,ATQ,VNS,PAT,IXC,CCU,BLR` | Airports the weather job refreshes |
| `pulseAirports` | `DEL` | Airports the pulse job polls |
| `pulseEnabled` | `false` | `true` turns the every-minute pulse schedule on. Off by default: adsb.fi terms are personal, non-commercial use with a citation, and a public demo needs their OK first |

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

Add `--overwrite` to replace a key later. The API reads keys once per Lambda container, so a new key is used once
the containers are replaced (for example after the next deploy).

### 5. Deploy

```bash
npx cdk diff
npx cdk deploy \
  -c corsOrigins=https://<web app origin> \
  -c alertEmail=<your email>
```

Optional text model: add `-c bedrockModelId=<model or inference profile id>`. In Mumbai, some text models run
only through cross-region inference profiles, so use the profile id (the `apac.` form), and test one call early:
whether cross-region inference works on a free-plan account is untested. A model may also need to be enabled once
in the Bedrock console. Add `-c bundleStrands=true` to use Strands instead of the plain Converse client.

After the deploy, confirm the SNS subscription email (alarms) if `alertEmail` was set.

The outputs include `ApiUrl`, `TableName`, and each function's name and log group.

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

### 8. Tear down

```bash
npx cdk destroy
aws ssm delete-parameter --name /foglink/railradar-api-key
aws ssm delete-parameter --name /foglink/aerodatabox-rapidapi-key
```

The table and log groups are deleted with the stack (RemovalPolicy DESTROY, fine for a hackathon cache). The
CDK bootstrap stack (`CDKToolkit`, with its S3 bucket and ECR repository) stays until you delete it yourself.

## Limits

- **Throttle: 10 requests/s, burst 20, for the whole stage.** One page load makes a handful of API calls, so a few
  people using the demo at once stay well under it, while a stuck client or a scraper gets HTTP 429 instead of a
  Lambda bill. It is not what protects the paid quotas: the backend stops calling RailRadar at 450 of its
  500 calls/month and AeroDataBox at 400 units/month, caches both, and counts both in the table. HTTP APIs cannot
  throttle per client (that would need a REST API with usage plans, or WAF, which HTTP APIs do not support).
- **Budget counters live in the table.** `cdk destroy` and a new deploy start the month's counts at zero, while
  the providers keep counting. Do not redeploy from scratch late in a month without checking the providers'
  dashboards.
- **Budgets and the pulse poll are not atomic** across Lambda instances (see `backend/README.md`): a burst could
  overshoot by a call or two.
- **No reserved concurrency.** Reserving it takes it away from the rest of the account; at demo traffic the jobs and
  the API fit in the account's default pool.
- **Bundle**: about 15 MB unzipped, about 79 MB with Strands; the Lambda limit is 250 MB.

## Cost (estimates, not checked against a bill)

Per month, with the default schedules: about 43,200 pulse invocations and 8,640 weather invocations, plus API
traffic; a few writes per invocation to an on-demand table; small JSON logs kept two weeks. At demo scale this is
expected to cost little next to the account's $100 credits, but none of it has been measured. A text model, if
enabled, is billed per token and is the item most likely to grow. The budget email is the guard: set
`alertEmail`.

## Not verified

- Never deployed: bootstrap, deploy, the curl checks, IAM policies in a real account, the schedules running, the
  budget and alarm emails.
- The bundle's dependencies were checked by importing the API handler and answering a `GET /api/health` HTTP API
  v2 event with the same locked requirements installed for macOS. The Linux arm64 wheels themselves were not
  loaded (Docker was not running), and the Docker bundling fallback was not run.
- The `bedrock:InferenceProfileArn` condition and the region `*` model ARN follow the Bedrock documentation for
  inference profiles; untested. If a profile call is denied, check that statement first.
- Whether Bedrock cross-region inference and EventBridge Scheduler work on a free-plan account.
- Cost figures above are estimates.

## Known limits

- The HTTP API throttle (10 requests/s, burst 20) is shared by every caller. The backend's per-client limits answer
  over-limit callers quickly, but one caller could still fill the shared stage throttle. HTTP APIs cannot take an
  AWS WAF; for a public launch, put CloudFront with a WAF rate-based rule in front, or move to a REST API with usage
  plans.
- Reserved concurrency is not set: new accounts often have a total of 10, and reserving from it can fail the deploy.
