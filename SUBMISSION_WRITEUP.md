# SUBMISSION WRITEUP — FinanceCompanion

## Problem Statement

Managing personal finances is a common yet cognitively demanding task. Most people juggle multiple tools to track spending, set budgets, and manage subscriptions — often losing track of recurring charges or overspending in categories. FinanceCompanion solves this by providing a single, conversational AI agent that handles all of these concerns securely, locally, and intelligently.

---

## Solution Architecture

```
                         ┌───────────────────────────────────┐
                         │      FinanceCompanion Workflow      │
                         └───────────────────────────────────┘
                                          │
                                    [User Input]
                                          │
                              ┌───────────▼───────────┐
                              │  Security Checkpoint   │  ◄── PII scrub, injection
                              │  (security_checkpoint) │       detect, limit check
                              └───────┬───────┬────────┘
                                      │       │
                                 safe │       │ unsafe
                                      │       │
                          ┌───────────▼───┐  ┌▼──────────────────┐
                          │  Orchestrator  │  │ security_event_node│
                          │  (LlmAgent)   │  │  (blocked output)  │
                          └──┬─────────┬──┘  └──────────┬─────────┘
                             │         │                 │
               ┌─────────────▼─┐  ┌────▼────────────┐   │
               │ transaction_  │  │ subscription_   │   │
               │ agent (MCP)   │  │ agent (MCP)     │   │
               │ • add_txn     │  │ • add_sub       │   │
               │ • get_txns    │  │ • get_subs      │   │
               │ • get_budgets │  └────────┬────────┘   │
               │ • set_budget  │           │             │
               └──────┬────────┘           │             │
                      │                   │             │
                      └────────┬──────────┘             │
                               │                        │
                      ┌────────▼────────┐               │
                      │   HITL Gate     │ ✋ Human pause │
                      │  (hitl_gate)    │   for $500+   │
                      └────────┬────────┘               │
                               │                        │
                      ┌────────▼────────────────────────▼──┐
                      │          final_output               │
                      └─────────────────────────────────────┘
```

---

## Concepts Used

| Concept | Implementation | File |
|---------|---------------|------|
| **ADK Workflow** | Graph-based `Workflow` with `Edge` objects, conditional routes (`safe`/`unsafe`), and function nodes | `app/agent.py` |
| **LlmAgent** | `orchestrator`, `transaction_agent`, `subscription_agent` — each with targeted instructions | `app/agent.py` |
| **AgentTool** | Orchestrator delegates to sub-agents via `AgentTool(transaction_agent)` and `AgentTool(subscription_agent)` | `app/agent.py` |
| **ctx.state** | Session state shared across nodes (e.g., `needs_approval`, `user_input_text`, `approval_message`) | `app/agent.py` |
| **MCP Server** | Local stdio MCP server with 6 tools for persistent finance data (JSON file store) | `app/mcp_server.py` |
| **MCPToolset** | Both `transaction_agent` and `subscription_agent` use `McpToolset` with tool filters | `app/agent.py` |
| **Security Checkpoint** | `security_checkpoint()` function node — first node in graph, runs before any LLM | `app/agent.py` |
| **Agents CLI** | Scaffolded with `agents-cli scaffold create`, manifest at `agents-cli-manifest.yaml` | Root |
| **HITL** | `hitl_gate` node uses `RequestInput` to pause for human approval on large transactions | `app/agent.py` |

---

## Security Design

| Control | Implementation | Why It Matters |
|---------|---------------|----------------|
| **PII Scrubbing** | Regex for credit card numbers (13–16 digits), SSNs (`\d{3}-\d{2}-\d{4}`), routing numbers (9 digits) | Prevents sensitive financial identifiers from reaching the LLM |
| **Prompt Injection Detection** | Keyword blocklist: `ignore previous instructions`, `system prompt`, `override system`, `you are now`, `jailbreak`, `act as a` | Prevents adversarial users from hijacking agent behavior |
| **Domain Limit Rule** | Blocks any transaction request with an amount exceeding $10,000 | Prevents accidental or malicious high-value operations |
| **Audit Logging** | Every checkpoint decision written as JSON to `app/security_audit.json` with severity INFO/WARNING/CRITICAL | Full traceability for compliance and debugging |
| **Early Termination** | Unsafe inputs never reach the orchestrator or LLM — routed immediately to `security_event_node` | Minimizes attack surface and API quota burn |

---

## MCP Server Design

| Tool | Purpose |
|------|---------|
| `add_transaction(amount, category, date, description)` | Logs a new spending transaction to local JSON store |
| `get_transactions()` | Returns all logged transactions |
| `get_budgets()` | Returns all category budget limits |
| `set_budget(category, limit)` | Sets or updates a budget limit for a spending category |
| `add_subscription(name, cost, billing_cycle, next_renewal)` | Registers a new recurring subscription |
| `get_subscriptions()` | Returns all tracked subscriptions |

The MCP server runs as a local stdio process started automatically when the agent initializes. Data persists to `app/finance_data.json`.

---

## HITL Flow

The `hitl_gate` node pauses execution using `RequestInput` when:
- A transaction exceeding **$500** is being logged
- A **budget limit** is being modified

The user must type `yes` or `no` in the playground. This prevents accidental large transactions and gives users control over budget changes.

---

## Demo Walkthrough

Refer to the 3 sample test cases in [README.md](README.md):

1. **Get Budget Limits** — Demonstrates MCP tool call via transaction_agent
2. **Add a Subscription** — Demonstrates MCP tool call via subscription_agent  
3. **Security Block** — Demonstrates the security_checkpoint catching prompt injection before any LLM call

---

## Impact / Value Statement

FinanceCompanion targets everyday users who want a conversational interface to their personal budget without giving up their data to a cloud service. By running fully locally:

- **Privacy**: No transaction data leaves the machine
- **Security**: PII never reaches an LLM endpoint  
- **Accessibility**: Natural language interface lowers the barrier to budgeting
- **Trust**: Human-in-the-loop approval for high-value actions keeps the user in control

This agent demonstrates how ADK's multi-agent architecture, MCP tool ecosystem, and workflow graphs can combine to build production-quality personal finance tooling with enterprise-grade security.
