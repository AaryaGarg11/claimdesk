"""Level 3: the ops reviewer copilot.

One AI agent, acting only through the tool-shaped functions in services.py.
It reads claims and drafts messages. It has no tool that can change a claim —
it cannot approve money, change a status, or reject anything — so the worst it
can do is write words. That is the brief's "never approves money" enforced by
architecture: the capability simply does not exist for it.

Every tool call is written to the audit trail (actor "ai:copilot") and returned
to the officer's screen, so the officer sees exactly what the model looked at.

No LLM key? configured() answers False and the endpoint refuses politely.
Nothing in Level 1 or Level 2 ever calls this module.
"""

import json
import os
import urllib.error
import urllib.request

from . import services, timeutil

BASE_URL = os.getenv("LLM_BASE_URL", "https://lpu-hack.ackodev.com/openai").rstrip("/")
MODEL = os.getenv("LLM_MODEL", "vultr/deepseek-v4.1-flash-1017")
TIMEOUT_S = 45
MAX_TOOL_ROUNDS = 3

# The whole point of Level 3: this whitelist is the agent's entire reach.
# Anything not listed here does not exist for the model.
ALLOWED_TOOLS = (
    "get_policy",
    "get_claim",
    "get_flags",
    "calc_payout",
    "draft_customer_message",
)

TOOLS_SPEC = [
    {"type": "function", "function": {
        "name": "get_policy",
        "description": "Policy details: holder, vehicle, IDV, dates, addons, NCB. Omit policy_no for the current claim's policy.",
        "parameters": {"type": "object", "properties": {
            "policy_no": {"type": "string"},
        }},
    }},
    {"type": "function", "function": {
        "name": "get_claim",
        "description": "Full claim record: decision and rules used, documents, status history, outbox. Omit claim_id for the current claim.",
        "parameters": {"type": "object", "properties": {
            "claim_id": {"type": "string"},
        }},
    }},
    {"type": "function", "function": {
        "name": "get_flags",
        "description": "Risk/fraud flags raised on a claim. Omit claim_id for the current claim.",
        "parameters": {"type": "object", "properties": {
            "claim_id": {"type": "string"},
        }},
    }},
    {"type": "function", "function": {
        "name": "calc_payout",
        "description": "The engine's money math for a claim: gross estimate, estimated payout, what the customer pays. Omit claim_id for the current claim.",
        "parameters": {"type": "object", "properties": {
            "claim_id": {"type": "string"},
        }},
    }},
    {"type": "function", "function": {
        "name": "draft_customer_message",
        "description": "The standard customer-facing message for a claim's current status. Omit claim_id for the current claim.",
        "parameters": {"type": "object", "properties": {
            "claim_id": {"type": "string"},
        }},
    }},
]

SYSTEM_PROMPT = (
    "You are the ClaimDesk copilot, an assistant for a car-insurance claims officer "
    "reviewing one claim. You help the officer understand the claim and communicate "
    "with the customer. You may call tools to read claim data or draft a message. "
    "You have NO tools that change anything: you cannot approve money, change a "
    "status, or reject a claim — every decision belongs to the human officer. "
    "Use only facts from tool results or the context given; if something is not in "
    "the data, say so instead of guessing. Be concise: under 150 words unless you "
    "are drafting a customer message."
)


def configured():
    return bool(os.getenv("LLM_API_KEY") or os.getenv("ACKO_API_KEY") or os.getenv("OPENAI_API_KEY"))


def _key():
    return os.getenv("LLM_API_KEY") or os.getenv("ACKO_API_KEY") or os.getenv("OPENAI_API_KEY")


