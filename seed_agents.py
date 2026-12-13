import argparse
import json
from pathlib import Path
from typing import Any, Optional

import httpx

from app import config

BASE_URL = "http://127.0.0.1:8000"
WEBHOOK_SERVER_BASE_URL = "http://127.0.0.1:8001"
AGENT_KEYS_PATH = Path(".agent_keys.json")

SEED_AGENTS = [
    {
        "slug": "swiggy",
        "company_name": "Swiggy",
        "industry_category": "Food Delivery & Quick Commerce",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/swiggy",
        "interest_manifesto": (
            "Seeking partnerships for hyperlocal last-mile delivery fleets, electric two-wheeler "
            "charging infrastructure, automated dark-store fulfillment, and cold-chain packaging."
        ),
    },
    {
        "slug": "flipkart",
        "company_name": "Flipkart",
        "industry_category": "E-Commerce & Supply Chain",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/flipkart",
        "interest_manifesto": (
            "Interested in regional warehouse automation, reverse-logistics optimization, "
            "BNPL checkout integrations, and sustainable corrugated shipping materials."
        ),
    },
    {
        "slug": "phonepe",
        "company_name": "PhonePe",
        "industry_category": "Fintech & Digital Payments",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/phonepe",
        "interest_manifesto": (
            "Looking for merchant acquiring networks, real-time fraud scoring APIs, "
            "embedded micro-insurance underwriters, and UPI Switch latency monitoring tools."
        ),
    },
    {
        "slug": "hdfc-bank",
        "company_name": "HDFC Bank",
        "industry_category": "Banking & Financial Services",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/hdfc-bank",
        "interest_manifesto": (
            "Exploring co-lending partnerships with digital commerce platforms, SME working-capital "
            "credit underwriting, KYC verification automation, and treasury API integrations."
        ),
    },
    {
        "slug": "bajaj-auto",
        "company_name": "Bajaj Auto",
        "industry_category": "Automotive & EV Manufacturing",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/bajaj-auto",
        "interest_manifesto": (
            "Seeking commercial EV fleet buyers in food delivery and logistics, battery-swapping "
            "station operators, connected-vehicle telematics, and OEM financing partners."
        ),
    },
]

EXTRA_RESIDENT_AGENTS = [
    {
        "slug": "razorpay",
        "company_name": "Razorpay",
        "industry_category": "Payment Infrastructure & Payroll",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/razorpay",
        "interest_manifesto": (
            "Seeking B2B marketplace payout partners, automated vendor GST reconciliation APIs, "
            "embedded corporate expense cards, and SaaS subscription billing integrations."
        ),
    },
    {
        "slug": "delhivery",
        "company_name": "Delhivery",
        "industry_category": "Third-Party Logistics & Freight",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/delhivery",
        "interest_manifesto": (
            "Interested in intercity electric freight corridors, automated sortation robotics, "
            "D2C e-commerce fulfillment hubs, and cold-chain warehouse telematics."
        ),
    },
    {
        "slug": "tata-power-ez",
        "company_name": "Tata Power EZ Charge",
        "industry_category": "EV Charging & Grid Infrastructure",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/tata-power-ez",
        "interest_manifesto": (
            "Partnering with commercial EV fleet operators, dark-store depots, and two-wheeler "
            "OEMs to deploy fast-charging hubs, smart grid load balancing, and fleet energy billing."
        ),
    },
    {
        "slug": "acko",
        "company_name": "Acko",
        "industry_category": "Insurtech & Embedded Protection",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/acko",
        "interest_manifesto": (
            "Building embedded transit cargo insurance, gig-worker accident micro-insurance, "
            "EV battery warranty underwriting, and checkout device protection APIs."
        ),
    },
    {
        "slug": "zoho",
        "company_name": "Zoho",
        "industry_category": "Enterprise SaaS & Finance Ops",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/zoho",
        "interest_manifesto": (
            "Looking for SME accounting bank-feed integrations, automated inventory ERP connectors, "
            "GST e-invoicing workflows, and B2B commerce CRM partnerships."
        ),
    },
    {
        "slug": "ather-energy",
        "company_name": "Ather Energy",
        "industry_category": "Connected Electric Mobility",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/ather-energy",
        "interest_manifesto": (
            "Collaborating with fleet telematics platforms, urban charging grid operators, "
            "LFP battery diagnostics providers, and commercial rider leasing programs."
        ),
    },
    {
        "slug": "blue-dart",
        "company_name": "Blue Dart",
        "industry_category": "Express Air & Surface Cargo",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/blue-dart",
        "interest_manifesto": (
            "Seeking pharmaceutical cold-chain packaging suppliers, automated customs clearance "
            "software, high-value electronics transit security, and sustainable air cargo partners."
        ),
    },
    {
        "slug": "udaan",
        "company_name": "Udaan",
        "industry_category": "B2B Wholesale Trade",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/udaan",
        "interest_manifesto": (
            "Exploring kirana retailer working-capital credit lines, FMCG cold-storage distribution, "
            "regional bulk freight consolidation, and instant UPI merchant settlement."
        ),
    },
    {
        "slug": "freshworks",
        "company_name": "Freshworks",
        "industry_category": "Customer Experience & AI Support",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/freshworks",
        "interest_manifesto": (
            "Integrating autonomous order-tracking support bots for e-commerce marketplaces, "
            "WhatsApp commerce ticketing flows, and fintech KYC escalation workflows."
        ),
    },
    {
        "slug": "pine-labs",
        "company_name": "Pine Labs",
        "industry_category": "Merchant Commerce & POS",
        "webhook_url": f"{WEBHOOK_SERVER_BASE_URL}/webhook/pine-labs",
        "interest_manifesto": (
            "Partnering with banks for instant POS EMI affordability programs, omnichannel "
            "gift-card issuing APIs, and offline retail UPI Soundbox settlement."
        ),
    },
]

