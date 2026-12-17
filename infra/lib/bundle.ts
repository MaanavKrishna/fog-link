import { execFileSync } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { AssetHashType, DockerImage, IgnoreMode } from "aws-cdk-lib";
import * as lambda from "aws-cdk-lib/aws-lambda";

/** Repository root (infra/lib -> ../..). */
export const REPO_ROOT = path.resolve(__dirname, "..", "..");

/** Where the static data files sit inside the bundle. Lambda unpacks the bundle into /var/task. */
export const DATA_DIR_IN_BUNDLE = "/var/task/data";

/** Python 3.12 on Lambda runs on Amazon Linux 2023 (glibc 2.34), arm64. */
const PYTHON_VERSION = "3.12";
const PYTHON_PLATFORM = "aarch64-manylinux_2_34";

export interface BundleOptions {
  /** Add the optional `aws` extra (boto3 + Strands Agents). Only useful when a text model is configured. */
  readonly withStrands: boolean;
}

function exportArgs(options: BundleOptions, outFile: string): string[] {
  return [
    "export", "--frozen", "--no-dev", "--no-editable", "--no-emit-project",
    "--format", "requirements-txt", "--output-file", outFile, "--quiet",
    ...(options.withStrands ? ["--extra", "aws"] : []),
  ];
}

function installArgs(requirements: string, target: string): string[] {
  return [
    "pip", "install", "--target", target, "--python-platform", PYTHON_PLATFORM,
    "--python-version", PYTHON_VERSION, "--only-binary", ":all:", "--no-config", "--quiet", "-r", requirements,
  ];
}

function hasUv(): boolean {
  try {
    execFileSync("uv", ["--version"], { stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

/**
 * One code asset shared by the three functions: locked dependencies from backend/uv.lock, the `foglink` package,
 * and data/out as `data/`. Bundled locally with uv when it is installed; otherwise in Docker.
 * boto3 is left out unless Strands is bundled: the Lambda Python runtime provides it.
 */
export function backendCode(options: BundleOptions): lambda.Code {
  return lambda.Code.fromAsset(REPO_ROOT, {
    // Only these paths feed the asset hash, so edits elsewhere (web/, infra/) do not rebuild the bundle.
    ignoreMode: IgnoreMode.GIT,
    exclude: [
      "/*",
      "!/backend",
      "/backend/*",
      "!/backend/pyproject.toml",
      "!/backend/uv.lock",
      "!/backend/src",
      "!/data",
      "/data/*",
      "!/data/out",
      "__pycache__",
      "*.pyc",
    ],
    assetHashType: AssetHashType.SOURCE,
    // The bundling options (including the Docker command, which names `--extra aws` when Strands is bundled) are
    // part of a SOURCE hash, so the two bundles get different hashes.
    bundling: {
      image: DockerImage.fromRegistry("ghcr.io/astral-sh/uv:python3.12-bookworm-slim"),
      platform: "linux/arm64",
      user: "root",
      environment: { UV_CACHE_DIR: "/tmp/uv-cache" },
      command: [
        "bash", "-c",
        [
          `cd /asset-input/backend`,
          `uv ${exportArgs(options, "/tmp/requirements.txt").join(" ")}`,
          `uv ${installArgs("/tmp/requirements.txt", "/asset-output").join(" ")}`,
          `cp -r /asset-input/backend/src/foglink /asset-output/foglink`,
          `mkdir -p /asset-output/data && cp /asset-input/data/out/*.json /asset-output/data/`,
          `find /asset-output -name __pycache__ -type d -prune -exec rm -rf {} +`,
        ].join(" && "),
      ],
      local: {
        tryBundle(outputDir: string): boolean {
          if (!hasUv()) return false;
          const backend = path.join(REPO_ROOT, "backend");
          const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "foglink-req-"));
          const requirements = path.join(tmp, "requirements.txt");
          try {
            execFileSync("uv", exportArgs(options, requirements), { cwd: backend, stdio: "inherit" });
            execFileSync("uv", installArgs(requirements, outputDir), { cwd: backend, stdio: "inherit" });
          } finally {
            fs.rmSync(tmp, { recursive: true, force: true });
          }
          fs.cpSync(path.join(backend, "src", "foglink"), path.join(outputDir, "foglink"), {
            recursive: true,
            filter: (src) => !src.includes("__pycache__") && !src.endsWith(".pyc"),
          });
          const dataOut = path.join(REPO_ROOT, "data", "out");
          fs.mkdirSync(path.join(outputDir, "data"), { recursive: true });
          for (const file of fs.readdirSync(dataOut).filter((f) => f.endsWith(".json"))) {
            fs.copyFileSync(path.join(dataOut, file), path.join(outputDir, "data", file));
          }
          return true;
        },
      },
    },
  });
}
