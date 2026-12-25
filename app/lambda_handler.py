"""AWS Lambda entrypoint for the Inventory AI Sidecar (API Gateway HTTP API v2 / REST API)."""
import asyncio

from mangum import Mangum

from app.main import app

_mangum_handler = Mangum(app, lifespan="off")


def handler(event, context):
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())
    return _mangum_handler(event, context)
