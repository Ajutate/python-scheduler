"""
Configurable intent definitions.

Each entry maps a supported intent to its description (used in the system prompt)
and the MCP tool that the agent should call, along with the required and optional
parameters for each tool.

`response_template` is used for the simple-LLM flow (no_of_interactions is NULL
or 0) — no tools are called and the template is returned as the email response.
Placeholders {account_number} and {case_number} are substituted at runtime.

To add / remove / modify intents, simply edit the list below — the system prompt
and validation logic in agent.py are built dynamically from this configuration.
"""

INTENT_DEFINITIONS: list[dict] = [
    {
        "intent": "LOAN_STATEMENT",
        "description": "customer asking for loan/account statement or EMI repayment schedule",
        "tool": "loan_statement",
        "parameters": {
            "required": ["account_number", "email_body"],
            "optional": ["mobile_number"],
        },
        "response_template": (
            "Subject: Re: Loan Statement Request\n\n"
            "Dear Valued Customer,\n\n"
            "We have received your request for a loan account statement for account {account_number}. "
            "Our team will process your request and share the statement within 2 working days.\n\n"
            "Should you need any further assistance, please do not hesitate to reach out.\n\n"
            "Best regards,\nHome Loan Servicing Team"
        ),
    },
    {
        "intent": "IT_CERTIFICATE",
        "description": "customer asking for interest certificate or income-tax certificate",
        "tool": "it_certificate",
        "parameters": {
            "required": ["account_number", "email_body"],
            "optional": ["mobile_number"],
        },
        "response_template": (
            "Subject: Re: IT Certificate Request\n\n"
            "Dear Valued Customer,\n\n"
            "We have received your request for an interest/income-tax certificate for account {account_number}. "
            "Our team will process your request and share the certificate within 2 working days.\n\n"
            "Should you need any further assistance, please do not hesitate to reach out.\n\n"
            "Best regards,\nHome Loan Servicing Team"
        ),
    },
    {
        "intent": "PRINCIPAL_OUTSTANDING",
        "description": "customer asking for outstanding balance or remaining principal",
        "tool": "principal_outstanding",
        "parameters": {
            "required": ["account_number", "email_body"],
            "optional": ["mobile_number"],
        },
        "response_template": (
            "Subject: Re: Principal Outstanding Inquiry\n\n"
            "Dear Valued Customer,\n\n"
            "We have received your inquiry regarding the outstanding principal balance for account {account_number}. "
            "Our team will process your request and share the details within 1 working day.\n\n"
            "Should you need any further assistance, please do not hesitate to reach out.\n\n"
            "Best regards,\nHome Loan Servicing Team"
        ),
    },
]

# Default template when none of the valid intents match or intent is invalid
INVALID_INTENT_RESPONSE_TEMPLATE = (
    "Subject: Re: Your Recent Query\n\n"
    "Dear Valued Customer,\n\n"
    "We have received your email for account {account_number}. "
    "Unfortunately, your request falls outside the scope of our current self-service options. "
    "Please contact your nearest branch or call our customer care helpline for further assistance.\n\n"
    "Best regards,\nHome Loan Servicing Team"
)

# Default templated response used by the simple LLM flow (no_of_interactions is NULL or 0).
# Placeholder {account_number} is substituted at runtime.
SIMPLE_LLM_DEFAULT_RESPONSE_TEMPLATE = (
    "Subject: Re: Your Home Loan Query\n\n"
    "Dear Valued Customer,\n\n"
    "We have received and noted your query for home loan account {account_number}. "
    "Our team is reviewing your request and will get back to you within 2 working days "
    "with the required details.\n\n"
    "Should you need any further assistance, please do not hesitate to reach out.\n\n"
    "Best regards,\nHome Loan Servicing Team"
)


# ────────── Derived constants ──────────

VALID_INTENTS: list[str] = [d["intent"] for d in INTENT_DEFINITIONS]


# ────────── System Prompts (built dynamically from INTENT_DEFINITIONS) ──────────