def _chat(messages, tools, key):
    """One round-trip to the OpenAI-compatible proxy. Returns the assistant message dict."""
    body = {"model": MODEL, "messages": messages, "max_tokens": 800, "temperature": 0.2}
    if tools:
        body["tools"] = tools
    req = urllib.request.Request(
        BASE_URL + "/chat/completions",
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            data = json.loads(r.read().decode())
        return data["choices"][0]["message"], False
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        # Some proxies reject the tools parameter; degrade to plain chat once.
        if tools and e.code in (400, 422):
            return _chat(messages, None, key)[0], True
        raise RuntimeError("Model call failed (HTTP %s): %s" % (e.code, detail))
    except Exception as e:
        raise RuntimeError("Could not reach the model endpoint: %s" % e)


def _snapshot(claim):
    """The claim context we hand the model up front, so easy questions need zero tool calls."""
    return (
        "Claim snapshot (already known, no need to re-fetch):\n"
        "claim_id: %s\nclaim_type: %s\nstatus: %s\npolicy_no: %s\n"
        "holder: %s\nvehicle: %s (%s)\nincident_date: %s\n"
        "gross_estimate_inr: %s\nestimated_payable_inr: %s\ncustomer_pays_inr: %s\n"
        "flags: %s\ndocuments_missing: %s\ndecision_rule: %s (%s)"
        % (
            claim.get("claim_id"), claim.get("claim_type"), claim.get("status"),
            claim.get("policy_no"), claim.get("holder_first_name"),
            claim.get("make_model"), claim.get("reg_no"), claim.get("incident_date"),
            claim.get("gross_estimate_inr"), claim.get("estimated_payable_inr"),
            claim.get("customer_pays_inr"),
            ", ".join(claim.get("flags") or []) or "none",
            ", ".join(claim.get("documents_missing") or []) or "none",
            (claim.get("decision") or {}).get("rule"),
            (claim.get("decision") or {}).get("summary", ""),
        )
    )


def _resolve_claim(db, current_row, args):
    cid = str(args.get("claim_id") or current_row.claim_id)
    if cid == current_row.claim_id:
        return current_row
    return services._claim_row(db, cid)


def _execute(db, current_row, name, args):
    """Run one whitelisted tool. Every call, allowed or not, lands in the audit log."""
    now = timeutil.fmt(timeutil.now_naive())
    safe_args = {k: str(v)[:80] for k, v in (args or {}).items()}
    services.audit(db, current_row.id, "ai:copilot", "AI_TOOL_CALL",
                   {"tool": name, "args": safe_args}, now)
    if name not in ALLOWED_TOOLS:
        return {"error": "Tool '%s' is not available to the copilot. Available: %s"
                % (name, ", ".join(ALLOWED_TOOLS))}

    try:
        if name == "get_policy":
            row = _resolve_claim(db, current_row, args)
            if not row:
                return {"error": "claim not found"}
            policy_no = str(args.get("policy_no") or "") or services.get_claim(db, row.claim_id)["policy_no"]
            return services.get_policy(db, policy_no) or {"error": "policy not found"}

        if name == "get_claim":
            row = _resolve_claim(db, current_row, args)
            if not row:
                return {"error": "claim not found"}
            return services.get_claim(db, row.claim_id)

        if name == "get_flags":
            row = _resolve_claim(db, current_row, args)
            if not row:
                return {"error": "claim not found"}
            return {"flags": services.get_flags(db, row.id)}

        if name == "calc_payout":
            row = _resolve_claim(db, current_row, args)
            if not row:
                return {"error": "claim not found"}
            return services.calc_payout(db, row)

        if name == "draft_customer_message":
            row = _resolve_claim(db, current_row, args)
            if not row:
                return {"error": "claim not found"}
            return services.draft_customer_message(row.status, row.claim_id)
    except Exception as e:
        return {"error": "tool failed: %s" % e}

    return {"error": "unknown tool"}


def run(db, current_row, officer_question):
    """The agent loop. Returns (reply_text, tool_call_log). Raises RuntimeError on model failure."""
    key = _key()
    claim = services.get_claim(db, current_row.claim_id)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _snapshot(claim) + "\n\nThe officer asks: " + officer_question},
    ]
    log = []
    for _ in range(MAX_TOOL_ROUNDS):
        msg, degraded = _chat(messages, TOOLS_SPEC, key)
        calls = msg.get("tool_calls") or []
        if not calls:
            return (msg.get("content") or "").strip(), log
        messages.append({"role": "assistant", "content": msg.get("content"),
                         "tool_calls": calls})
        for tc in calls:
            fn = tc.get("function", {})
            name = fn.get("name", "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            result = _execute(db, current_row, name, args)
            log.append({"tool": name, "args": args})
            messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id", ""),
                "content": json.dumps(result, default=str)[:3500],
            })
        if degraded:
            break
    # Out of rounds: one final text-only answer, no tools offered.
    messages.append({"role": "user",
                     "content": "Stop calling tools. Write your final answer to the officer now."})
    msg, _ = _chat(messages, None, key)
    return (msg.get("content") or "").strip(), log