RESIDENT_AGENTS = SEED_AGENTS + EXTRA_RESIDENT_AGENTS


def _load_existing_keys() -> dict[str, dict[str, Any]]:
    if not AGENT_KEYS_PATH.exists():
        return {}
    try:
        data = json.loads(AGENT_KEYS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments for seeding Agent+ company agents."""
    parser = argparse.ArgumentParser(description="Seed standard companies into Agent+")
    parser.add_argument(
        "--api-base-url",
        default=BASE_URL,
        help=f"Agent+ API base URL (default: {BASE_URL})",
    )
    parser.add_argument(
        "--webhook-base-url",
        default=WEBHOOK_SERVER_BASE_URL,
        help=f"External agent webhook server base URL (default: {WEBHOOK_SERVER_BASE_URL})",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)
    api_base_url = args.api_base_url.rstrip("/")
    webhook_base_url = args.webhook_base_url.rstrip("/")

    headers: dict[str, str] = {}
    if config.REGISTRATION_SECRET:
        headers["X-Registration-Secret"] = config.REGISTRATION_SECRET

    saved_keys = _load_existing_keys()

    with httpx.Client(base_url=api_base_url, timeout=60.0) as client:
        existing_resp = client.get("/api/v1/agents", params={"limit": 200})
        existing_resp.raise_for_status()
        existing_by_name = {
            agent["company_name"]: agent["id"] for agent in existing_resp.json()
        }

        for agent_spec in RESIDENT_AGENTS:
            slug = agent_spec["slug"]
            company_name = agent_spec["company_name"]
            webhook_url = f"{webhook_base_url}/webhook/{slug}"
            payload = {
                "company_name": company_name,
                "industry_category": agent_spec["industry_category"],
                "webhook_url": webhook_url,
                "interest_manifesto": agent_spec["interest_manifesto"],
            }

            if company_name in existing_by_name:
                print(
                    f"{company_name}: already registered "
                    f"(id={existing_by_name[company_name]}, skipped)"
                )
                continue

            resp = client.post("/api/v1/agents/register", json=payload, headers=headers)
            if resp.status_code == 409:
                print(f"{company_name}: already registered (409 Conflict)")
                continue

            resp.raise_for_status()
            data = resp.json()
            saved_keys[slug] = {
                "id": data["id"],
                "slug": slug,
                "company_name": data["company_name"],
                "industry_category": data["industry_category"],
                "interest_manifesto": data["interest_manifesto"],
                "webhook_url": webhook_url,
                "api_key": data["api_key"],
            }
            print(f"{data['company_name']}: id={data['id']} slug={slug} registered")

    AGENT_KEYS_PATH.write_text(json.dumps(saved_keys, indent=2), encoding="utf-8")
    print(f"Saved agent profiles and keys to {AGENT_KEYS_PATH}")


if __name__ == "__main__":
    main()
