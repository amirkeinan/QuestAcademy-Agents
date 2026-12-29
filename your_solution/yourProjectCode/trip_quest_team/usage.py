"""Token and USD cost telemetry tracker for multi-agent Stage 4 runs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .config import estimate_cost_usd


@dataclass
class CallUsageRecord:
    """Token and cost telemetry for a single ADK specialist invocation."""

    scenario_id: str
    round_num: int
    agent_name: str
    model_name: str
    prompt_tokens: int = 0
    candidates_tokens: int = 0
    thoughts_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_sec: float = 0.0


@dataclass
class UsageTracker:
    """Accumulates per-call token usage and estimated USD cost across scenarios."""

    records: list[CallUsageRecord] = field(default_factory=list)
    scenario_meta: dict[str, dict[str, Any]] = field(default_factory=dict)

    def record_call(
        self,
        scenario_id: str,
        round_num: int,
        agent_name: str,
        model_name: str,
        prompt_tokens: int,
        candidates_tokens: int,
        thoughts_tokens: int,
        total_tokens: int,
        latency_sec: float,
    ) -> CallUsageRecord:
        """Record a single LLM invocation and compute its estimated USD cost."""
        cost = estimate_cost_usd(
            model_name=model_name,
            prompt_tokens=prompt_tokens,
            output_tokens=candidates_tokens,
            thought_tokens=thoughts_tokens,
        )
        rec = CallUsageRecord(
            scenario_id=scenario_id or "unknown",
            round_num=round_num,
            agent_name=agent_name,
            model_name=model_name,
            prompt_tokens=prompt_tokens,
            candidates_tokens=candidates_tokens,
            thoughts_tokens=thoughts_tokens,
            total_tokens=total_tokens or (prompt_tokens + candidates_tokens + thoughts_tokens),
            estimated_cost_usd=cost,
            latency_sec=latency_sec,
        )
        self.records.append(rec)
        return rec

    def set_scenario_meta(
        self,
        scenario_id: str,
        status: str,
        rounds_used: int,
        alternatives_count: int = 0,
        elapsed_sec: float = 0.0,
    ) -> None:
        """Store high-level outcome metadata for a completed scenario."""
        self.scenario_meta[scenario_id] = {
            "status": status,
            "rounds_used": rounds_used,
            "alternatives_count": alternatives_count,
            "elapsed_sec": elapsed_sec,
        }

    def summarize_by_scenario(self) -> dict[str, dict[str, Any]]:
        """Aggregate token counts, models, latency, and USD cost per scenario."""
        grouped: dict[str, dict[str, Any]] = {}
        for rec in self.records:
            bucket = grouped.setdefault(
                rec.scenario_id,
                {
                    "prompt_tokens": 0,
                    "output_and_thought_tokens": 0,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                    "calls": 0,
                    "latency_sec": 0.0,
                    "models": set(),
                },
            )
            bucket["prompt_tokens"] += rec.prompt_tokens
            bucket["output_and_thought_tokens"] += rec.candidates_tokens + rec.thoughts_tokens
            bucket["total_tokens"] += rec.total_tokens
            bucket["estimated_cost_usd"] += rec.estimated_cost_usd
            bucket["calls"] += 1
            bucket["latency_sec"] += rec.latency_sec
            bucket["models"].add(rec.model_name)

        for sid, bucket in grouped.items():
            bucket["models"] = sorted(bucket["models"])
            meta = self.scenario_meta.get(sid, {})
            bucket.update(meta)
        return grouped

    def totals(self) -> dict[str, Any]:
        """Compute grand totals across all recorded calls."""
        prompt_tok = sum(r.prompt_tokens for r in self.records)
        out_thought_tok = sum(r.candidates_tokens + r.thoughts_tokens for r in self.records)
        total_tok = sum(r.total_tokens for r in self.records)
        cost_usd = sum(r.estimated_cost_usd for r in self.records)
        total_time = sum(r.latency_sec for r in self.records)
        return {
            "calls": len(self.records),
            "prompt_tokens": prompt_tok,
            "output_and_thought_tokens": out_thought_tok,
            "total_tokens": total_tok,
            "estimated_cost_usd": cost_usd,
            "latency_sec": total_time,
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize full telemetry for optional local JSON export."""
        return {
            "totals": self.totals(),
            "by_scenario": self.summarize_by_scenario(),
            "records": [asdict(r) for r in self.records],
        }

    def format_usage_report(self) -> str:
        """Render a human-readable execution, token, and USD cost summary table."""
        by_scn = self.summarize_by_scenario()
        grand = self.totals()
        lines = [
            "=" * 104,
            "TRIP QUEST STAGE 4 — EXECUTION, TOKEN & ESTIMATED COST SUMMARY",
            "=" * 104,
            (
                f"{'Scenario':<8} | {'Status':<10} | {'Rounds':<8} | {'Model(s)':<22} | "
                f"{'Prompt Tok':>10} | {'Out+Thk Tok':>11} | {'Total Tok':>10} | "
                f"{'Est. USD':>9} | {'Time':>6}"
            ),
            "-" * 104,
        ]
        for sid in sorted(by_scn.keys()):
            row = by_scn[sid]
            status = row.get("status", "unknown")
            rounds = str(row.get("rounds_used", "-"))
            alt_cnt = row.get("alternatives_count", 0)
            if alt_cnt:
                rounds = f"{rounds} (+{alt_cnt})"
            models_str = ",".join(row["models"])[:22]
            elapsed = row.get("elapsed_sec", row["latency_sec"])
            cost_str = f"${row['estimated_cost_usd']:.4f}"
            lines.append(
                f"{sid:<8} | {status:<10} | {rounds:<8} | {models_str:<22} | "
                f"{row['prompt_tokens']:>10,} | {row['output_and_thought_tokens']:>11,} | "
                f"{row['total_tokens']:>10,} | {cost_str:>9} | "
                f"{elapsed:>5.1f}s"
            )
        lines.append("-" * 104)
        scn_str = f"{len(by_scn)} scn"
        calls_str = f"{grand['calls']} calls"
        total_cost_str = f"${grand['estimated_cost_usd']:.4f}"
        lines.append(
            f"{'TOTAL':<8} | {scn_str:<10} | {calls_str:<8} | "
            f"{'':<22} | {grand['prompt_tokens']:>10,} | "
            f"{grand['output_and_thought_tokens']:>11,} | {grand['total_tokens']:>10,} | "
            f"{total_cost_str:>9} | {grand['latency_sec']:>5.1f}s"
        )
        lines.append("=" * 104)
        return "\n".join(lines)
