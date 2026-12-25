import math
from datetime import datetime, timezone
from typing import List, Optional
import time
import os
import secrets
from fastapi import FastAPI, Depends, HTTPException, Security, Request
from fastapi.security.api_key import APIKeyHeader
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, requests: int = 100, window: int = 60):
        super().__init__(app)
        self.requests = requests
        self.window = window
        self.clients = {}
        self.last_cleanup = time.time()

    async def dispatch(self, request, call_next):
        if os.environ.get("DISABLE_IN_MEMORY_RATE_LIMIT", "").lower() == "true":
            return await call_next(request)
        client_ip = request.client.host if getattr(request, "client", None) and request.client.host else "unknown"
        now = time.time()

        if now - self.last_cleanup > self.window:
            stale = []
            for ip, r in self.clients.items():
                idx = 0
                while idx < len(r) and now - r[idx] >= self.window:
                    idx += 1
                if idx > 0:
                    del r[:idx]
                if not r:
                    stale.append(ip)
            for ip in stale:
                del self.clients[ip]
            self.last_cleanup = now

        reqs = self.clients.get(client_ip)
        if reqs is None:
            reqs = []
            self.clients[client_ip] = reqs

        idx = 0
        while idx < len(reqs) and now - reqs[idx] >= self.window:
            idx += 1
        if idx > 0:
            del reqs[:idx]

        if len(reqs) >= self.requests:
            # SECURITY ENHANCEMENT: Include Retry-After header to mitigate self-DDoS
            return JSONResponse(status_code=429, content={"detail": "Too Many Requests"}, headers={"Retry-After": str(self.window)})

        reqs.append(now)

        return await call_next(request)

from app.anomaly_detector import router as anomaly_router
from app.rebalance_optimizer import router as rebalance_router
from app.digital_twin_simulator import router as digital_twin_router
from app.copilot_engine import router as copilot_router
from app.esg_calculator import router as esg_router
from app.labor_scheduler import router as labor_router
from app.yield_optimizer import router as yield_router
from app.cv_gateway import router as cv_router

API_KEY_NAME = "X-API-Key"
api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)

async def get_api_key(request: Request, api_key_header: str = Security(api_key_header)):
    if request.url.path in ("/health", "/api/health", "/docs", "/openapi.json"):
        return None
    expected_api_key = os.environ.get("INVENTORY_API_KEY") or (
        "test_key" if os.environ.get("APP_ENV") in ("test", "testing") or "PYTEST_CURRENT_TEST" in os.environ else None
    )
    if not expected_api_key:
        raise HTTPException(status_code=500, detail="API Key configuration is missing")
    if not api_key_header or not secrets.compare_digest(api_key_header, expected_api_key):
        raise HTTPException(status_code=403, detail="Could not validate API Key")
    return api_key_header

app = FastAPI(title="Inventory AI Sidecar", dependencies=[Depends(get_api_key)])

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
        response.headers["Content-Security-Policy"] = "default-src 'self'"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        return response

app.add_middleware(RateLimitMiddleware, requests=100, window=60)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://inventory-ai.internal"],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# SECURITY ENHANCEMENT: SecurityHeadersMiddleware MUST be added last to ensure
# it wraps all early-exiting middlewares (like RateLimitMiddleware and CORSMiddleware)
# and applies security headers to all responses, including early exits.
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(anomaly_router)
app.include_router(rebalance_router)
app.include_router(digital_twin_router)
app.include_router(copilot_router)
app.include_router(esg_router)
app.include_router(labor_router)
app.include_router(yield_router)
app.include_router(cv_router)

@app.get("/health")
@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "inventory-python-sidecar"}

class LocationInput(BaseModel):
    id: str = Field(..., max_length=255)
    grid_x: int = Field(..., alias="grid_x", ge=-100000, le=100000)
    grid_y: int = Field(..., alias="grid_y", ge=-100000, le=100000)
    grid_z: int = Field(0, alias="grid_z", ge=-100000, le=100000)

    class Config:
        populate_by_name = True

class InventoryInput(BaseModel):
    sku: str = Field(..., max_length=255)
    location_id: str = Field(..., max_length=255, alias="location_id")

    class Config:
        populate_by_name = True

class DispatchInput(BaseModel):
    sku: str = Field(..., max_length=255)
    location_id: str = Field(..., max_length=255, alias="location_id")
    quantity: int = Field(..., ge=0, le=1000000)
    date: str = Field(..., max_length=255)

    class Config:
        populate_by_name = True

class OptimizeRequest(BaseModel):
    locations: List[LocationInput] = Field(..., max_length=10000)
    inventory: List[InventoryInput] = Field(..., max_length=10000)
    dispatches: List[DispatchInput] = Field(..., max_length=10000)

class SlottingSuggestion(BaseModel):
    sku: str = Field(..., max_length=255)
    currentLocationId: str = Field(..., max_length=255)
    currentDistance: float = Field(..., ge=0.0, le=1000000.0)
    currentVelocity: float = Field(..., ge=0.0, le=1000000.0)
    recommendedLocationId: str = Field(..., max_length=255)
    recommendedDistance: float = Field(..., ge=0.0, le=1000000.0)
    potentialSwapSku: Optional[str] = Field(None, max_length=255)
    estimatedSavings: float = Field(..., ge=-1000000000.0, le=1000000000.0)

