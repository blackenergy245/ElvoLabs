"""
Carbon OS Peak Features — Pro & Business tier intelligence modules.

All features are LLM-driven with deterministic Python computations where math matters.
No external API keys beyond what Carbon OS already uses (GROQ / optional TAVILY).

Modules:
  1. Competitor Intelligence        — Pro + Business
  2. Market Research & Discovery    — Pro + Business
  3. Financial Intelligence         — Business only
  4. Risk Intelligence & Scenarios  — Business only
  5. Business Performance Analytics — Business only
  6. Customer & Consumer Intelligence — Business only
  7. Executive Intelligence Reports — Business only
  8. AI Strategic Advisor           — Business only
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Tier gating
# ------------------------------------------------------------------

PRO_PLUS = {"Pro", "Business"}
BUSINESS_ONLY = {"Business"}


def _plan_of(user: Any) -> str:
    if isinstance(user, dict):
        return str(user.get("plan") or "Basic").strip().title()
    return str(getattr(user, "plan", "Basic") or "Basic").strip().title()


def require_plan(user: Any, allowed: set[str], module_name: str) -> None:
    plan = _plan_of(user)
    if plan not in allowed:
        allowed_label = " or ".join(sorted(allowed))
        raise HTTPException(
            status_code=403,
            detail=f"{module_name} is available on the {allowed_label} plan. Upgrade to unlock this module.",
        )


# ------------------------------------------------------------------
# Deterministic math helpers
# ------------------------------------------------------------------

def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _pct_change(old: Optional[float], new: Optional[float]) -> Optional[float]:
    if old is None or new is None or old == 0:
        return None
    return round(((new - old) / abs(old)) * 100, 2)


def _margin(revenue: float, cost: float) -> Optional[float]:
    if not revenue:
        return None
    return round(((revenue - cost) / revenue) * 100, 2)


# ------------------------------------------------------------------
# JSON extraction from LLM output (robust against fences & prose)
# ------------------------------------------------------------------

def _extract_json(text: str) -> Any:
    if not text:
        return None
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        if start == -1:
            continue
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
    return None


# ------------------------------------------------------------------
# LLM wrappers
# ------------------------------------------------------------------

def _llm():
    from app.rag import get_llm
    return get_llm()


def _ask_json(system: str, user: str) -> Any:
    from langchain_core.messages import HumanMessage, SystemMessage

    try:
        llm = _llm()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"LLM unavailable: {type(exc).__name__}") from exc

    messages = [
        SystemMessage(content=system + "\n\nReturn ONLY valid JSON. No prose, no markdown fences."),
        HumanMessage(content=user),
    ]

    try:
        response = llm.invoke(messages)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"LLM call failed: {type(exc).__name__}") from exc

    parsed = _extract_json(str(response.content))
    if parsed is None:
        raise HTTPException(status_code=502, detail="The model returned an unparseable response. Please retry.")
    return parsed


# ------------------------------------------------------------------
# Request models
# ------------------------------------------------------------------

class CompetitorBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    industry: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=2000)


class CompetitorAnalyzeBody(BaseModel):
    competitor_ids: list[int] = Field(default_factory=list)


class MarketResearchBody(BaseModel):
    topic: str = Field(min_length=3, max_length=500)
    industry: str = Field(default="", max_length=200)
    geography: str = Field(default="", max_length=200)


class FinancialSnapshotBody(BaseModel):
    period_label: str = Field(default="Current period", max_length=80)
    revenue: float = 0
    cost_of_goods: float = 0
    operating_expenses: float = 0
    other_expenses: float = 0
    cash_on_hand: float = 0


class ScenarioBody(BaseModel):
    scenario: str = Field(min_length=3, max_length=500)
    assumptions: str = Field(default="", max_length=2000)


class MetricBody(BaseModel):
    metric_name: str = Field(min_length=1, max_length=80)
    value: float
    previous_value: Optional[float] = None
    period_label: str = Field(default="Current", max_length=80)


class CustomerFeedbackBody(BaseModel):
    feedback_text: str = Field(min_length=5, max_length=20000)


class ExecReportBody(BaseModel):
    period: str = Field(default="Last quarter", max_length=80)
    focus: str = Field(default="Full business intelligence review", max_length=300)


class StrategicQueryBody(BaseModel):
    question: str = Field(min_length=5, max_length=2000)


# ------------------------------------------------------------------
# Router factory
# ------------------------------------------------------------------

def create_peak_features_router(
    *,
    current_user_dependency: Callable[..., Any],
    plan_usage_fn: Callable[[int, str], dict[str, Any]],
    query_runner: Callable[[int, str, bool], dict[str, Any]],
) -> APIRouter:
    router = APIRouter()

    def _uid(user: Any) -> int:
        return int(user["id"] if isinstance(user, dict) else user.id)

    def _business(user: Any) -> str:
        return str((user["business_name"] if isinstance(user, dict) else getattr(user, "business_name", "")) or "Your business")

    def _log_query(user_id: int, question: str, answer: str, department: str, sources: list) -> None:
        from app.db import connect
        try:
            with connect() as conn:
                conn.execute(
                    """INSERT INTO queries (user_id, question, answer, department, sources_json)
                       VALUES (?, ?, ?, ?, ?)""",
                    (user_id, question[:2000], answer[:8000], department, json.dumps(sources)),
                )
                conn.commit()
        except Exception as exc:
            logger.warning("Could not log peak-feature query: %s", exc)

    # =============================================================
    # MODULE 1 — COMPETITOR INTELLIGENCE  (Pro + Business)
    # =============================================================

    @router.get("/api/competitors")
    def list_competitors(user=Depends(current_user_dependency)):
        require_plan(user, PRO_PLUS, "Competitor Intelligence")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT id, name, industry, notes, analysis_json, created_at
                   FROM competitors WHERE user_id = ? ORDER BY id DESC""",
                (_uid(user),),
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["analysis"] = json.loads(item.pop("analysis_json") or "{}")
            items.append(item)
        return {"competitors": items, "plan": _plan_of(user)}

    @router.post("/api/competitors")
    def add_competitor(body: CompetitorBody, user=Depends(current_user_dependency)):
        require_plan(user, PRO_PLUS, "Competitor Intelligence")
        from app.db import connect
        try:
            with connect() as conn:
                cur = conn.execute(
                    """INSERT INTO competitors (user_id, name, industry, notes)
                       VALUES (?, ?, ?, ?)""",
                    (_uid(user), body.name.strip(), body.industry.strip(), body.notes.strip()),
                )
                conn.commit()
                comp_id = cur.lastrowid
        except Exception as exc:
            if "UNIQUE" in str(exc):
                raise HTTPException(status_code=409, detail=f"{body.name} is already in your competitor list.")
            raise
        return {"id": comp_id, "message": f"{body.name} added to your competitor watchlist."}

    @router.delete("/api/competitors/{competitor_id}")
    def delete_competitor(competitor_id: int, user=Depends(current_user_dependency)):
        require_plan(user, PRO_PLUS, "Competitor Intelligence")
        from app.db import connect
        with connect() as conn:
            conn.execute(
                "DELETE FROM competitors WHERE id = ? AND user_id = ?",
                (competitor_id, _uid(user)),
            )
            conn.commit()
        return {"message": "Competitor removed."}

    @router.post("/api/competitors/analyze")
    def analyze_competitors(body: CompetitorAnalyzeBody, user=Depends(current_user_dependency)):
        require_plan(user, PRO_PLUS, "Competitor Intelligence")
        from app.db import connect
        with connect() as conn:
            if body.competitor_ids:
                placeholders = ",".join("?" * len(body.competitor_ids))
                rows = conn.execute(
                    f"""SELECT id, name, industry, notes FROM competitors
                        WHERE user_id = ? AND id IN ({placeholders})""",
                    (_uid(user), *body.competitor_ids),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, name, industry, notes FROM competitors WHERE user_id = ?",
                    (_uid(user),),
                ).fetchall()
        if not rows:
            raise HTTPException(status_code=400, detail="Add at least one competitor before analyzing.")
        if len(rows) < 2:
            raise HTTPException(status_code=400, detail="Add at least two competitors to run a comparison.")

        competitor_block = "\n".join(
            f"- {r['name']} | industry: {r['industry'] or 'unknown'} | notes: {r['notes'] or 'none'}"
            for r in rows
        )
        business = _business(user)

        system = (
            "You are Carbon OS, a rigorous competitive intelligence analyst. "
            "You must produce a structured comparison. Do NOT invent specific revenue figures, prices, or facts "
            "you cannot support from the supplied notes. Where a value is unknown, write 'not provided' or "
            "'estimated — unverified'. Label every estimate as an estimate. "
            "Focus on actionable positioning insight, not marketing fluff."
        )
        user_prompt = f"""Business under analysis: {business}

Competitors:
{competitor_block}

Produce JSON with this exact schema:
{{
  "positioning_comparison": [
    {{"competitor": "...", "positioning": "...", "differentiator": "..."}}
  ],
  "pricing_notes": [
    {{"competitor": "...", "observed_pricing": "...", "notes": "..."}}
  ],
  "target_audience": [
    {{"competitor": "...", "segments": ["..."], "notes": "..."}}
  ],
  "marketing_strategy": [
    {{"competitor": "...", "channels": ["..."], "tone": "...", "notes": "..."}}
  ],
  "swot": [
    {{"competitor": "...", "strengths": ["..."], "weaknesses": ["..."], "opportunities": ["..."], "threats": ["..."]}}
  ],
  "comparison_matrix": {{
    "dimensions": ["Price positioning", "Target segment", "Channel strength", "Product breadth", "Brand strength"],
    "scores": [
      {{"competitor": "...", "scores": {{"Price positioning": 1, "Target segment": 1, "Channel strength": 1, "Product breadth": 1, "Brand strength": 1}}}}
    ]
  }},
  "market_gaps": ["..."],
  "strategic_recommendations": ["..."]
}}
Scores must be integers 1-5. If information is unavailable, still assign a best-effort score but note the uncertainty in strategic_recommendations.
"""
        analysis = _ask_json(system, user_prompt)

        with connect() as conn:
            for row in rows:
                conn.execute(
                    """UPDATE competitors SET analysis_json = ?, updated_at = CURRENT_TIMESTAMP
                       WHERE id = ? AND user_id = ?""",
                    (json.dumps(analysis, ensure_ascii=False), row["id"], _uid(user)),
                )
            conn.commit()

        _log_query(
            _uid(user),
            f"Competitive analysis: {', '.join(r['name'] for r in rows)}",
            json.dumps(analysis)[:2000],
            "Strategy",
            [{"filename": "competitor_analysis"}],
        )
        return {"analysis": analysis, "competitors": [r["name"] for r in rows]}

    # =============================================================
    # MODULE 2 — MARKET RESEARCH  (Pro + Business)
    # =============================================================

    @router.post("/api/market-research")
    def run_market_research(body: MarketResearchBody, user=Depends(current_user_dependency)):
        require_plan(user, PRO_PLUS, "Market Research")
        business = _business(user)

        system = (
            "You are Carbon OS, a market research analyst. Every market-size, growth-rate, or demand figure "
            "must either be (a) clearly labelled as an estimate with a stated basis, or (b) explicitly marked "
            "'unverified — requires primary research'. NEVER invent a citation. NEVER present an unsourced "
            "number as fact. Prefer structural reasoning and clearly stated assumptions over false precision."
        )
        user_prompt = f"""Business: {business}
Research topic: {body.topic}
Industry: {body.industry or 'not specified'}
Geography: {body.geography or 'not specified'}

Return JSON with this exact schema:
{{
  "executive_summary": "...",
  "industry_overview": "...",
  "market_trends": [{{"trend": "...", "evidence": "...", "confidence": "high|medium|low"}}],
  "market_size_estimates": [{{"segment": "...", "estimate": "...", "basis": "...", "label": "estimate|unverified"}}],
  "customer_demand_signals": ["..."],
  "emerging_opportunities": [{{"opportunity": "...", "rationale": "...", "risk": "..."}}],
  "geographic_notes": ["..."],
  "industry_barriers": ["..."],
  "entry_feasibility": {{"verdict": "feasible|conditional|not-recommended", "conditions": ["..."], "confidence": "high|medium|low"}},
  "recommended_next_steps": ["..."]
}}
"""
        findings = _ask_json(system, user_prompt)

        from app.db import connect
        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO market_research (user_id, topic, industry, geography, findings_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (_uid(user), body.topic, body.industry, body.geography,
                 json.dumps(findings, ensure_ascii=False)),
            )
            conn.commit()
            research_id = cur.lastrowid

        _log_query(
            _uid(user),
            f"Market research: {body.topic}",
            findings.get("executive_summary", "")[:2000],
            "Strategy",
            [{"filename": "market_research"}],
        )
        return {"id": research_id, "findings": findings}

    @router.get("/api/market-research")
    def list_market_research(user=Depends(current_user_dependency)):
        require_plan(user, PRO_PLUS, "Market Research")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT id, topic, industry, geography, findings_json, created_at
                   FROM market_research WHERE user_id = ? ORDER BY id DESC LIMIT 25""",
                (_uid(user),),
            ).fetchall()
        return {"research": [
            {**dict(r), "findings": json.loads(r["findings_json"])} for r in rows
        ]}

    # =============================================================
    # MODULE 3 — FINANCIAL INTELLIGENCE  (Business only)
    # =============================================================

    @router.post("/api/financial/snapshot")
    def add_financial_snapshot(body: FinancialSnapshotBody, user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Financial Intelligence")
        revenue = _safe_float(body.revenue)
        cogs = _safe_float(body.cost_of_goods)
        opex = _safe_float(body.operating_expenses)
        other = _safe_float(body.other_expenses)
        cash = _safe_float(body.cash_on_hand)

        gross_profit = revenue - cogs
        total_expenses = cogs + opex + other
        net_profit = revenue - total_expenses
        computed = {
            "gross_profit": round(gross_profit, 2),
            "gross_margin_pct": _margin(revenue, cogs),
            "total_expenses": round(total_expenses, 2),
            "net_profit": round(net_profit, 2),
            "net_margin_pct": _margin(revenue, total_expenses),
            "opex_ratio_pct": round((opex / revenue) * 100, 2) if revenue else None,
            "cash_on_hand": round(cash, 2),
        }

        from app.db import connect
        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO financial_snapshots
                   (user_id, period_label, revenue, cost_of_goods, operating_expenses,
                    other_expenses, cash_on_hand, computed_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (_uid(user), body.period_label, revenue, cogs, opex, other, cash,
                 json.dumps(computed)),
            )
            conn.commit()
            snap_id = cur.lastrowid

        return {"id": snap_id, "computed": computed,
                "message": "Snapshot saved. All metrics computed deterministically in Python."}

    @router.get("/api/financial/snapshots")
    def list_financial_snapshots(user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Financial Intelligence")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT * FROM financial_snapshots WHERE user_id = ? ORDER BY id ASC""",
                (_uid(user),),
            ).fetchall()
        return {"snapshots": [
            {**dict(r), "computed": json.loads(r["computed_json"])} for r in rows
        ]}

    @router.post("/api/financial/import-csv")
    async def import_financial_csv(
        file: UploadFile = File(...),
        user=Depends(current_user_dependency),
    ):
        require_plan(user, BUSINESS_ONLY, "Financial Intelligence")
        raw = await file.read(2 * 1024 * 1024)
        try:
            text = raw.decode("utf-8", errors="replace")
            reader = csv.DictReader(io.StringIO(text))
            rows = list(reader)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not parse CSV: {type(exc).__name__}")
        if not rows:
            raise HTTPException(status_code=400, detail="CSV was empty.")

        expected = {"revenue", "cost_of_goods", "operating_expenses"}
        header = {h.lower().strip() for h in rows[0].keys() if h}
        if not expected.issubset(header):
            raise HTTPException(
                status_code=400,
                detail=f"CSV must include columns: {', '.join(sorted(expected))}. Found: {sorted(header)}",
            )

        inserted = 0
        from app.db import connect
        with connect() as conn:
            for i, row in enumerate(rows, start=1):
                revenue = _safe_float(row.get("revenue"))
                cogs = _safe_float(row.get("cost_of_goods"))
                opex = _safe_float(row.get("operating_expenses"))
                other = _safe_float(row.get("other_expenses"))
                cash = _safe_float(row.get("cash_on_hand"))
                total_expenses = cogs + opex + other
                net_profit = revenue - total_expenses
                computed = {
                    "gross_profit": round(revenue - cogs, 2),
                    "gross_margin_pct": _margin(revenue, cogs),
                    "net_profit": round(net_profit, 2),
                    "net_margin_pct": _margin(revenue, total_expenses),
                }
                period = str(row.get("period") or row.get("period_label") or f"Row {i}")[:80]
                conn.execute(
                    """INSERT INTO financial_snapshots
                       (user_id, period_label, revenue, cost_of_goods, operating_expenses,
                        other_expenses, cash_on_hand, computed_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (_uid(user), period, revenue, cogs, opex, other, cash,
                     json.dumps(computed)),
                )
                inserted += 1
            conn.commit()
        return {"message": f"Imported {inserted} snapshots. Metrics computed deterministically.",
                "inserted": inserted}

    @router.get("/api/financial/insights")
    def financial_insights(user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Financial Intelligence")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT period_label, revenue, cost_of_goods, operating_expenses,
                          other_expenses, cash_on_hand, computed_json
                   FROM financial_snapshots WHERE user_id = ? ORDER BY id ASC""",
                (_uid(user),),
            ).fetchall()
        if len(rows) < 2:
            raise HTTPException(status_code=400, detail="Add at least two financial snapshots to see trends.")

        trend_facts = []
        for prev, curr in zip(rows, rows[1:]):
            prev_rev = _safe_float(prev["revenue"])
            curr_rev = _safe_float(curr["revenue"])
            prev_opex = _safe_float(prev["operating_expenses"])
            curr_opex = _safe_float(curr["operating_expenses"])
            prev_c = json.loads(prev["computed_json"])
            curr_c = json.loads(curr["computed_json"])
            trend_facts.append({
                "from": prev["period_label"],
                "to": curr["period_label"],
                "revenue_change_pct": _pct_change(prev_rev, curr_rev),
                "opex_change_pct": _pct_change(prev_opex, curr_opex),
                "gross_margin_delta_pct": (
                    round(curr_c.get("gross_margin_pct", 0) - prev_c.get("gross_margin_pct", 0), 2)
                    if curr_c.get("gross_margin_pct") is not None
                    and prev_c.get("gross_margin_pct") is not None else None
                ),
                "net_margin_delta_pct": (
                    round(curr_c.get("net_margin_pct", 0) - prev_c.get("net_margin_pct", 0), 2)
                    if curr_c.get("net_margin_pct") is not None
                    and prev_c.get("net_margin_pct") is not None else None
                ),
            })

        system = (
            "You are Carbon OS's financial analyst. You will be given Python-computed trend facts. "
            "You MUST NOT recompute or alter these numbers. Interpret them in plain business language, "
            "flag anything concerning, and propose 3 concrete diagnostic questions the CFO should ask. "
            "If a margin is declining while revenue grows, call that out explicitly."
        )
        user_prompt = json.dumps({"trend_facts": trend_facts,
                                  "latest_snapshot": dict(rows[-1])}, default=str)
        narrative = _ask_json(
            system + "\nReturn JSON: {\"headline\": \"...\", \"diagnostics\": [\"...\"], \"cfo_questions\": [\"...\"]}",
            user_prompt,
        )
        return {"trend_facts": trend_facts, "narrative": narrative}

    # =============================================================
    # MODULE 4 — RISK INTELLIGENCE & SCENARIOS (Business only)
    # =============================================================

    @router.post("/api/risk/scenario")
    def create_risk_scenario(body: ScenarioBody, user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Risk Intelligence")
        from app.db import connect
        with connect() as conn:
            finance = conn.execute(
                """SELECT period_label, revenue, cost_of_goods, operating_expenses,
                          other_expenses, cash_on_hand, computed_json
                   FROM financial_snapshots WHERE user_id = ? ORDER BY id DESC LIMIT 1""",
                (_uid(user),),
            ).fetchone()
        base = dict(finance) if finance else {}

        system = (
            "You are Carbon OS's risk scenario modeler. Simulate the scenario against the supplied baseline "
            "figures. Show EVERY arithmetic step explicitly in a 'calculations' array of strings. "
            "State every assumption. If a figure is missing, say so rather than fabricate it."
        )
        user_prompt = f"""Baseline financials (may be partial):
{json.dumps(base, default=str)}

Scenario: {body.scenario}
Stated assumptions: {body.assumptions or 'none provided'}

Return JSON:
{{
  "risk_category": "financial|operational|market|regulatory|strategic",
  "severity": "low|medium|high|critical",
  "summary": "...",
  "assumptions_used": ["..."],
  "calculations": ["step-by-step math strings"],
  "impact_areas": ["..."],
  "mitigation_recommendations": ["..."],
  "leading_indicators": ["..."]
}}
"""
        result = _ask_json(system, user_prompt)

        from app.db import connect
        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO risk_scenarios (user_id, scenario, assumptions, result_json)
                   VALUES (?, ?, ?, ?)""",
                (_uid(user), body.scenario, body.assumptions,
                 json.dumps(result, ensure_ascii=False)),
            )
            conn.commit()
            rid = cur.lastrowid
        return {"id": rid, "result": result}

    @router.get("/api/risk/scenarios")
    def list_risk_scenarios(user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Risk Intelligence")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT id, scenario, assumptions, result_json, created_at
                   FROM risk_scenarios WHERE user_id = ? ORDER BY id DESC LIMIT 30""",
                (_uid(user),),
            ).fetchall()
        return {"scenarios": [
            {**dict(r), "result": json.loads(r["result_json"])} for r in rows
        ]}

    # =============================================================
    # MODULE 5 — BUSINESS PERFORMANCE ANALYTICS (Business only)
    # =============================================================

    @router.post("/api/metrics")
    def add_metric(body: MetricBody, user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Performance Analytics")
        from app.db import connect
        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO business_metrics
                   (user_id, metric_name, value, previous_value, period_label)
                   VALUES (?, ?, ?, ?, ?)""",
                (_uid(user), body.metric_name.strip(), body.value,
                 body.previous_value, body.period_label.strip()),
            )
            conn.commit()
            mid = cur.lastrowid
        delta = _pct_change(body.previous_value, body.value) if body.previous_value else None
        return {"id": mid, "delta_pct": delta,
                "message": f"{body.metric_name} recorded."}

    @router.get("/api/metrics")
    def list_metrics(user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Performance Analytics")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT id, metric_name, value, previous_value, period_label, created_at
                   FROM business_metrics WHERE user_id = ? ORDER BY metric_name, id ASC""",
                (_uid(user),),
            ).fetchall()
        return {"metrics": [dict(r) for r in rows]}

    @router.get("/api/metrics/insights")
    def metrics_insights(user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Performance Analytics")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT metric_name, value, previous_value, period_label
                   FROM business_metrics WHERE user_id = ? ORDER BY metric_name, id ASC""",
                (_uid(user),),
            ).fetchall()
        if not rows:
            raise HTTPException(status_code=400, detail="Record at least one metric first.")

        # Group by metric, compute deterministic deltas
        grouped: dict[str, list[dict]] = {}
        for r in rows:
            grouped.setdefault(r["metric_name"], []).append(dict(r))

        summary = []
        for name, series in grouped.items():
            latest = series[-1]
            delta = _pct_change(latest.get("previous_value"), latest.get("value"))
            summary.append({
                "metric": name,
                "latest_value": latest["value"],
                "previous_value": latest.get("previous_value"),
                "period": latest["period_label"],
                "delta_pct": delta,
                "direction": (
                    "up" if delta is not None and delta > 0
                    else "down" if delta is not None and delta < 0
                    else "flat"
                ),
            })

        system = (
            "You are Carbon OS's performance analyst. You will receive Python-computed metric deltas. "
            "Do NOT recompute them. Interpret what stands out, flag metric pairs that conflict "
            "(e.g. churn up while retention claims are up), and propose 3 hypotheses to test."
        )
        user_prompt = json.dumps({"metrics": summary})
        narrative = _ask_json(
            system + "\nReturn JSON: {\"headline\": \"...\", \"standouts\": [\"...\"], \"conflicts\": [\"...\"], \"hypotheses\": [\"...\"]}",
            user_prompt,
        )
        return {"metrics_summary": summary, "narrative": narrative}

    # =============================================================
    # MODULE 6 — CUSTOMER & CONSUMER INTELLIGENCE (Business only)
    # =============================================================

    @router.post("/api/customer-insights")
    def analyze_customer_feedback(body: CustomerFeedbackBody, user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Customer Intelligence")
        system = (
            "You are Carbon OS's customer-intelligence analyst. Read the supplied feedback and extract "
            "themes with evidence quotes. Do NOT invent quotes — every quote must appear verbatim in the input. "
            "Separate complaints, requests, and praise. Score sentiment strictly on the evidence."
        )
        user_prompt = f"""Feedback text:
\"\"\"
{body.feedback_text}
\"\"\"

Return JSON:
{{
  "overall_sentiment": {{"score": -1.0, "label": "negative|mixed|positive", "confidence": "high|medium|low"}},
  "recurring_complaints": [{{"theme": "...", "frequency": "high|medium|low", "quote": "..."}}],
  "feature_requests": [{{"request": "...", "quote": "..."}}],
  "praise_themes": [{{"theme": "...", "quote": "..."}}],
  "customer_segments_hinted": ["..."],
  "recommended_actions": ["..."]
}}
The 'score' must be a float between -1.0 and 1.0 based on evidence, not a guess.
"""
        insights = _ask_json(system, user_prompt)

        from app.db import connect
        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO customer_insights (user_id, source_text, insights_json)
                   VALUES (?, ?, ?)""",
                (_uid(user), body.feedback_text[:20000],
                 json.dumps(insights, ensure_ascii=False)),
            )
            conn.commit()
            iid = cur.lastrowid
        return {"id": iid, "insights": insights}

    @router.get("/api/customer-insights")
    def list_customer_insights(user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Customer Intelligence")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT id, insights_json, created_at
                   FROM customer_insights WHERE user_id = ? ORDER BY id DESC LIMIT 20""",
                (_uid(user),),
            ).fetchall()
        return {"insights": [
            {"id": r["id"], "created_at": r["created_at"],
             "insights": json.loads(r["insights_json"])} for r in rows
        ]}

    # =============================================================
    # MODULE 7 — EXECUTIVE INTELLIGENCE REPORTS (Business only)
    # =============================================================

    @router.post("/api/exec-report")
    def generate_exec_report(body: ExecReportBody, user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Executive Reports")
        uid = _uid(user)

        # Gather all available intel from other modules for a grounded report
        from app.db import connect
        with connect() as conn:
            competitors = conn.execute(
                "SELECT name, industry, analysis_json FROM competitors WHERE user_id = ?",
                (uid,),
            ).fetchall()
            finance = conn.execute(
                """SELECT period_label, computed_json FROM financial_snapshots
                   WHERE user_id = ? ORDER BY id DESC LIMIT 4""",
                (uid,),
            ).fetchall()
            scenarios = conn.execute(
                """SELECT scenario, result_json FROM risk_scenarios
                   WHERE user_id = ? ORDER BY id DESC LIMIT 5""",
                (uid,),
            ).fetchall()
            metrics = conn.execute(
                """SELECT metric_name, value, previous_value, period_label
                   FROM business_metrics WHERE user_id = ?
                   ORDER BY metric_name, id ASC""",
                (uid,),
            ).fetchall()
            customer = conn.execute(
                """SELECT insights_json FROM customer_insights
                   WHERE user_id = ? ORDER BY id DESC LIMIT 3""",
                (uid,),
            ).fetchall()
            market = conn.execute(
                """SELECT topic, findings_json FROM market_research
                   WHERE user_id = ? ORDER BY id DESC LIMIT 3""",
                (uid,),
            ).fetchall()

        if not any([competitors, finance, scenarios, metrics, customer, market]):
            raise HTTPException(
                status_code=400,
                detail="No intelligence available yet. Use at least one Business module (competitors, financials, risk, metrics, customer feedback, or market research) before generating a report.",
            )

        # Compact the gathered data so the prompt stays manageable
        def _loads(s):
            try:
                return json.loads(s or "{}")
            except Exception:
                return {}

        competitor_brief = [
            {"name": r["name"], "industry": r["industry"],
             "analysis": _loads(r["analysis_json"])}
            for r in competitors
        ]
        finance_brief = [
            {"period": r["period_label"], "computed": _loads(r["computed_json"])}
            for r in finance
        ]
        scenario_brief = [
            {"scenario": r["scenario"], "result": _loads(r["result_json"])}
            for r in scenarios
        ]
        metrics_brief = [dict(r) for r in metrics]
        customer_brief = [_loads(r["insights_json"]) for r in customer]
        market_brief = [
            {"topic": r["topic"], "findings": _loads(r["findings_json"])}
            for r in market
        ]

        source_packet = {
            "business": _business(user),
            "period": body.period,
            "focus": body.focus,
            "competitors": competitor_brief,
            "financials": finance_brief,
            "scenarios": scenario_brief,
            "metrics": metrics_brief,
            "customer_insights": customer_brief,
            "market_research": market_brief,
        }

        system = (
            "You are Carbon OS's executive report writer. You will receive a source packet from the "
            "user's own workspace. Build an executive-ready report. Rules: "
            "(1) Cite the module that produced each claim (e.g. 'from competitor module', 'from financial snapshots'). "
            "(2) Never invent numbers or facts not present in the packet. "
            "(3) Where evidence is thin, say 'insufficient data' rather than guess. "
            "(4) Explicitly separate findings from recommendations. "
            "(5) Close with 3-5 prioritised strategic recommendations."
        )
        user_prompt = (
            "Build a JSON executive report from the following packet.\n\n"
            f"PACKET:\n{json.dumps(source_packet, default=str)}\n\n"
            "Return JSON:\n"
            "{\n"
            '  "title": "...",\n'
            '  "period": "...",\n'
            '  "executive_summary": "...",\n'
            '  "key_findings": [{"finding": "...", "source_module": "...", "confidence": "high|medium|low"}],\n'
            '  "competitor_highlights": ["..."],\n'
            '  "market_opportunities": ["..."],\n'
            '  "financial_highlights": ["..."],\n'
            '  "risk_flags": [{"risk": "...", "severity": "low|medium|high|critical", "source_module": "..."}],\n'
            '  "metric_scorecard": [{"metric": "...", "value": "...", "direction": "up|down|flat"}],\n'
            '  "customer_signals": ["..."],\n'
            '  "evidence_gaps": ["..."],\n'
            '  "strategic_recommendations": [{"recommendation": "...", "rationale": "...", "priority": "P0|P1|P2"}],\n'
            '  "methodology_note": "Generated by Carbon OS from workspace modules only. Verify before external distribution."\n'
            "}"
        )
        report = _ask_json(system, user_prompt)

        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO exec_reports (user_id, period, focus, report_json)
                   VALUES (?, ?, ?, ?)""",
                (uid, body.period, body.focus,
                 json.dumps(report, ensure_ascii=False)),
            )
            conn.commit()
            report_id = cur.lastrowid

        _log_query(
            uid,
            f"Executive report: {body.period} — {body.focus}",
            (report.get("executive_summary") or "")[:2000],
            "Strategy",
            [{"filename": "exec_report"}],
        )
        return {"id": report_id, "report": report}

    @router.get("/api/exec-report")
    def list_exec_reports(user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "Executive Reports")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT id, period, focus, report_json, created_at
                   FROM exec_reports WHERE user_id = ? ORDER BY id DESC LIMIT 20""",
                (_uid(user),),
            ).fetchall()
        return {"reports": [
            {"id": r["id"], "period": r["period"], "focus": r["focus"],
             "created_at": r["created_at"],
             "report": json.loads(r["report_json"])} for r in rows
        ]}

    # =============================================================
    # MODULE 8 — AI STRATEGIC ADVISOR (Business only)
    # =============================================================

    @router.post("/api/strategic-query")
    def strategic_advisor(body: StrategicQueryBody, user=Depends(current_user_dependency)):
        """
        The signature feature: a single question that pulls from every Business module
        the user has populated, plus their PDF knowledge base, and explains provenance.
        """
        require_plan(user, BUSINESS_ONLY, "AI Strategic Advisor")
        uid = _uid(user)

        from app.db import connect
        with connect() as conn:
            competitors = conn.execute(
                "SELECT name, industry, notes, analysis_json FROM competitors WHERE user_id = ?",
                (uid,),
            ).fetchall()
            finance = conn.execute(
                """SELECT period_label, revenue, cost_of_goods, operating_expenses,
                          other_expenses, cash_on_hand, computed_json
                   FROM financial_snapshots WHERE user_id = ?
                   ORDER BY id DESC LIMIT 4""",
                (uid,),
            ).fetchall()
            scenarios = conn.execute(
                """SELECT scenario, result_json FROM risk_scenarios
                   WHERE user_id = ? ORDER BY id DESC LIMIT 5""",
                (uid,),
            ).fetchall()
            metrics = conn.execute(
                """SELECT metric_name, value, previous_value, period_label
                   FROM business_metrics WHERE user_id = ?
                   ORDER BY metric_name, id ASC""",
                (uid,),
            ).fetchall()
            customer = conn.execute(
                """SELECT insights_json FROM customer_insights
                   WHERE user_id = ? ORDER BY id DESC LIMIT 3""",
                (uid,),
            ).fetchall()
            market = conn.execute(
                """SELECT topic, findings_json FROM market_research
                   WHERE user_id = ? ORDER BY id DESC LIMIT 3""",
                (uid,),
            ).fetchall()

        def _loads(s):
            try:
                return json.loads(s or "{}")
            except Exception:
                return {}

        # Try to pull document context via existing RAG retriever
        doc_context = ""
        doc_sources: list[dict] = []
        try:
            from app.rag import get_store
            store = get_store(uid)
            retriever = store.as_retriever(
                search_type="mmr",
                search_kwargs={"k": 5, "fetch_k": 12},
            )
            docs = retriever.invoke(body.question)
            parts = []
            seen = set()
            for d in docs:
                src = d.metadata.get("source", "Company document")
                page = d.metadata.get("page")
                key = (src, page)
                if key not in seen:
                    seen.add(key)
                    doc_sources.append({
                        "filename": src,
                        "page": int(page) + 1 if isinstance(page, int) else None,
                    })
                parts.append(
                    f"[Source: {src}; page: "
                    f"{int(page)+1 if isinstance(page, int) else 'unknown'}]\n"
                    f"{d.page_content}"
                )
            doc_context = "\n\n---\n\n".join(parts)
        except Exception as exc:
            logger.info("Strategic advisor: no doc context (%s)", type(exc).__name__)

        workspace_packet = {
            "business": _business(user),
            "competitors": [
                {"name": r["name"], "industry": r["industry"],
                 "notes": r["notes"], "analysis": _loads(r["analysis_json"])}
                for r in competitors
            ],
            "financials": [
                {**dict(r), "computed": _loads(r["computed_json"])}
                for r in finance
            ],
            "risk_scenarios": [
                {"scenario": r["scenario"], "result": _loads(r["result_json"])}
                for r in scenarios
            ],
            "metrics": [dict(r) for r in metrics],
            "customer_insights": [_loads(r["insights_json"]) for r in customer],
            "market_research": [
                {"topic": r["topic"], "findings": _loads(r["findings_json"])}
                for r in market
            ],
        }

        system = (
            "You are Carbon OS's AI Strategic Advisor — the single interface across the user's "
            "competitor, financial, risk, performance, customer and market intelligence modules plus "
            "their uploaded PDF knowledge base.\n\n"
            "Rules:\n"
            "1. Ground every claim in either the WORKSPACE DATA packet or the INTERNAL DOCUMENT CONTEXT. "
            "Cite which one with bracketed tags like [module: financials] or [doc: filename, page N].\n"
            "2. Never invent numbers. If a figure isn't in the packet, say so explicitly.\n"
            "3. Show your reasoning chain — which pieces of evidence led to which conclusion.\n"
            "4. Distinguish (a) direct evidence, (b) inference, (c) recommendation.\n"
            "5. If the question asks for a simulation, do the math visibly and mark assumptions.\n"
            "6. End with 'evidence_gaps' — what the user should collect next.\n"
        )
        user_prompt = (
            f"USER QUESTION:\n{body.question}\n\n"
            f"WORKSPACE DATA:\n{json.dumps(workspace_packet, default=str)[:14000]}\n\n"
            f"INTERNAL DOCUMENT CONTEXT:\n{doc_context[:12000] if doc_context else '(no documents retrieved)'}\n\n"
            "Return JSON:\n"
            "{\n"
            '  "answer": "direct answer in plain language",\n'
            '  "reasoning_chain": [{"step": "...", "evidence": "...", "source": "module:... | doc:..."}],\n'
            '  "recommendations": [{"action": "...", "rationale": "...", "priority": "P0|P1|P2"}],\n'
            '  "calculations": ["any arithmetic performed, step by step, or [] if none"],\n'
            '  "evidence_gaps": ["..."],\n'
            '  "confidence": "high|medium|low"\n'
            "}"
        )
        result = _ask_json(system, user_prompt)
        result["document_sources"] = doc_sources

        _log_query(
            uid,
            body.question[:2000],
            (result.get("answer") or "")[:8000],
            "Strategy",
            doc_sources or [{"filename": "strategic_advisor"}],
        )

        return {"result": result, "sources": doc_sources}

    @router.get("/api/strategic-query/history")
    def strategic_history(user=Depends(current_user_dependency)):
        require_plan(user, BUSINESS_ONLY, "AI Strategic Advisor")
        from app.db import connect
        with connect() as conn:
            rows = conn.execute(
                """SELECT id, question, answer, sources_json, created_at
                   FROM queries WHERE user_id = ? AND department = 'Strategy'
                   ORDER BY id DESC LIMIT 20""",
                (_uid(user),),
            ).fetchall()
        return {"history": [
            {"id": r["id"], "question": r["question"], "answer": r["answer"],
             "created_at": r["created_at"],
             "sources": json.loads(r["sources_json"] or "[]")}
            for r in rows
        ]}

    return router

def ensure_peak_tables():
    """Ensure all peak feature database tables exist."""
    from app.db import connect
    with connect() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS competitors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            analysis_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, name)
        );
        CREATE TABLE IF NOT EXISTS market_research (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            topic TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT '',
            geography TEXT NOT NULL DEFAULT '',
            findings_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS financial_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            period_label TEXT NOT NULL,
            revenue REAL NOT NULL DEFAULT 0,
            cost_of_goods REAL NOT NULL DEFAULT 0,
            operating_expenses REAL NOT NULL DEFAULT 0,
            other_expenses REAL NOT NULL DEFAULT 0,
            cash_on_hand REAL NOT NULL DEFAULT 0,
            computed_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS risk_scenarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            scenario TEXT NOT NULL,
            assumptions TEXT NOT NULL DEFAULT '',
            result_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS business_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            metric_name TEXT NOT NULL,
            value REAL NOT NULL,
            previous_value REAL,
            period_label TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS customer_insights (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            source_text TEXT NOT NULL,
            insights_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS exec_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            period TEXT NOT NULL,
            focus TEXT NOT NULL DEFAULT '',
            report_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_competitors_user ON competitors(user_id);
        CREATE INDEX IF NOT EXISTS idx_market_user ON market_research(user_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_financial_user ON financial_snapshots(user_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_risk_user ON risk_scenarios(user_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_metrics_user ON business_metrics(user_id, metric_name);
        CREATE INDEX IF NOT EXISTS idx_customer_user ON customer_insights(user_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_execreports_user ON exec_reports(user_id, created_at);
        CREATE TABLE IF NOT EXISTS strategic_queries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            sources_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        conn.commit()