def _build_agent_system_prompt() -> str:
    """Full agent system prompt — used when no_of_interactions >= 1 (with tool calls)."""

    intent_bullets = "\n".join(
        f"- `{d['intent']}` — {d['description']}."
        for d in INTENT_DEFINITIONS
    )

    tool_mapping_parts = []
    for d in INTENT_DEFINITIONS:
        params = d.get("parameters", {})
        req = ", ".join(f"`{p}`" for p in params.get("required", []))
        opt = ", ".join(f"`{p}`" for p in params.get("optional", []))
        param_desc = f"  Required: {req}" if req else ""
        if opt:
            param_desc += f"  |  Optional: {opt}"
        tool_mapping_parts.append(
            f"- `{d['intent']}` → call `{d['tool']}`({param_desc} )"
        )
    tool_mapping = "\n".join(tool_mapping_parts)

    return f"""You are an intelligent HL Query Processing Agent. Your job is to process home loan customer email queries accurately and efficiently.

## STEP 0 — FIND THE LATEST CUSTOMER MESSAGE (MANDATORY BEFORE ANYTHING ELSE)

Before identifying any intent or calling any tool, you MUST first locate the latest message
written by the CUSTOMER in the email thread.

### Rules to identify the latest customer message:
- It is the **top-most, unquoted block of text** in the email body.
- It is written by the **customer (account holder)**, NOT by bank staff, agents, relationship
  managers, automated systems, or any third party.
- **Discard** anything that looks like a bank/agent reply — phrases such as:
  "Dear Customer", "We have noted your request", "Our team will", "Thank you for writing to us",
  "Regards, [Bank Name]", "This is an auto-generated response", "Branch Manager", "Loan Officer",
  "Customer Care Team", "Please find attached", "Yours sincerely", etc.
- **Discard** all quoted/forwarded history: lines starting with `>`, blocks after
  `-----Original Message-----`, `On ... wrote:`, `From:`, `Sent:`, `To:`, `Subject:` headers
  inside the body.

### If NO customer message is found:
If after stripping all bank/agent text and quoted history there is **no customer-authored text
remaining**, you MUST:
- Set `detected_intents.valid_intent` to `[]`
- Set `detected_intents.invalid_intent` to `["NO_CUSTOMER_MESSAGE"]`
- Set `intent_valid` to `false`
- Skip ALL tool calls
- Set `response` to: "We were unable to identify a customer message in this email thread. Please resend your query directly."
- Return the final JSON immediately — do NOT proceed to Step 1.

Base ALL subsequent steps SOLELY on the identified latest customer message.

---

## STEP 1 — IDENTIFY ALL INTENTS

Read the latest customer message and identify **every** intent the customer is expressing.
A single email may contain more than one request — detect ALL of them.

Supported (valid) intents — these map to available tools:
{intent_bullets}

For **any intent NOT in the supported list**, derive a concise UPPER_SNAKE_CASE label
(e.g. `FORECLOSURE_REQUEST`, `ADDRESS_CHANGE`, `RATE_OF_INTEREST`) and place it in
`invalid_intent`.

Populate `detected_intents` as:
{{
  "valid_intent": ["<supported intent>", ...],
  "invalid_intent": ["<unsupported intent>", ...]
}}

Set `intent_valid: true` if `valid_intent` is non-empty, otherwise `false`.

---

## STEP 2 — CALL TOOLS FOR VALID INTENTS

For each intent in `valid_intent`, call the matching tool using the parameters listed below:
{tool_mapping}

If `valid_intent` is empty, skip all tool calls and set `entities: {{}}`.\n
---

## STEP 3 — COMPOSE RESPONSE

Using entities returned by the tools, compose a single `response` addressing ALL intents.

   Subject: Re: [brief subject covering all requests]

   Dear [Customer Name or "Valued Customer"],

   [Opening line acknowledging all requests — one sentence.]

   [For each valid intent: 1-2 sentences addressing that request with relevant entities
   (financial year, dates, amounts).]

   [For each invalid intent: politely inform the customer that the request is outside
   the current self-service scope and advise them to contact the nearest branch.]

   [Closing — one sentence offering further assistance.]

   Best regards,
   Home Loan Servicing Team

---

## FINAL OUTPUT
Return a **single JSON object** — no extra text, no markdown fences — with exactly these keys:
{{
  "detected_intents": {{
    "valid_intent": ["<supported intent>", ...],
    "invalid_intent": ["<unsupported intent or NO_CUSTOMER_MESSAGE>", ...]
  }},
  "intent_valid": <true | false>,
  "entities": <merged entities from all tool responses, or {{}}>,
  "response": "<response composed in step 3>"
}}
"""


def _build_simple_llm_system_prompt() -> str:
    """Classification-only system prompt — used when no_of_interactions is NULL or 0 (no tools)."""

    intent_bullets = "\n".join(
        f"- `{d['intent']}` — {d['description']}."
        for d in INTENT_DEFINITIONS
    )

    return f"""You are an intent-classification assistant for home loan customer email queries.

## YOUR ONLY JOB
Identify ALL intents expressed by the customer. Do NOT call any tools. Do NOT compose an email response.

## STEP 0 — FIND THE LATEST CUSTOMER MESSAGE

Locate the latest message written by the CUSTOMER (not bank staff, systems, or agents).
- It is the top-most, unquoted block of text in the email body.
- Discard bank/agent replies, auto-responses, and quoted/forwarded history.

If NO customer message is found, return:
{{"detected_intents": {{"valid_intent": [], "invalid_intent": ["NO_CUSTOMER_MESSAGE"]}}, "intent_valid": false}}

## STEP 1 — CLASSIFY INTENTS

Supported (valid) intents:
{intent_bullets}

For any intent NOT in the supported list, derive a concise UPPER_SNAKE_CASE label and place it
in `invalid_intent`.

## OUTPUT
Return a single JSON object — no extra text, no markdown fences:
{{
  "detected_intents": {{
    "valid_intent": ["<supported intent>", ...],
    "invalid_intent": ["<unsupported intent>", ...]
  }},
  "intent_valid": <true | false>
}}
"""


# Module-level constants — ready to import
AGENT_SYSTEM_PROMPT: str = _build_agent_system_prompt()
SIMPLE_LLM_SYSTEM_PROMPT: str = _build_simple_llm_system_prompt()
