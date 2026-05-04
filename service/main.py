"""
service/main.py
────────────────────────────────────────────────────────────────
Paid stock-price API protected by the Machine Payments Protocol.

Every request to GET /api/stock-price must be accompanied by a
valid MPP payment credential. Without one, the server returns
HTTP 402 with a challenge that tells the caller exactly how much
to pay, in which token, and to which address on Tempo.

The pympp library handles all challenge/credential verification —
we just call mpp.charge() in each route handler.

Endpoints
─────────
GET  /api/stock-price?symbol=AAPL   →  paid ($PRICE_PER_CALL USDC)
GET  /api/health                    →  free health-check
GET  /payments                      →  payment log (JSON)
"""

import os
import random
import secrets
from datetime import datetime, timezone
from typing import Any

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mpp import Challenge
from mpp.server import Mpp
from mpp.methods.tempo import tempo, ChargeIntent, CHAIN_ID, TESTNET_CHAIN_ID

load_dotenv()

# ── Config ──────────────────────────────────────────────────────────────────
USDC_CONTRACT: str = os.environ["USDC_CONTRACT"]
RECIPIENT_ADDRESS: str = os.environ["RECIPIENT_ADDRESS"]
MPP_SECRET_KEY: str = os.environ.get("MPP_SECRET_KEY", secrets.token_hex(32))
PRICE_PER_CALL: str = os.environ.get("PRICE_PER_CALL", "0.01")
TEMPO_TESTNET: bool = os.environ.get("TEMPO_TESTNET", "true").lower() == "true"
DASHBOARD_URL: str = os.environ.get("DASHBOARD_URL", "http://localhost:8080")

# ── MPP setup ───────────────────────────────────────────────────────────────
mpp = Mpp.create(
    method=tempo(
        currency=USDC_CONTRACT,
        recipient=RECIPIENT_ADDRESS,
        intents={"charge": ChargeIntent()},
        chain_id=TESTNET_CHAIN_ID if TEMPO_TESTNET else CHAIN_ID,
    ),
    secret_key=MPP_SECRET_KEY,
)

# ── App ─────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Tempo MPP Stock-Price Service",
    description="Pay-per-request stock data API using the Machine Payments Protocol",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory payment log (use a DB in production)
payment_log: list[dict[str, Any]] = []

# ── Mock stock data ──────────────────────────────────────────────────────────
MOCK_PRICES: dict[str, float] = {
    "AAPL": 213.50,
    "MSFT": 415.20,
    "GOOGL": 178.90,
    "NVDA": 890.40,
    "TSLA": 241.10,
    "AMZN": 196.70,
    "META": 524.80,
    "BTC":  95200.00,
    "ETH":  3410.00,
    "SOL":  178.50,
}


def _mock_price(symbol: str) -> dict[str, Any]:
    """Return a fake price with small random drift."""
    base = MOCK_PRICES.get(symbol.upper(), 100.0)
    drift = random.uniform(-0.5, 0.5) / 100
    price = round(base * (1 + drift), 2)
    return {
        "symbol": symbol.upper(),
        "price": price,
        "currency": "USD",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source": "tempo-mpp-poc (mock data)",
    }


async def _notify_dashboard(event: dict[str, Any]) -> None:
    """Best-effort POST to the dashboard's event endpoint."""
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            await client.post(f"{DASHBOARD_URL}/events", json=event)
    except Exception:
        pass  # Dashboard is optional; never block the response


# ── Routes ───────────────────────────────────────────────────────────────────

@app.get("/api/health")
async def health() -> dict[str, str]:
    """Free endpoint — no payment required."""
    return {"status": "ok", "service": "tempo-mpp-poc"}


@app.get("/api/stock-price")
async def stock_price(symbol: str, request: Request) -> JSONResponse:
    """
    Paid endpoint. Returns a stock price after verifying an MPP payment.

    Without a valid credential → HTTP 402 + WWW-Authenticate challenge.
    With a valid credential    → HTTP 200 + price data.
    """
    result = await mpp.charge(
        authorization=request.headers.get("Authorization"),
        amount=PRICE_PER_CALL,
    )

    if isinstance(result, Challenge):
        # No valid payment credential — issue the 402 challenge
        return JSONResponse(
            status_code=402,
            content={
                "error": "Payment required",
                "detail": f"Pay {PRICE_PER_CALL} USDC on Tempo to access this endpoint.",
                "amount": PRICE_PER_CALL,
                "currency": "USDC",
                "recipient": RECIPIENT_ADDRESS,
            },
            headers={"WWW-Authenticate": result.to_www_authenticate(mpp.realm)},
        )

    credential, receipt = result
    data = _mock_price(symbol)

    # Record the payment
    event: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "payer": credential.source,
        "amount": PRICE_PER_CALL,
        "currency": "USDC",
        "symbol": symbol.upper(),
        "tx_hash": getattr(receipt, "reference", "n/a"),
        "network": "tempo-testnet" if TEMPO_TESTNET else "tempo-mainnet",
    }
    payment_log.append(event)
    await _notify_dashboard(event)

    return JSONResponse(
        status_code=200,
        content={
            "data": data,
            "payment": {
                "payer": credential.source,
                "amount": PRICE_PER_CALL,
                "currency": "USDC",
                "network": event["network"],
            },
        },
    )


@app.get("/payments")
async def get_payments() -> JSONResponse:
    """Return the full payment log (useful for the dashboard)."""
    return JSONResponse(
        content={
            "total_calls": len(payment_log),
            "total_earned_usdc": round(len(payment_log) * float(PRICE_PER_CALL), 6),
            "payments": payment_log,
        }
    )
