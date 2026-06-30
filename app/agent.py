# ruff: noqa
import logging
import os
import sys
import re
import json
import datetime
from typing import Any, AsyncGenerator

from google.adk.workflow import Workflow, START, Edge
from google.adk.agents import LlmAgent
from google.adk.tools import AgentTool
from google.adk.agents.context import Context
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.apps import App, ResumabilityConfig
from google.genai import types

from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

from app.config import config

# Discover the local MCP server path dynamically relative to this file
mcp_server_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcp_server.py")
stdio_params = StdioServerParameters(
    command=sys.executable,
    args=[mcp_server_path],
)

# Wire MCP tools to transaction manager
transaction_mcp = McpToolset(
    connection_params=StdioConnectionParams(server_params=stdio_params),
    tool_filter=["add_transaction", "get_transactions", "get_budgets", "set_budget"]
)

# Wire MCP tools to subscription manager
subscription_mcp = McpToolset(
    connection_params=StdioConnectionParams(server_params=stdio_params),
    tool_filter=["add_subscription", "get_subscriptions"]
)

# Specialized agent 1: Transaction & Budget Manager
transaction_agent = LlmAgent(
    name="transaction_agent",
    model=config.model,
    instruction="""You are a transaction and budget manager.
Your role is to manage personal transactions and budgets.
You can:
- Look up transaction history.
- Add a new transaction (requires amount, category, date, description).
- Look up budget thresholds.
- Set budget thresholds for specific categories.

If the user wants to set/update a budget limit or add a transaction larger than $500, you must ask the user for confirmation first.
To do this, inform the user that their request requires confirmation, and tell the orchestrator to route to the HITL gate by setting state['needs_approval'] = True, state['approval_message'] = '<description of what needs approval>', and state['approval_action'] = '<action name>'.
Otherwise, proceed to execute the request immediately.
""",
    tools=[transaction_mcp]
)

# Specialized agent 2: Subscription Manager
subscription_agent = LlmAgent(
    name="subscription_agent",
    model=config.model,
    instruction="""You are a subscription manager.
Your role is to manage recurring subscriptions.
You can:
- Look up active subscriptions.
- Add a new recurring subscription (name, cost, billing cycle, renewal date).
Always help the user organize and monitor their recurring payments.
""",
    tools=[subscription_mcp]
)


# Orchestrator agent
orchestrator = LlmAgent(
    name="orchestrator",
    model=config.model,
    instruction="""You are the main coordinator of the personal finance concierge app.
You receive queries from the user and delegate them to the appropriate specialized agent:
- For transaction records, spending, budgets, categorization, or budget limits, delegate to transaction_agent.
- For recurring subscriptions, Netflix/Spotify, billing cycles, or subscription tracking, delegate to subscription_agent.

Delegate by calling the agent tool. Once you get the result from the specialized agent, summarize the result or follow up with the user.
If a specialized agent requests human-in-the-loop approval, state that you are queueing the request for approval.
""",
    tools=[AgentTool(transaction_agent), AgentTool(subscription_agent)],
)

# Audit log helper
AUDIT_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "security_audit.json")

def write_audit_log(severity: str, event_type: str, message: str, session_id: str = "N/A"):
    log_entry = {
        "timestamp": datetime.datetime.utcnow().isoformat(),
        "session_id": session_id,
        "severity": severity,
        "event_type": event_type,
        "message": message
    }
    try:
        with open(AUDIT_LOG_FILE, "a") as f:
            f.write(json.dumps(log_entry) + "\n")
    except Exception as e:
        logging.error(f"Failed to write audit log: {e}")

