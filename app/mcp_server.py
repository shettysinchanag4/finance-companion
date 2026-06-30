import json
import os
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("finance-companion")

DB_FILE = os.path.join(os.path.dirname(__file__), "finance_data.json")

def load_data():
    if not os.path.exists(DB_FILE):
        return {
            "transactions": [],
            "budgets": {
                "dining": 300.0,
                "groceries": 400.0,
                "entertainment": 150.0,
                "utilities": 200.0
            },
            "subscriptions": []
        }
    try:
        with open(DB_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {"transactions": [], "budgets": {}, "subscriptions": []}

def save_data(data):
    with open(DB_FILE, "w") as f:
        json.dump(data, f, indent=2)

@mcp.tool()
def add_transaction(amount: float, category: str, date: str, description: str) -> str:
    """Add a new transaction to the logs.
    
    Args:
        amount: The transaction amount.
        category: The category (e.g. dining, groceries, entertainment).
        date: The date of transaction (YYYY-MM-DD).
        description: Description of the transaction.
    """
    data = load_data()
    transaction = {
        "amount": amount,
        "category": category.lower(),
        "date": date,
        "description": description
    }
    data["transactions"].append(transaction)
    save_data(data)
    return f"Successfully added transaction of ${amount} for {description} in {category}."

@mcp.tool()
def get_transactions() -> str:
    """Retrieve all logged transactions."""
    data = load_data()
    if not data["transactions"]:
        return "No transactions logged yet."
    return json.dumps(data["transactions"], indent=2)

@mcp.tool()
def get_budgets() -> str:
    """Retrieve all current budget categories and their limits."""
    data = load_data()
    return json.dumps(data["budgets"], indent=2)

@mcp.tool()
def set_budget(category: str, limit: float) -> str:
    """Set or update the budget limit for a category.
    
    Args:
        category: The category name.
        limit: The budget limit amount.
    """
    data = load_data()
    data["budgets"][category.lower()] = limit
    save_data(data)
    return f"Budget limit for {category} set to ${limit}."

@mcp.tool()
def get_subscriptions() -> str:
    """Retrieve all active subscriptions and their details."""
    data = load_data()
    if not data["subscriptions"]:
        return "No subscriptions tracked yet."
    return json.dumps(data["subscriptions"], indent=2)

@mcp.tool()
def add_subscription(name: str, cost: float, billing_cycle: str, next_renewal: str) -> str:
    """Add a recurring subscription.
    
    Args:
        name: Name of the subscription (e.g. Netflix, Spotify).
        cost: The cost per cycle.
        billing_cycle: The cycle (e.g. monthly, annual).
        next_renewal: Next renewal date (YYYY-MM-DD).
    """
    data = load_data()
    sub = {
        "name": name,
        "cost": cost,
        "billing_cycle": billing_cycle,
        "next_renewal": next_renewal
    }
    data["subscriptions"].append(sub)
    save_data(data)
    return f"Successfully added subscription for {name} (${cost}/{billing_cycle})."

if __name__ == "__main__":
    mcp.run()
