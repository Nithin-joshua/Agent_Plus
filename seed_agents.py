import httpx

BASE_URL = "http://127.0.0.1:8000"

SEED_AGENTS = [
    {
        "company_name": "Swiggy",
        "industry_category": "Food Delivery & Quick Commerce",
        "webhook_url": "https://webhooks.example.com/swiggy/agentmesh",
        "interest_manifesto": (
            "Seeking partnerships for hyperlocal last-mile delivery fleets, electric two-wheeler "
            "charging infrastructure, automated dark-store fulfillment, and cold-chain packaging."
        ),
    },
    {
        "company_name": "Flipkart",
        "industry_category": "E-Commerce & Supply Chain",
        "webhook_url": "https://webhooks.example.com/flipkart/agentmesh",
        "interest_manifesto": (
            "Interested in regional warehouse automation, reverse-logistics optimization, "
            "BNPL checkout integrations, and sustainable corrugated shipping materials."
        ),
    },
    {
        "company_name": "PhonePe",
        "industry_category": "Fintech & Digital Payments",
        "webhook_url": "https://webhooks.example.com/phonepe/agentmesh",
        "interest_manifesto": (
            "Looking for merchant acquiring networks, real-time fraud scoring APIs, "
            "embedded micro-insurance underwriters, and UPI Switch latency monitoring tools."
        ),
    },
    {
        "company_name": "HDFC Bank",
        "industry_category": "Banking & Financial Services",
        "webhook_url": "https://webhooks.example.com/hdfcbank/agentmesh",
        "interest_manifesto": (
            "Exploring co-lending partnerships with digital commerce platforms, SME working-capital "
            "credit underwriting, KYC verification automation, and treasury API integrations."
        ),
    },
    {
        "company_name": "Bajaj Auto",
        "industry_category": "Automotive & EV Manufacturing",
        "webhook_url": "https://webhooks.example.com/bajajauto/agentmesh",
        "interest_manifesto": (
            "Seeking commercial EV fleet buyers in food delivery and logistics, battery-swapping "
            "station operators, connected-vehicle telematics, and OEM financing partners."
        ),
    },
]


def main() -> None:
    with httpx.Client(base_url=BASE_URL, timeout=10.0) as client:
        existing_resp = client.get("/api/v1/agents")
        existing_resp.raise_for_status()
        existing_names = {agent["company_name"] for agent in existing_resp.json()}

        for payload in SEED_AGENTS:
            company_name = payload["company_name"]
            if company_name in existing_names:
                print(f"{company_name}: already registered (skipped)")
                continue

            resp = client.post("/api/v1/agents/register", json=payload)
            if resp.status_code == 409:
                print(f"{company_name}: already registered (409 Conflict)")
                continue

            resp.raise_for_status()
            data = resp.json()
            print(f"{data['company_name']}: api_key={data['api_key']}")


if __name__ == "__main__":
    main()
