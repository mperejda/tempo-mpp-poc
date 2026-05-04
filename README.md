# Tempo MPP Agentic Payments — Python POC

A self-contained proof-of-concept demonstrating the Machine Payments Protocol (MPP)
on the Tempo blockchain. An AI agent autonomously pays for each API call in USDC
using the HTTP 402 challenge-response flow — no human intervention required.

## Structure

```
tempo-mpp-poc/
├── service/          # FastAPI paid data API with MPP gateway
│   ├── main.py
│   └── requirements.txt
├── agent/            # Autonomous agent using pympp client
│   ├── main.py
│   └── requirements.txt
├── dashboard/        # Simple FastAPI dashboard to watch payments live
│   ├── main.py
│   └── requirements.txt
└── .env.example      # Environment variable template
```

## Prerequisites

- Python 3.10+
- A funded Tempo testnet wallet (see setup below)

## Quick Setup

### 1. Get a Tempo wallet + testnet funds

```bash
# Install the mppx CLI (Node.js required for the CLI only)
npx mppx account create

# View your address and private key
npx mppx account view --show-key

# Fund with testnet USDC from the Tempo faucet:
# https://faucet.tempo.xyz
```

Copy your private key — you'll need it for AGENT_PRIVATE_KEY below.
Your service wallet (RECIPIENT_ADDRESS) can be any Tempo address you control.

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env with your keys
```

### 3. Run the service (terminal 1)

```bash
cd service
pip install -r requirements.txt
uvicorn main:app --port 8000 --reload
```

### 4. Run the agent (terminal 2)

```bash
cd agent
pip install -r requirements.txt
python main.py
```

### 5. Run the dashboard (terminal 3, optional)

```bash
cd dashboard
pip install -r requirements.txt
uvicorn main:app --port 8080 --reload
# Open http://localhost:8080
```

## How It Works

1. **Agent** calls `GET /api/stock-price?symbol=AAPL` on the service
2. **Service** returns HTTP 402 with payment challenge (price=$0.01, currency=USDC)
3. **pympp client** parses the challenge, signs a USDC tx, submits to Tempo (~0.6s)
4. **Agent** retries with signed payment credential in Authorization header
5. **Service** verifies on-chain payment, returns stock price data
6. **Dashboard** shows live payment log with wallet balance drain

## Switching to Mainnet

In `.env`, set `TEMPO_TESTNET=false` and use mainnet USDC:
`USDC_CONTRACT=0x20c000000000000000000000b9537d11c60e8b50`

## References

- MPP Python SDK: https://mpp.dev/sdk/python
- Tempo docs: https://docs.tempo.xyz
- Tempo faucet: https://faucet.tempo.xyz
