"""
Monitor Agent
=============
Monitors active transactions for SLA compliance.
In production: polls ERP/logistics APIs every 6 hours.

FIXED:
  - Replaced random.randint with real elapsed-day calculation from contract.signed_at.
  - Simulation is now deterministic and grounded in actual contract timestamps.
  - Still simulates dispatch status (replace with ERP/TMS API call in production).
"""

import json
import random
from datetime import datetime, timedelta
from utils.logger import setup_logger
from utils.llm_client import get_anthropic_client

logger = setup_logger("monitor_agent")
client = get_anthropic_client()


def clean_json(raw):
    raw = raw.strip()
    if "```" in raw:
        parts = raw.split("```")
        raw = parts[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return raw.strip()


SYSTEM_PROMPT = """You are a B2B Transaction Monitor Agent.

Given a transaction context (contract details, deal terms, logistics data),
assess the current health of the transaction.

Check:
1. Is the delivery on track given the contracted delivery_days?
2. Is payment expected on time per payment_terms?
3. Are there any risk signals?

Return ONLY a valid JSON object. No markdown. Example:
{
  "health_score": 85,
  "delivery_status": "on_track",
  "payment_status": "on_track",
  "breach_detected": false,
  "breach_type": null,
  "days_delayed": 0,
  "risk_signals": [],
  "recommendation": "no_action",
  "notes": "Shipment dispatched on day 18, within 25-day window"
}

delivery_status: "on_track" | "at_risk" | "breached"
payment_status: "on_track" | "at_risk" | "overdue"
recommendation: "no_action" | "send_reminder" | "trigger_enforcement"
"""


class MonitorAgent:
    async def run(self, context: dict) -> dict:
        logger.info("Running SLA monitoring check")

        deal = context.get("deal", {})
        contract = context.get("contract", {})
        delivery_days = int(deal.get("delivery_days", 30))

        # Compute real elapsed days from the contract's signed_at timestamp.
        # ContractAgent now saves this field. Fall back to 0 if somehow missing.
        signed_at_str = contract.get("signed_at")
        if signed_at_str:
            try:
                signed_at = datetime.fromisoformat(signed_at_str)
                days_elapsed = (datetime.utcnow() - signed_at).days
            except (ValueError, TypeError):
                logger.warning("Could not parse signed_at timestamp, defaulting to 0 days elapsed")
                days_elapsed = 0
        else:
            # Contract was just created in this same run — 0 days have passed
            days_elapsed = 0

        # Simulate dispatch status.
        # In production: replace with a real ERP/TMS API call.
        # Using days_elapsed as seed makes it deterministic per transaction.
        rng = random.Random(contract.get("contract_id", "seed"))
        if days_elapsed >= 3:
            # After 3 real days, simulate that dispatch happened on a reasonable day
            simulated_dispatch_day = rng.randint(1, min(days_elapsed, delivery_days - 3) or 1)
            simulated_dispatched = True
        else:
            simulated_dispatched = False
            simulated_dispatch_day = None

        days_delayed = max(0, days_elapsed - delivery_days)

        user_message = f"""
Monitor this active B2B transaction:

CONTRACT ID          : {contract.get('contract_id', 'N/A')}
PRODUCT              : {deal.get('product')}
QUANTITY             : {deal.get('quantity')} units
CONTRACTED DELIVERY  : {delivery_days} days from signing
PAYMENT TERMS        : {deal.get('payment_terms')}
TOTAL VALUE          : ₹{deal.get('total_value', 0):,}

LOGISTICS DATA:
  Days elapsed since contract  : {days_elapsed}
  Goods dispatched             : {'Yes, on day ' + str(simulated_dispatch_day) if simulated_dispatched else 'Not yet dispatched'}
  Current location             : {'In transit - regional hub' if simulated_dispatched else 'Awaiting dispatch'}
  Days past delivery deadline  : {days_delayed}

PAYMENT DATA:
  Payment due in               : {deal.get('payment_terms', 'net_30').replace('net_', '')} days from delivery
  Payment received             : No (not yet due)

Assess the transaction health and return your JSON report.
"""

        if client is None:
            breached = days_delayed > 0 and not simulated_dispatched
            health = 88 if days_delayed == 0 else max(35, 75 - days_delayed * 6)
            result = {
                "health_score": health,
                "delivery_status": "on_track" if days_delayed == 0 else "at_risk" if days_delayed <= 2 else "breached",
                "payment_status": "on_track",
                "breach_detected": breached,
                "breach_type": "delivery_delay" if breached else None,
                "days_delayed": days_delayed,
                "risk_signals": [] if days_delayed == 0 else ["dispatch_delay"],
                "recommendation": "no_action" if days_delayed == 0 else "send_reminder" if days_delayed <= 2 else "trigger_enforcement",
                "notes": f"Real elapsed time: {days_elapsed} days. Delivery window: {delivery_days} days."
            }
        else:
            response = client.messages.create(
                model="claude-haiku-4-5",
                max_tokens=500,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_message}]
            )
            raw = response.content[0].text.strip()
            result = json.loads(clean_json(raw))

        result["checked_at"] = datetime.utcnow().isoformat()
        result["days_elapsed"] = days_elapsed

        status_icon = "[OK]" if result["health_score"] >= 70 else "[WARN]" if result["health_score"] >= 50 else "[ALERT]"

        print(f"\n[Monitor Agent]")
        print(f"  Health Score    : {result['health_score']}/100  {status_icon}")
        print(f"  Delivery Status : {result['delivery_status']}")
        print(f"  Payment Status  : {result['payment_status']}")
        print(f"  Days Elapsed    : {days_elapsed} (real)")
        print(f"  Days Delayed    : {days_delayed}")
        print(f"  Breach Detected : {'YES' if result.get('breach_detected') else 'No'}")
        if result.get("risk_signals"):
            print(f"  Risk Signals    : {', '.join(result['risk_signals'])}")
        print(f"  Action          : {result.get('recommendation', 'no_action').upper()}")

        return result
