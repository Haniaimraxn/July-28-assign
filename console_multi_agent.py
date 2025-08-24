from __future__ import annotations
from typing import Callable, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field
import re
import sys

# ===============
# Context Model
# ===============
class UserContext(BaseModel):
    name: str
    is_premium_user: bool = False
    issue_type: Optional[str] = Field(default=None, description="'billing' | 'technical' | 'general'")
    last_agent: Optional[str] = None
    history: List[str] = Field(default_factory=list)

    def log(self, event: str) -> None:
        self.history.append(event)

# ==================
# Stream‑like logger
# ==================
class Stream:
    @staticmethod
    def start(event: str):
        print(f"\n▶ {event}")

    @staticmethod
    def step(detail: str):
        print(f"   • {detail}")

    @staticmethod
    def end(result: str):
        print(f"✓ {result}\n")

# =====================
# Output Guardrail (🚫 "sorry")
# =====================
class OutputGuardrail:
    banned_patterns = [r"\bsorry\b", r"\bapolog\w*\b"]

    @classmethod
    def validate(cls, text: str) -> str:
        for pat in cls.banned_patterns:
            if re.search(pat, text, flags=re.IGNORECASE):
                # Replace apologies with neutral phrasing
                text = re.sub(pat, "(omitted)", text, flags=re.IGNORECASE)
        return text

# ==============
# Tool protocol
# ==============
class Tool:
    name: str
    description: str

    def __init__(self, name: str, description: str, func: Callable[[UserContext, str], str]):
        self.name = name
        self.description = description
        self._func = func

    def is_enabled(self, ctx: UserContext) -> bool:
        # Default: enabled
        return True

    def run(self, ctx: UserContext, message: str) -> str:
        return self._func(ctx, message)

# ----------------------
# Specific tool examples
# ----------------------
class RefundTool(Tool):
    def is_enabled(self, ctx: UserContext) -> bool:
        return bool(ctx.is_premium_user)

class RestartServiceTool(Tool):
    def is_enabled(self, ctx: UserContext) -> bool:
        return (ctx.issue_type or "").lower() == "technical"

class FAQTool(Tool):
    pass  # always enabled

# ==============
# Agent protocol
# ==============
class Agent:
    name: str
    role: str

    def __init__(self, name: str, role: str, tools: Optional[List[Tool]] = None):
        self.name = name
        self.role = role
        self.tools = tools or []

    def can_handle(self, ctx: UserContext, message: str) -> bool:
        return True

    def pick_tool(self, ctx: UserContext, message: str) -> Optional[Tool]:
        # Naive: pick first enabled tool whose name matches an intent keyword
        msg = message.lower()
        intent_map = {
            "refund": ["refund", "money back", "chargeback"],
            "restart_service": ["restart", "reboot", "refresh service"],
            "faq": ["help", "info", "question", "how"],
            "check_balance": ["balance", "bill", "invoice"],
            "status": ["status", "uptime", "down"],
        }
        for tool in self.tools:
            # filter by is_enabled
            if not tool.is_enabled(ctx):
                continue
            # match by some keywords based on tool name
            keywords = []
            for key, vals in intent_map.items():
                if key in tool.name:
                    keywords.extend(vals)
            if not keywords:
                # fallback: run first enabled tool
                return tool
            if any(k in msg for k in keywords):
                return tool
        return None

    def handle(self, ctx: UserContext, message: str) -> Tuple[str, Optional[str]]:
        """Return (response, next_agent_name or None)"""
        ctx.last_agent = self.name
        Stream.start(f"{self.name} handling message as {self.role}")
        chosen = self.pick_tool(ctx, message)
        if chosen is None:
            Stream.step("No suitable enabled tool found; providing generic response")
            content = f"{self.name}: I can give guidance, but no specific tool matched. Could you clarify?"
            content = OutputGuardrail.validate(content)
            Stream.end("Generic response sent")
            return content, None

        Stream.step(f"Tool selected: {chosen.name}")
        result = chosen.run(ctx, message)
        result = OutputGuardrail.validate(result)
        Stream.end(f"Tool {chosen.name} execution finished")
        return result, None

# -----------------
# Specialized Agents
# -----------------
class BillingAgent(Agent):
    def can_handle(self, ctx: UserContext, message: str) -> bool:
        msg = message.lower()
        return any(w in msg for w in ["refund", "bill", "invoice", "charge"]) or (ctx.issue_type == "billing")

class TechnicalAgent(Agent):
    def can_handle(self, ctx: UserContext, message: str) -> bool:
        msg = message.lower()
        return any(w in msg for w in ["crash", "error", "down", "restart", "bug"]) or (ctx.issue_type == "technical")

class GeneralAgent(Agent):
    def can_handle(self, ctx: UserContext, message: str) -> bool:
        return True  # default catch‑all

