"""AWS Lambda entrypoint for the Inventory AI Sidecar (API Gateway HTTP API v2 / REST API)."""
from mangum import Mangum

from app.main import app

handler = Mangum(app, lifespan="off")
