"""AWS Lambda entry point behind API Gateway. Ready for deployment; unused when running locally."""

from __future__ import annotations

from mangum import Mangum

from foglink.api.app import create_app

handler = Mangum(create_app(), lifespan="off")