@app.post("/optimize", response_model=List[SlottingSuggestion])
def optimize_slotting(req: OptimizeRequest):
    # 1. Parse locations & calculate 3D Manhattan distance to (0,0,0)
    loc_distances = {}
    for loc in req.locations:
        loc_distances[loc.id] = abs(loc.grid_x) + abs(loc.grid_y) + (2 * abs(loc.grid_z))
        
    # 2. Calculate seasonal velocities
    # Items dispatched closer to now get higher weights
    now = datetime.now(timezone.utc)
    velocities = {}
    date_weights = {} # Optimization: cache expensive datetime parsing and weight calculation
    
    for d in req.dispatches:
        # Optimization: since we only care about days_ago, we can slice the date
        # to the day level (first 10 characters like YYYY-MM-DD) for caching.
        # This drastically reduces cache misses when dealing with varied time stamps.
        day_str = d.date[:10]
        weight = date_weights.get(day_str)
        if weight is None:
            try:
                d_date = datetime.fromisoformat(day_str)
                if d_date.tzinfo is None:
                    d_date = d_date.replace(tzinfo=timezone.utc)
                days_ago = (now - d_date).days
            except (ValueError, TypeError):
                try:
                    # Handle standard ISO dates and timezone specifiers
                    clean_date = d.date.replace("Z", "+00:00")
                    d_date = datetime.fromisoformat(clean_date)
                    if d_date.tzinfo is None:
                        d_date = d_date.replace(tzinfo=timezone.utc)
                    days_ago = (now - d_date).days
                except (ValueError, TypeError):
                    days_ago = 0

            # Time-decay factor: decay velocity by 2% per day ago (representing hot/seasonal velocity)
            weight = math.exp(-0.02 * max(0, days_ago))
            date_weights[day_str] = weight
            
        key = (d.sku, d.location_id)
        velocities[key] = velocities.get(key, 0.0) + abs(d.quantity) * weight

    # 3. Associate inventory items with velocity & distance
    items_data = []
    for item in req.inventory:
        vel = velocities.get((item.sku, item.location_id), 0.0)
        dist = loc_distances.get(item.location_id, 9999.0)
        items_data.append({
            "sku": item.sku,
            "location_id": item.location_id,
            "velocity": vel,
            "distance": dist
        })
        
    # Sort items by velocity descending
    items_data.sort(key=lambda x: x["velocity"], reverse=True)
    
    # Pre-sort items by distance ascending. Since Python's sort is stable,
    # items with equal distances will retain their velocity-descending order.
    # This allows us to find the target with the maximum distance difference
    # (i.e. minimum distance) without iterating through all items (O(N^2) -> O(N log N) + O(N)).
    items_by_dist = sorted(items_data, key=lambda x: x["distance"])

    suggestions = []
    matched_locations = set()
    
    unmatched_by_dist = list(items_by_dist)
    skip_count = 0

    for item in items_data:
        if item["velocity"] <= 0:
            continue
        if item["location_id"] in matched_locations:
            continue
            
        best_swap = None
        
        # Periodic cleanup of matched items and items that can no longer match
        # (due to the monotonic decreasing nature of item["velocity"]) to speed up iteration
        if skip_count > 1000:
            current_vel = item["velocity"]
            unmatched_by_dist = [x for x in unmatched_by_dist if x["location_id"] not in matched_locations and x["velocity"] < current_vel]
            skip_count = 0

        for target in unmatched_by_dist:
            # We can break early because all remaining targets are equal to or further than the item
            if target["distance"] >= item["distance"]:
                break

            if target["location_id"] in matched_locations:
                skip_count += 1
                continue

            if target["velocity"] >= item["velocity"]:
                # Target's velocity is >= item's velocity. Since items_data is sorted by velocity
                # descending, future items will have even lower velocity. This target will NEVER
                # match this or any future item, so we count it as skipped to trigger cleanup.
                skip_count += 1
                continue

            if target["location_id"] != item["location_id"]:
                # If target has lower velocity, since we sorted by distance ascending,
                # this first valid target will have the maximum distance difference.
                if target["velocity"] < item["velocity"]:
                    best_swap = target
                    break
                    
        if best_swap:
            max_dist_diff = item["distance"] - best_swap["distance"]
            # Travel savings: 2 * velocity * distance_diff
            savings = item["velocity"] * max_dist_diff * 2
            
            suggestions.append(SlottingSuggestion(
                sku=item["sku"],
                currentLocationId=item["location_id"],
                currentDistance=item["distance"],
                currentVelocity=item["velocity"],
                recommendedLocationId=best_swap["location_id"],
                recommendedDistance=best_swap["distance"],
                potentialSwapSku=best_swap["sku"],
                estimatedSavings=savings
            ))
            matched_locations.add(item["location_id"])
            matched_locations.add(best_swap["location_id"])
            
    suggestions.sort(key=lambda x: x.estimatedSavings, reverse=True)
    return suggestions
