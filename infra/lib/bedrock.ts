import { Stack } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";

/** Geography prefixes of Bedrock cross-region inference profile ids, for example `apac.` in `apac.<model id>`. */
const PROFILE_PREFIX = /^(us|eu|apac|jp|au|ca|global|us-gov)\./;

/**
 * Converse is authorised as bedrock:InvokeModel and ConverseStream as bedrock:InvokeModelWithResponseStream.
 * There is no separate IAM action for Converse.
 */
const INVOKE_ACTIONS = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"];

/**
 * Regions each known inference profile routes to, read with `aws bedrock get-inference-profile` on 20 Dec 2026, so
 * the foundation-model statement can name them instead of `*`. A profile not listed here falls back to `*`, still
 * limited by the `bedrock:InferenceProfileArn` condition.
 */
export const PROFILE_REGIONS: Record<string, readonly string[]> = {
  "apac.amazon.nova-lite-v1:0": [
    "ap-south-1", "ap-southeast-1", "ap-southeast-2", "ap-northeast-1", "ap-northeast-2", "ap-northeast-3",
  ],
  // A global profile routes anywhere: its foundation model is listed without a region and with "*", still only
  // through the profile (the InferenceProfileArn condition).
  "global.amazon.ergo-1.0": ["", "*"],
  "apac.amazon.nova-pro-v1:0": [
    "ap-south-1", "ap-southeast-1", "ap-southeast-2", "ap-northeast-1", "ap-northeast-2", "ap-northeast-3",
  ],
};

/**
 * Statements that let a role call exactly one text model.
 *
 * - A plain model id: the foundation model in this stack's region.
 * - A cross-region inference profile id: the profile in this account and region, plus the underlying foundation
 *   model in any region (the profile routes each request to one of several regions, so the region is `*`), and
 *   only when the call comes through that profile (condition `bedrock:InferenceProfileArn`).
 */
export function textModelStatements(stack: Stack, modelId: string, sidSuffix = ""): iam.PolicyStatement[] {
  if (!/^[a-z0-9.:-]+$/i.test(modelId)) {
    throw new Error(`bedrockModelId must be a model or inference profile id, not an ARN: ${modelId}`);
  }
  const { partition, region, account } = stack;
  const match = PROFILE_PREFIX.exec(modelId);
  if (!match) {
    return [
      new iam.PolicyStatement({
        sid: "TextModel" + sidSuffix,
        actions: INVOKE_ACTIONS,
        resources: [`arn:${partition}:bedrock:${region}::foundation-model/${modelId}`],
      }),
    ];
  }
  const profileArn = `arn:${partition}:bedrock:${region}:${account}:inference-profile/${modelId}`;
  const baseModelId = modelId.slice(match[0].length);
  return [
    new iam.PolicyStatement({
      sid: "TextModelProfile" + sidSuffix,
      actions: INVOKE_ACTIONS,
      resources: [profileArn],
    }),
    new iam.PolicyStatement({
      sid: "TextModelThroughProfile" + sidSuffix,
      actions: INVOKE_ACTIONS,
      resources: (PROFILE_REGIONS[modelId] ?? ["*"]).map(
        (r) => `arn:${partition}:bedrock:${r}::foundation-model/${baseModelId}`,
      ),
      conditions: { StringEquals: { "bedrock:InferenceProfileArn": profileArn } },
    }),
  ];
}
