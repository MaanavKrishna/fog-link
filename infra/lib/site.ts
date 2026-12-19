import { CfnOutput, Duration, RemovalPolicy, Stack } from "aws-cdk-lib";
import type * as apigw from "aws-cdk-lib/aws-apigatewayv2";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as s3 from "aws-cdk-lib/aws-s3";

/**
 * Viewer-request routing for the static export (trailingSlash: every page is <path>/index.html):
 * - /t/<code> (with or without a trailing slash) serves the one receiver page, which reads the code from the address;
 * - a path ending in "/" gets index.html; a path whose last part has no file extension gets /index.html.
 * Exported so the tests run the same code.
 */
export const ROUTER_CODE = `function handler(event) {
  var request = event.request;
  var uri = request.uri;
  if (/^\\/t(\\/[^\\/]+)?\\/?$/.test(uri)) {
    request.uri = "/t/index.html";
    return request;
  }
  if (uri.charAt(uri.length - 1) === "/") {
    request.uri = uri + "index.html";
  } else if (uri.split("/").pop().indexOf(".") === -1) {
    request.uri = uri + "/index.html";
  }
  return request;
}`;

export interface SiteResources {
  readonly bucket: s3.Bucket;
  readonly distribution: cloudfront.Distribution;
}

/**
 * The web app as static files: a private bucket behind CloudFront (origin access control). The security headers are
 * those web/next.config.ts set; the CSP lets the page call this stack's API (and play its audio) by the API's own URL.
 */
export function addSite(stack: Stack, api: apigw.HttpApi): SiteResources {
  const bucket = new s3.Bucket(stack, "SiteBucket", {
    blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
    encryption: s3.BucketEncryption.S3_MANAGED,
    enforceSSL: true,
    versioned: false,
    removalPolicy: RemovalPolicy.DESTROY,
    autoDeleteObjects: true, // published files are rebuilt from web/ by the publish commands
  });

  const apiOrigin = api.apiEndpoint; // https://<id>.execute-api.<region>.amazonaws.com
  const csp = [
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline'", // Next's inline hand-over scripts and the theme boot script
    "style-src 'self' 'unsafe-inline'",
    "font-src 'self'",
    "img-src 'self' data:",
    `media-src 'self' blob: ${apiOrigin}`, // the spoken answer is audio from the API
    "worker-src 'self'", // the service worker that shows night-watch pushes
    "manifest-src 'self'",
    `connect-src 'self' ${apiOrigin}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "upgrade-insecure-requests",
  ].join("; ");

  const headers = new cloudfront.ResponseHeadersPolicy(stack, "SiteHeaders", {
    comment: "Fog Link site security headers (as web/next.config.ts)",
    securityHeadersBehavior: {
      contentSecurityPolicy: { contentSecurityPolicy: csp, override: true },
      contentTypeOptions: { override: true },
      frameOptions: { frameOption: cloudfront.HeadersFrameOption.DENY, override: true },
      referrerPolicy: {
        referrerPolicy: cloudfront.HeadersReferrerPolicy.STRICT_ORIGIN_WHEN_CROSS_ORIGIN,
        override: true,
      },
      strictTransportSecurity: { accessControlMaxAge: Duration.days(365), includeSubdomains: false, override: true },
    },
    customHeadersBehavior: {
      customHeaders: [
        {
          header: "Permissions-Policy",
          value: "camera=(), microphone=(self), geolocation=(), payment=(), usb=(), interest-cohort=()",
          override: true,
        },
        { header: "Cross-Origin-Opener-Policy", value: "same-origin", override: true },
      ],
    },
  });

  // Honors each file's Cache-Control (set at publish time): HTML, sw.js and the manifest no-cache, /_next/static/*
  // a year and immutable. Min TTL 0 so "no-cache" is respected at the edge.
  const cache = new cloudfront.CachePolicy(stack, "SiteCache", {
    comment: "Fog Link site: follow the files' Cache-Control",
    minTtl: Duration.seconds(0),
    defaultTtl: Duration.days(1),
    maxTtl: Duration.days(365),
    enableAcceptEncodingGzip: true,
    enableAcceptEncodingBrotli: true,
  });

  const router = new cloudfront.Function(stack, "SiteRouter", {
    code: cloudfront.FunctionCode.fromInline(ROUTER_CODE),
    runtime: cloudfront.FunctionRuntime.JS_2_0,
    comment: "Fog Link: /t/<code> to the receiver page, folders to index.html",
  });

  const distribution = new cloudfront.Distribution(stack, "SiteDistribution", {
    comment: "Fog Link web app",
    defaultRootObject: "index.html",
    httpVersion: cloudfront.HttpVersion.HTTP2_AND_3,
    priceClass: cloudfront.PriceClass.PRICE_CLASS_200, // includes India
    defaultBehavior: {
      origin: origins.S3BucketOrigin.withOriginAccessControl(bucket),
      viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
      compress: true,
      cachePolicy: cache,
      responseHeadersPolicy: headers,
      allowedMethods: cloudfront.AllowedMethods.ALLOW_GET_HEAD,
      functionAssociations: [{ function: router, eventType: cloudfront.FunctionEventType.VIEWER_REQUEST }],
    },
    // With origin access control and no list permission, S3 answers a missing file with 403: both become the export's
    // 404 page with status 404.
    errorResponses: [403, 404].map((status) => ({
      httpStatus: status,
      responseHttpStatus: 404,
      responsePagePath: "/404.html",
      ttl: Duration.seconds(60),
    })),
  });

  new CfnOutput(stack, "SiteUrl", { value: `https://${distribution.distributionDomainName}` });
  new CfnOutput(stack, "SiteBucketName", { value: bucket.bucketName });
  new CfnOutput(stack, "DistributionId", { value: distribution.distributionId });
  return { bucket, distribution };
}
