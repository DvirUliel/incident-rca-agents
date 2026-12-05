"""Steady synthetic traffic against the gateway.

Open-loop: requests start on a fixed schedule whether or not earlier ones finished,
like real users. A closed loop (wait for each response) would slow down when the system
slows down and hide the very problems we want to create.
"""

import asyncio
import os
import random
from collections import Counter
from time import monotonic

import httpx

GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://localhost:8081")
RPS = float(os.environ.get("RPS", "5"))
MAX_IN_FLIGHT = 200
# Older mobile clients don't send currency; the API has always defaulted it to USD.
SHARE_WITHOUT_CURRENCY = 0.3
REPORT_EVERY_S = 10

stats: Counter[str] = Counter()
recent_order_ids: list[int] = []


async def checkout(client: httpx.AsyncClient) -> None:
    body: dict[str, object] = {
        "customer_id": f"cus_{random.randint(1, 500)}",
        "amount": round(random.uniform(5, 300), 2),
    }
    if random.random() > SHARE_WITHOUT_CURRENCY:
        body["currency"] = random.choice(["USD", "EUR", "ILS"])
    response = await client.post(f"{GATEWAY_URL}/checkout", json=body)
    stats[str(response.status_code)] += 1
    if response.status_code == 201:
        recent_order_ids.append(response.json()["order_id"])
        del recent_order_ids[:-100]


async def lookup(client: httpx.AsyncClient) -> None:
    order_id = random.choice(recent_order_ids)
    response = await client.get(f"{GATEWAY_URL}/orders/{order_id}")
    stats[str(response.status_code)] += 1


async def one_request(client: httpx.AsyncClient, limit: asyncio.Semaphore) -> None:
    async with limit:
        try:
            if recent_order_ids and random.random() < 0.2:
                await lookup(client)
            else:
                await checkout(client)
        except httpx.HTTPError as exc:
            stats[type(exc).__name__] += 1


async def main() -> None:
    limit = asyncio.Semaphore(MAX_IN_FLIGHT)
    tasks: set[asyncio.Task[None]] = set()
    last_report = monotonic()
    async with httpx.AsyncClient(timeout=10) as client:
        while True:
            task = asyncio.create_task(one_request(client, limit))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
            await asyncio.sleep(random.expovariate(RPS))

            if monotonic() - last_report > REPORT_EVERY_S:
                print(f"loadgen rps={RPS} in_flight={len(tasks)} {dict(stats)}", flush=True)
                stats.clear()
                last_report = monotonic()


if __name__ == "__main__":
    asyncio.run(main())
