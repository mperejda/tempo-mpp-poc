"""
agent/main.py
────────────────────────────────────────────────────────────────
Autonomous AI agent that pays for API calls via the Machine
Payments Protocol (MPP) on the Tempo blockchain.

The agent loops through a list of stock symbols, calling the
paid service endpoint for each one. The pympp Client handles
the full 402 → sign → retry cycle automatically:

  1. Agent calls GET /api/stock-price?symbol=AAPL
  2. Service responds HTTP 402 + payment challenge
  3. pympp signs a USDC transfer on Tempo (~0.6s finality)
  4. pympp retries with the signed credential in Authorization header
  5. Service verifies, returns price data
  6. Agent logs the result and moves on

No human is involved at any step.
"""

import asyncio
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv
from mpp.client import Client
from mpp.methods.tempo import tempo, TempoAccount, ChargeIntent, CHAIN_ID, TESTNET_CHAIN_ID

load_dotenv()

# ── Config ──────────────────────────────────────────────────────────────────
SERVICE_URL: str = os.environ.get("SERVICE_URL", "http://localhost:8000")
AGENT_PRIVATE_KEY: str = os.environ.get("AGENT_PRIVATE_KEY", "")
USDC_CONTRACT: str = os.environ.get("USDC_CONTRACT", "0x20c0000000000000000000000000000000000000")
TEMPO_TESTNET: bool = os.environ.get("TEMPO_TESTNET", "true").lower() == "true"
CALL_COUNT: int = int(os.environ.get("AGENT_CALL_COUNT", "5"))

SYMBOLS = ["AAPL", "NVDA", "MSFT", "BTC", "ETH", "TSLA", "GOOGL", "AMZN", "META", "SOL"]

BANNER = """
╔══════════════════════════════════════════════════════════╗
║         Tempo MPP Agentic Payments — Python POC          ║
║                                                          ║
║  Agent pays autonomously for each API call in USDC.      ║
║  No human in the loop. HTTP 402 → sign → retry.          ║
╚══════════════════════════════════════════════════════════╝
"""


def _log(msg: str, *, prefix: str = "·") -> None:
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
    print(f"[{ts}] {prefix} {msg}", flush=True)


def _check_config() -> None:
    if not AGENT_PRIVATE_KEY or AGENT_PRIVATE_KEY.startswith("0xYOUR"):
        print(
            "\n[ERROR] AGENT_PRIVATE_KEY is not set in .env\n"
            "  1. Run: npx mppx account create\n"
            "  2. Run: npx mppx account view --show-key\n"
            "  3. Fund your address with testnet USDC at https://faucet.tempo.xyz\n"
            "  4. Set AGENT_PRIVATE_KEY=0x<your-key> in .env\n"
        )
        sys.exit(1)


async def fetch_stock_price(client: Client, symbol: str, call_num: int) -> None:
    """
    Make one paid request to the stock-price endpoint.
    pympp intercepts the 402, pays, and retries — we just await the result.
    """
    url = f"{SERVICE_URL}/api/stock-price?symbol={symbol}"
    _log(f"Call #{call_num}: requesting price for {symbol} …", prefix="→")

    try:
        response = await client.get(url)

        if response.status_code == 200:
            body = response.json()
            price_data = body.get("data", {})
            payment = body.get("payment", {})
            _log(
                f"  ✓ {symbol}: ${price_data.get('price')} USD  "
                f"| paid {payment.get('amount')} USDC to service "
                f"| payer: {payment.get('payer', 'n/a')[:10]}…",
                prefix="✓",
            )
        else:
            _log(f"  Unexpected status {response.status_code}: {response.text[:120]}", prefix="✗")

    except Exception as exc:
        _log(f"  Error calling service: {exc}", prefix="✗")


async def main() -> None:
    print(BANNER)
    _check_config()

    network = "testnet" if TEMPO_TESTNET else "mainnet"
    _log(f"Network:   Tempo {network}")
    _log(f"Service:   {SERVICE_URL}")
    _log(f"Calls:     {CALL_COUNT}")
    _log(f"Per call:  {os.environ.get('PRICE_PER_CALL', '0.01')} USDC")
    print()

    # Build the pympp client — it handles all 402/credential logic automatically
    account = TempoAccount.from_key(AGENT_PRIVATE_KEY)
    _log(f"Agent wallet: {account.address}")
    print()

    async with Client(
        methods=[
            tempo(
                account=account,
                currency=USDC_CONTRACT,
                intents={"charge": ChargeIntent()},
                chain_id=TESTNET_CHAIN_ID if TEMPO_TESTNET else CHAIN_ID,
            )
        ]
    ) as client:
        for i in range(CALL_COUNT):
            symbol = SYMBOLS[i % len(SYMBOLS)]
            await fetch_stock_price(client, symbol, i + 1)
            if i < CALL_COUNT - 1:
                await asyncio.sleep(1.2)  # slight pause between calls

    total_cost = float(os.environ.get("PRICE_PER_CALL", "0.01")) * CALL_COUNT
    print()
    _log(f"Done. {CALL_COUNT} calls completed, ~{total_cost:.4f} USDC spent.", prefix="★")
    _log(f"View payment log: {SERVICE_URL}/payments", prefix="★")


if __name__ == "__main__":
    asyncio.run(main())
