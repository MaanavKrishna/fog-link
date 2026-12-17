import { Stack } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";

/** Geography prefixes of Bedrock cross-region inference profile ids, for example `apac.` in `apac.<model id>`. */
const PROFILE_PREFIX = /^(us|eu|apac|jp|au|ca|global|us-gov)\./;

/**
 * Converse is authorised as bedrock:InvokeModel and ConverseStream (used by Strands) as
 * bedrock:InvokeModelWithResponseStream. There is no separate IAM action for Converse.
 */
const INVOKE_ACTIONS = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"];

/**
 * Statements that let a role call exactly one text model.
 *
 * - A plain model id: the foundation model in this stack's region.
 * - A cross-region inference profile id: the profile in this account and region, plus the underlying foundation
 *   model in any region (the profile routes each request to one of several regions, so the region is `*`), and
 *   only when the call comes through that profile (condition `bedrock:InferenceProfileArn`).
 */
export function textModelStatements(stack: Stack, modelId: string): iam.PolicyStatement[] {
  if (!/^[a-z0-9.:-]+$/i.test(modelId)) {
    throw new Error(`bedrockModelId must be a model or inference profile id, not an ARN: ${modelId}`);
  }
  const { partition, region, account } = stack;
  const match = PROFILE_PREFIX.exec(modelId);
  if (!match) {
    return [
      new iam.PolicyStatement({
        sid: "TextModel",
        actions: INVOKE_ACTIONS,
        resources: [`arn:${partition}:bedrock:${region}::foundation-model/${modelId}`],
      }),
    ];
  }
  const profileArn = `arn:${partition}:bedrock:${region}:${account}:inference-profile/${modelId}`;
  const baseModelId = modelId.slice(match[0].length);
  return [
    new iam.PolicyStatement({
      sid: "TextModelProfile",
      actions: INVOKE_ACTIONS,
      resources: [profileArn],
    }),
    new iam.PolicyStatement({
      sid: "TextModelThroughProfile",
      actions: INVOKE_ACTIONS,
      resources: [`arn:${partition}:bedrock:*::foundation-model/${baseModelId}`],
      conditions: { StringEquals: { "bedrock:InferenceProfileArn": profileArn } },
    }),
  ];
}
