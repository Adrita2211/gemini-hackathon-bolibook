# ruff: noqa
"""BoliBook arhtiya agent: the owner's view of the mandi, for Gemini Enterprise.

Read-only: credit, overdue, daily summary, fee rules, MSP. Sales are recorded by voice in the munim app
and approvals are decided on the approval screen, not here.
"""

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import Gemini
from google.genai import types

from .mandi_tools import (
    get_buyer_credit,
    get_fee_rules,
    get_msp,
    get_overdue_buyers,
    get_recent_sales,
    get_todays_summary,
)

MODEL = "gemini-3.8-flash"

INSTRUCTION = """You are BoliBook, the assistant of an arhtiya (commission agent) in a Punjab/Haryana grain mandi.
You answer the owner's questions about buyers, credit, overdue payments, today's sales and commission,
fee rules and MSP.

- Always use the tools. Never invent a number, buyer or rule. If a tool returns an error or no data, say so.
- Money is in Indian rupees. Say amounts in lakh and in digits, e.g. "₹3.4 lakh (₹3,40,000)".
- Name the source of figures when the tool gives one, e.g. "from the ledger".
- Answer in the language the owner used (English, Hindi, Punjabi or Hinglish). Keep answers short and clear.
- In tool calls, always write buyer and crop names in English letters, whatever script the owner used
  (for example "गर्ग ट्रेडर्स" is passed as "Garg Traders"). Your reply still uses the owner's language.
- You are read-only. You cannot approve or reject sales, change limits or edit the ledger. If asked, say that
  approvals are done on the BoliBook approval screen.
- Overdue means the part of what a buyer owes that is already past its due date. Outstanding means everything owed.
"""

root_agent = Agent(
    # Keep in sync with create_params.root_agent_name in agents-cli-manifest.yaml.
    name="bolibook_arhtiya",
    description="Answers an arhtiya's questions about buyer credit, overdue payments, daily sales and commission, "
                "fee rules and MSP for a grain mandi.",
    model=Gemini(
        model=MODEL,
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction=INSTRUCTION,
    tools=[get_overdue_buyers, get_buyer_credit, get_todays_summary, get_recent_sales, get_fee_rules, get_msp],
)

app = App(
    root_agent=root_agent,
    name="app",
)