# -------------
# Triage Agent
# -------------
class TriageAgent(Agent):
    def __init__(self, name: str, role: str, routing_table: Dict[str, Agent]):
        super().__init__(name, role, tools=[])
        self.routing_table = routing_table

    def infer_issue_type(self, message: str) -> str:
        m = message.lower()
        if any(k in m for k in ["refund", "billing", "invoice", "charge"]):
            return "billing"
        if any(k in m for k in ["restart", "error", "down", "bug", "technical", "server"]):
            return "technical"
        return "general"

    def handle(self, ctx: UserContext, message: str) -> Tuple[str, Optional[str]]:
        ctx.last_agent = self.name
        Stream.start("Triage: analyzing message and setting context")
        inferred = self.infer_issue_type(message)
        ctx.issue_type = inferred
        Stream.step(f"Issue type inferred: {inferred}")

        # Decide handoff
        if inferred == "billing":
            next_agent = "billing"
        elif inferred == "technical":
            next_agent = "technical"
        else:
            next_agent = "general"

        Stream.end(f"Handing off to {next_agent.title()}Agent")
        return f"Triage → {next_agent}", next_agent

# =====================
# Concrete tool actions
# =====================

def refund_action(ctx: UserContext, message: str) -> str:
    # Business logic stub
    amount = re.search(r"\b(\d+[\.]?\d*)\b", message)
    amt = amount.group(1) if amount else "the last charge"
    return f"Billing: Refund approved for {amt}. Funds will appear in 3–5 business days."

def check_balance_action(ctx: UserContext, message: str) -> str:
    return "Billing: Your current balance is $42.00. Next invoice on the 1st."

def restart_service_action(ctx: UserContext, message: str) -> str:
    return "Technical: Service restart initiated. Please wait ~30 seconds and try again."

def status_action(ctx: UserContext, message: str) -> str:
    return "Technical: All systems operational. No incidents in the last 24h."

def faq_action(ctx: UserContext, message: str) -> str:
    return "General: Ask me about pricing, features, or getting started."

# Build agent instances and tools

def build_agents() -> Tuple[TriageAgent, Dict[str, Agent]]:
    billing_tools = [
        RefundTool("refund", "Issue a refund (premium users only)", refund_action),  # gated by is_enabled
        Tool("check_balance", "Check billing balance", check_balance_action),
    ]
    technical_tools = [
        RestartServiceTool("restart_service", "Restart the user service (technical issues only)", restart_service_action),
        Tool("status", "Get current system status", status_action),
    ]
    general_tools = [
        FAQTool("faq", "Answer general FAQs", faq_action),
    ]

    billing = BillingAgent("BillingAgent", "Handles billing/refunds", billing_tools)
    technical = TechnicalAgent("TechnicalAgent", "Handles tech issues", technical_tools)
    general = GeneralAgent("GeneralAgent", "Handles general questions", general_tools)

    registry: Dict[str, Agent] = {
        "billing": billing,
        "technical": technical,
        "general": general,
    }
    triage = TriageAgent("TriageAgent", "Routes to the right specialist", registry)
    return triage, registry

# =====================
# CLI Loop
# =====================
WELCOME = """
============================================
Multi‑Agent Console (Agents SDK‑style)
Type 'exit' to quit
============================================
"""

def main():
    print(WELCOME)

    # Collect minimal context up front
    name = input("Your name: ").strip() or "Guest"
    premium_answer = input("Are you a premium user? (y/n): ").strip().lower()
    is_premium = premium_answer.startswith("y")
    ctx = UserContext(name=name, is_premium_user=is_premium)

    triage, registry = build_agents()

    while True:
        try:
            user_msg = input(f"\n[{ctx.name}] > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break
        if user_msg.lower() in {"exit", "quit"}:
            print("Goodbye!")
            break
        if not user_msg:
            continue

        # 1) Triage → Handoff decision
        handoff_msg, next_agent_key = triage.handle(ctx, user_msg)
        print(handoff_msg)

        # 2) Execute specialized agent logic + tools
        if next_agent_key is None:
            print("No agent selected. Try again.")
            continue

        agent = registry[next_agent_key]

        # Show which tools are enabled for transparency
        print("Enabled tools:")
        for t in agent.tools:
            enabled = t.is_enabled(ctx)
            print(f" - {t.name} ({'enabled' if enabled else 'disabled'})")

        response, _ = agent.handle(ctx, user_msg)
        ctx.log(f"{agent.name} → {response}")

        # 3) Print response with guardrail applied
        print(response)

        # 4) (Optional) Show a tiny recent history
        if ctx.history:
            print("\nHistory (latest 3):")
            for h in ctx.history[-3:]:
                print("   -", h)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Fatal error:", e)
        sys.exit(1)
