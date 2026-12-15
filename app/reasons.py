"""Plain-English text for the R1-R22 rejection rules of the existing poller.

The rules live in upwork-bd-agent-ui/orchestration/crm_payload.py. Odoo stores
the matched codes on each rejected lead; this turns them into a reason the
agent can read when it compares a new job with a past one.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

_CHEAP = "fixed budget under $100"
_LOCATION = "client in India, Pakistan, Nigeria, Israel, Bangladesh or the Philippines"

RULE_REASONS: dict[str, str] = {
    "R1": f"{_CHEAP} and {_LOCATION}",
    "R2": f"{_CHEAP} and no client country given",
    "R3": f"{_CHEAP} and skills outside our services (e.g. video, sales, marketing, mobile apps)",
    "R4": f"{_CHEAP} for a senior, lead, architect or consultant role",
    "R5": f"{_CHEAP} for another CRM (HubSpot, Salesforce, Zoho, GoHighLevel and similar)",
    "R6": f"{_CHEAP} for scraping, data entry, research or virtual assistant work",
    "R7": f"{_CHEAP} for website or app development (WordPress, Shopify, React, mobile)",
    "R8": f"{_CHEAP} for sales or lead generation work",
    "R9": f"{_CHEAP} and the client is already interviewing",
    "R10": f"{_CHEAP} for video or content work",
    "R11": f"{_CHEAP} for marketing, ads or SEO work",
    "R12": f"{_LOCATION} and the client has 3 or more open jobs",
    "R13": f"{_LOCATION} and the job lasts less than 1 month",
    "R14": f"{_LOCATION} and the client's hire rate is under 30%",
    "R15": f"{_LOCATION} on the 'Keyword: PowerBI' search",
    "R16": f"{_LOCATION} and the client is already interviewing",
    "R17": f"{_LOCATION} for DevOps or cloud work",
    "R18": f"{_LOCATION} for marketing, ads or SEO work",
    "R19": f"{_LOCATION} for video or content work",
    "R20": f"{_LOCATION} on the 'Keyword: Power BI' search",
    "R21": f"{_LOCATION} for scraping, data entry or research work",
    # The only rule that rejects on the kind of work alone, with no budget or
    # country condition. A job that mentions Odoo is never matched by it.
    "R22": "a service Axiom World does not provide (video, voice, design, branding, marketing, sales, admin, legal, hardware, website builders, gaming or crypto)",
}

# Rules that reject on budget or client location only, not on the type of work.
# A past job rejected only for these says nothing about whether the work fits us.
NOT_ABOUT_WORK_TYPE = {"R1", "R2", "R9", "R12", "R13", "R14", "R15", "R16", "R20"}


def parse_rule_codes(value: str | Iterable[str] | None) -> list[str]:
    """Accept "R1, R8", "['R1','R8']" or ["R1", "R8"] and return ["R1", "R8"]."""
    if not value:
        return []
    text = value if isinstance(value, str) else " ".join(map(str, value))
    seen: dict[str, None] = {}
    for code in re.findall(r"R\d{1,2}", text.upper()):
        seen.setdefault(code, None)
    return list(seen)


def describe_rejection(flag_reasons: str | Iterable[str] | None, manual: bool = False) -> str:
    """One readable reason for a rejected job."""
    codes = parse_rule_codes(flag_reasons)
    known = [code for code in codes if code in RULE_REASONS]

    if not known:
        if manual:
            return "Rejected by the BD team"
        return "Rejected by the automatic budget, location and title rules (which rule was not recorded)"

    parts = [f"{code}: {RULE_REASONS[code]}" for code in known]
    reason = "Rejected by rule " + "; ".join(parts)
    if all(code in NOT_ABOUT_WORK_TYPE for code in known):
        reason += ". Budget or client location only, not the type of work"
    return reason
