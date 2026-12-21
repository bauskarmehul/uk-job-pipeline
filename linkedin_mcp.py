"""MCP server: LinkedIn job discovery + referral outreach tracker, no browser.

Run (stdio):  python linkedin_mcp.py
Register with Claude Code from the repo root:
    claude mcp add uk-job-pipeline -- python linkedin_mcp.py

What it does NOT do: sign in to LinkedIn, search people, send connection
requests/messages/comments, or approve a batch. Those stay with the user
(or a supervised browser session) — see README "LinkedIn MCP server".
"""
from __future__ import annotations

import sys
from functools import partial
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parent))

import anyio

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError as MCPToolError
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer
    from mcp.server.fastmcp.exceptions import ToolError as MCPToolError

from ja.mcp_tools import PipelineTools, ToolError

Relation = Literal["first_degree_at_company", "peer_same_role", "alumni", "post_engagement"]
Action = Literal["connect", "message", "comment"]
Status = Literal[
    "drafted", "approved", "sent", "accepted", "replied",
    "referred", "declined", "skipped", "failed",
]

INSTRUCTIONS = """\
UK job pipeline tools. LinkedIn jobs come from public guest pages (no login), politely
rate-limited, so each call can take several seconds. Outreach tools only update the local
tracker (data/outreach.json); they never message anyone. Never mark an item 'sent' unless it
was actually sent after the user's batch approval. On any LinkedIn error that looks like a
block (HTTP 999/429), stop and tell the user."""

mcp = MCPServer("uk-job-pipeline", instructions=INSTRUCTIONS)
tools = PipelineTools()


async def _run(fn, /, **kwargs):
    try:
        return await anyio.to_thread.run_sync(partial(fn, **kwargs))
    except ToolError as exc:
        raise MCPToolError(str(exc)) from exc


@mcp.tool()
async def linkedin_search_jobs(
    query: str,
    location: str = "United Kingdom",
    posted_within_days: int | None = None,
    page: int = 1,
    apply_title_filter: bool = True,
) -> dict:
    """Search LinkedIn jobs (public guest search, 10 per page). Drops titles matching
    [filters].title_exclude unless apply_title_filter is false, and flags companies already
    applied to. posted_within_days defaults to [search].jobage_days."""
    return await _run(
        tools.search_jobs, query=query, location=location,
        posted_within_days=posted_within_days, page=page,
        apply_title_filter=apply_title_filter,
    )


@mcp.tool()
async def linkedin_get_job(job_id: str, check_filters: bool = True) -> dict:
    """Fetch a LinkedIn job's full description, criteria and company-site apply link.
    Accepts the numeric id or a /jobs/view/<id> URL. With check_filters, runs the pipeline's
    filters (already applied, title, external apply, hard stops, salary floor, sponsor register)
    and returns filter.keep + reasons."""
    return await _run(tools.get_job, job_id=job_id, check_filters=check_filters)


@mcp.tool()
async def check_uk_sponsor(company: str) -> dict:
    """Check a company against the Home Office Skilled Worker sponsor register.
    needs_verification=true means only a fuzzy (prefix) match: confirm it is the same company."""
    return await _run(tools.check_sponsor, company=company)


@mcp.tool()
async def outreach_add(
    company: str,
    name: str,
    profile_url: str,
    relation: Relation,
    action: Action,
    text: str = "",
    headline: str = "",
    job_ids: list[str] | None = None,
    post_url: str | None = None,
    notes: str = "",
) -> dict:
    """Record a drafted outreach item (status 'drafted'). Connect notes are capped at
    [networking].connect_note_max_chars. Duplicates (same profile, action, company) return
    the existing record."""
    return await _run(
        tools.outreach_add, company=company, name=name, profile_url=profile_url,
        relation=relation, action=action, text=text, headline=headline,
        job_ids=job_ids, post_url=post_url, notes=notes,
    )


@mcp.tool()
async def outreach_list(company: str | None = None, status: Status | None = None) -> dict:
    """List outreach contacts, optionally filtered by company and/or status."""
    return await _run(tools.outreach_list, company=company, status=status)


@mcp.tool()
async def outreach_mark(contact_id: str, status: Status, note: str = "") -> dict:
    """Update an outreach item's status (e.g. sent, accepted, replied, referred, declined,
    failed). 'sent' requires the item to be approved and within today's quota. 'approved'
    is refused: the user approves batches with `python outreach.py approve-all`."""
    return await _run(tools.outreach_mark, contact_id=contact_id, status=status, note=note)


@mcp.tool()
async def outreach_summary() -> dict:
    """Today's remaining connect/comment quota, each company's outreach state, and the
    companies ready to apply (referred, replied, or no reply after referral_wait_days)."""
    return await _run(tools.outreach_summary)


@mcp.tool()
async def outreach_drafts_markdown(target_date: str | None = None) -> dict:
    """Write shortlists/<date>-outreach.md (the daily approval sheet) and return its text."""
    return await _run(tools.outreach_drafts_markdown, target_date=target_date)


if __name__ == "__main__":
    mcp.run()
