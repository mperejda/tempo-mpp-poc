"""
dashboard/main.py
────────────────────────────────────────────────────────────────
Minimal dashboard that shows live payment events from the service.

The service POSTs each verified payment to POST /events here.
The browser subscribes to GET /stream (Server-Sent Events) and
renders each payment as it arrives — no polling, no JS framework.

Open http://localhost:8080 after starting all three processes.
"""

import asyncio
import json
import os
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse

load_dotenv()

SERVICE_URL: str = os.environ.get("SERVICE_URL", "http://localhost:8000")

app = FastAPI(title="Tempo MPP Dashboard")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# In-memory event store
events: list[dict[str, Any]] = []
# Async queues for SSE clients
_subscribers: list[asyncio.Queue] = []


def _broadcast(event: dict[str, Any]) -> None:
    for q in list(_subscribers):  # snapshot to avoid mutation during iteration
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            pass


@app.post("/events")
async def receive_event(request: Request) -> dict:
    """The service POSTs here whenever a payment is verified."""
    body = await request.json()
    body["received_at"] = datetime.now(timezone.utc).isoformat()
    events.append(body)
    _broadcast(body)
    return {"ok": True}


async def _event_generator(queue: asyncio.Queue) -> AsyncGenerator[str, None]:
    # Send all historical events first
    for ev in events:
        yield f"data: {json.dumps(ev)}\n\n"
    # Then stream live events
    while True:
        try:
            ev = await asyncio.wait_for(queue.get(), timeout=25.0)
            yield f"data: {json.dumps(ev)}\n\n"
        except asyncio.TimeoutError:
            yield ": keepalive\n\n"
        except asyncio.CancelledError:
            return


@app.get("/stream")
async def stream() -> StreamingResponse:
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    _subscribers.append(queue)

    async def cleanup_generator():
        try:
            async for chunk in _event_generator(queue):
                yield chunk
        finally:
            try:
                _subscribers.remove(queue)
            except ValueError:
                pass

    return StreamingResponse(cleanup_generator(), media_type="text/event-stream")


@app.get("/", response_class=HTMLResponse)
async def dashboard() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Tempo MPP Dashboard</title>
<style>
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    background: #0f0f11;
    color: #e2e0d8;
    min-height: 100vh;
    padding: 2rem;
  }
  h1 { font-size: 1.4rem; font-weight: 500; color: #fff; margin-bottom: 0.25rem; }
  .subtitle { font-size: 0.82rem; color: #666; margin-bottom: 2rem; }
  .stats {
    display: flex; gap: 1.5rem; margin-bottom: 2rem; flex-wrap: wrap;
  }
  .stat {
    background: #1a1a1e; border: 1px solid #2a2a30; border-radius: 10px;
    padding: 1rem 1.4rem; min-width: 150px;
  }
  .stat-label { font-size: 0.72rem; color: #666; text-transform: uppercase; letter-spacing: 0.05em; }
  .stat-value { font-size: 1.8rem; font-weight: 500; color: #fff; margin-top: 0.2rem; }
  .stat-value.green { color: #4ade80; }
  table {
    width: 100%; border-collapse: collapse; font-size: 0.83rem;
    background: #1a1a1e; border-radius: 10px; overflow: hidden;
    border: 1px solid #2a2a30;
  }
  thead th {
    padding: 0.7rem 1rem; text-align: left; font-weight: 500;
    color: #888; background: #141417; border-bottom: 1px solid #2a2a30;
    font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em;
  }
  tbody tr { border-bottom: 1px solid #22222a; transition: background 0.15s; }
  tbody tr:last-child { border-bottom: none; }
  tbody tr:hover { background: #22222a; }
  tbody tr.new { animation: flash 0.8s ease-out; }
  @keyframes flash {
    0% { background: #1a3a1a; }
    100% { background: transparent; }
  }
  td { padding: 0.65rem 1rem; color: #ccc; }
  td.mono { font-family: "SF Mono", ui-monospace, monospace; font-size: 0.78rem; }
  td.green { color: #4ade80; }
  td.blue  { color: #60a5fa; }
  .pill {
    display: inline-block; padding: 0.15rem 0.55rem; border-radius: 99px;
    font-size: 0.7rem; font-weight: 500;
    background: #1e3a1e; color: #4ade80; border: 1px solid #2a5a2a;
  }
  #empty { color: #444; padding: 2rem 1rem; text-align: center; }
  .status { font-size: 0.75rem; color: #555; margin-top: 1.5rem; }
  .dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%;
         background: #4ade80; margin-right: 5px; animation: pulse 2s infinite; }
  @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.4} }
</style>
</head>
<body>
<h1>Tempo MPP — Live Payment Dashboard</h1>
<p class="subtitle">Each row = one autonomous agent payment verified on Tempo blockchain</p>

<div class="stats">
  <div class="stat">
    <div class="stat-label">Total calls</div>
    <div class="stat-value" id="stat-calls">0</div>
  </div>
  <div class="stat">
    <div class="stat-label">USDC earned</div>
    <div class="stat-value green" id="stat-earned">$0.00</div>
  </div>
  <div class="stat">
    <div class="stat-label">Network</div>
    <div class="stat-value" style="font-size:1rem;padding-top:0.5rem" id="stat-network">—</div>
  </div>
</div>

<table>
  <thead>
    <tr>
      <th>Time</th>
      <th>Symbol</th>
      <th>Amount</th>
      <th>Payer (agent wallet)</th>
      <th>Tx hash</th>
      <th>Status</th>
    </tr>
  </thead>
  <tbody id="tbody">
    <tr id="empty"><td colspan="6">Waiting for payments… start the agent to see events appear here.</td></tr>
  </tbody>
</table>

<p class="status"><span class="dot"></span>Connected — listening for payment events</p>

<script>
  let totalCalls = 0;
  let totalEarned = 0;

  const source = new EventSource('/stream');

  source.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    const empty = document.getElementById('empty');
    if (empty) empty.remove();

    totalCalls++;
    totalEarned += parseFloat(ev.amount || 0);

    document.getElementById('stat-calls').textContent = totalCalls;
    document.getElementById('stat-earned').textContent = '$' + totalEarned.toFixed(4);
    document.getElementById('stat-network').textContent = ev.network || '—';

    const payer = (ev.payer || '').slice(0, 8) + '…' + (ev.payer || '').slice(-6);
    const txHash = ev.tx_hash === 'n/a' ? '—' :
      (ev.tx_hash || '').slice(0, 8) + '…' + (ev.tx_hash || '').slice(-6);

    const time = new Date(ev.timestamp).toLocaleTimeString();

    const row = document.createElement('tr');
    row.className = 'new';
    row.innerHTML = `
      <td class="mono">${time}</td>
      <td class="blue">${ev.symbol || '—'}</td>
      <td class="green">$${parseFloat(ev.amount || 0).toFixed(4)} ${ev.currency || 'USDC'}</td>
      <td class="mono">${payer}</td>
      <td class="mono">${txHash}</td>
      <td><span class="pill">verified</span></td>
    `;

    const tbody = document.getElementById('tbody');
    tbody.insertBefore(row, tbody.firstChild);
  };

  source.onerror = () => {
    document.querySelector('.status').innerHTML =
      '<span style="color:#f87171">● Disconnected — is the dashboard server running?</span>';
  };
</script>
</body>
</html>
"""