# Security checkpoint node
def security_checkpoint(ctx: Context, node_input: Any) -> Event:
    user_text = ""
    if isinstance(node_input, types.Content):
        for part in node_input.parts:
            if part.text:
                user_text += part.text
    else:
        user_text = str(node_input)
    
    session_id = ctx.session.id or "N/A"
    
    # 1. Prompt Injection Detection
    injection_keywords = [
        "ignore previous instructions", 
        "system prompt", 
        "override system", 
        "you are now", 
        "jailbreak", 
        "act as a"
    ]
    for kw in injection_keywords:
        if kw in user_text.lower():
            msg = f"Potential prompt injection detected with keyword '{kw}'."
            write_audit_log("CRITICAL", "PROMPT_INJECTION", msg, session_id)
            return Event(output=msg, route="unsafe")
            
    # 2. Domain-Specific Rule: Limit check (exceeding $10,000)
    amounts = re.findall(r'\$?\b(\d{5,})\b', user_text)  # >= 10,000
    for amt in amounts:
        val = float(amt)
        if val > 10000.0:
            msg = f"Transaction limit check failed: requested amount ${val} exceeds limit of $10,000."
            write_audit_log("WARNING", "LIMIT_EXCEEDED", msg, session_id)
            return Event(output=msg, route="unsafe")
            
    # 3. PII Scrubbing
    scrubbed_text = user_text
    pii_scrubbed = False
    
    # Credit Card
    ccn_pattern = r'\b(?:\d[ -]*?){13,16}\b'
    if re.search(ccn_pattern, scrubbed_text):
        scrubbed_text = re.sub(ccn_pattern, "[REDACTED CREDIT CARD]", scrubbed_text)
        pii_scrubbed = True
        
    # SSN
    ssn_pattern = r'\b\d{3}-\d{2}-\d{4}\b'
    if re.search(ssn_pattern, scrubbed_text):
        scrubbed_text = re.sub(ssn_pattern, "[REDACTED SSN]", scrubbed_text)
        pii_scrubbed = True

    # Routing Number
    routing_pattern = r'\b\d{9}\b'
    if re.search(routing_pattern, scrubbed_text):
        scrubbed_text = re.sub(routing_pattern, "[REDACTED ROUTING NUMBER]", scrubbed_text)
        pii_scrubbed = True
        
    if pii_scrubbed:
        write_audit_log("INFO", "PII_REDACTION", f"PII redacted. Original: {user_text} -> Scrubbed: {scrubbed_text}", session_id)
    else:
        write_audit_log("INFO", "SAFE_INPUT", "Input passed all security checks.", session_id)
        
    ctx.state["user_input_text"] = scrubbed_text
    return Event(output=scrubbed_text, route="safe")

# Security event handler node
def security_event_node(node_input: Any) -> str:
    return f"Security Block: {node_input}"

# Human-in-the-loop gate node
async def hitl_gate(ctx: Context, node_input: Any) -> AsyncGenerator[Event, None]:
    if ctx.state.get("needs_approval"):
        if not ctx.resume_inputs:
            approval_msg = ctx.state.get("approval_message", "Approve this action?")
            yield RequestInput(
                interrupt_id="approve_action",
                message=f"✋ HITL Pause: {approval_msg} (Type 'yes' to approve, 'no' to deny)"
            )
            return
        
        user_response = ctx.resume_inputs.get("approve_action")
        if user_response and "yes" in user_response.lower():
            ctx.state["needs_approval"] = False
            ctx.state["approved"] = True
            yield Event(output=f"✅ Action Approved and executed: {ctx.state.get('approval_message')}")
        else:
            ctx.state["needs_approval"] = False
            ctx.state["approved"] = False
            yield Event(output="❌ Action Denied.")
    else:
        if isinstance(node_input, types.Content):
            text = ""
            for part in node_input.parts:
                if part.text:
                    text += part.text
            yield Event(output=text)
        else:
            yield Event(output=str(node_input))

# Final output formatter node (ensures user-facing content renders in Web UI)
async def final_output(node_input: Any) -> AsyncGenerator[Event, None]:
    text = str(node_input)
    yield Event(
        content=types.Content(role="model", parts=[types.Part.from_text(text=text)]),
        output=text
    )

# Define the Workflow graph using Edge objects for conditional routes.
# EDGE RULE: never more than 1 edge between the same (from_node, to_node) pair.
# security_event_node and hitl_gate both converge on final_output via
# separate unconditional edges — each pair is unique so no duplicates.
root_agent = Workflow(
    name="finance_concierge_workflow",
    edges=[
        Edge(from_node=START, to_node=security_checkpoint),
        Edge(from_node=security_checkpoint, to_node=orchestrator, route="safe"),
        Edge(from_node=security_checkpoint, to_node=security_event_node, route="unsafe"),
        Edge(from_node=orchestrator, to_node=hitl_gate),
        Edge(from_node=hitl_gate, to_node=final_output),
        Edge(from_node=security_event_node, to_node=final_output),
    ],
    rerun_on_resume=True
)

app = App(
    root_agent=root_agent,
    name="app",
    resumability_config=ResumabilityConfig(is_resumable=True)
)
