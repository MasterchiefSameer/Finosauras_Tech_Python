"""Deterministic Markdown summary renderer from validated `ConcallSummary` models."""

from src.summarizer.schemas import ConcallSummary


def _escape_cell(value: str | None) -> str:
    if not value:
        return "—"
    return value.replace("|", "\\|").replace("\n", " ").strip()


def render_markdown_summary(summary: ConcallSummary) -> str:
    """Render an institutional-grade GFM Markdown report strictly from `ConcallSummary`."""
    tickers = " / ".join(t for t in (summary.nse_symbol, summary.bse_scrip) if t) or "Listed Equity"
    quarter_tag = summary.quarter or "Earnings Concall"
    sentiment_badge = summary.overall_sentiment.upper()

    lines: list[str] = [
        f"# {summary.company_name} ({tickers}) — {quarter_tag}",
        "",
        f"**Call / Filing Date:** `{summary.call_date}` | **Management Tone:** `{sentiment_badge}`",
        "",
        "## TL;DR",
        summary.tldr.strip(),
        "",
        "## Key Financial & Operational Metrics",
    ]

    if summary.key_metrics:
        lines.extend(
            [
                "| Metric | Reported Value | YoY Change | QoQ Change | Period |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for metric in summary.key_metrics:
            lines.append(
                f"| {_escape_cell(metric.metric_name)} "
                f"| **{_escape_cell(metric.reported_value)}** "
                f"| {_escape_cell(metric.yoy_change)} "
                f"| {_escape_cell(metric.qoq_change)} "
                f"| {_escape_cell(metric.period)} |"
            )
    else:
        lines.append("_No explicit quantitative metrics stated in the transcript._")

    lines.extend(["", "## Management Guidance & Outlook"])
    if summary.guidance:
        for item in summary.guidance:
            target_suffix = (
                f" (`{item.target_range_or_value}`)" if item.target_range_or_value else ""
            )
            horizon_suffix = f" [{item.timeframe}]" if item.timeframe else ""
            lines.append(f"- **{item.topic}{horizon_suffix}:** {item.statement}{target_suffix}")
    else:
        lines.append("_No formal quantitative guidance stated on the call._")

    lines.extend(["", "## Management Commentary"])
    if summary.management_commentary:
        for point in summary.management_commentary:
            lines.append(f"- {point.strip()}")
    else:
        lines.append("_No prepared management commentary captured._")

    lines.extend(["", "## Segment & Vertical Performance"])
    if summary.segment_performance:
        for seg in summary.segment_performance:
            metric_tag = f" (`{seg.reported_metric}`)" if seg.reported_metric else ""
            lines.append(f"- **{seg.segment_name}{metric_tag}:** {seg.performance_summary}")
    else:
        lines.append("_No standalone segment breakdown discussed._")

    lines.extend(["", "## Notable Analyst Q&A"])
    if summary.notable_qa:
        for idx, qa in enumerate(summary.notable_qa, start=1):
            lines.extend(
                [
                    f"### {idx}. {qa.question_topic} — _{qa.analyst_name_or_firm}_",
                    f"- **Question:** {qa.question_summary}",
                    f"- **Management Answer:** {qa.management_answer}",
                    "",
                ]
            )
    else:
        lines.extend(["_No Q&A exchanges recorded in this transcript._", ""])

    lines.append("## Key Risks & Headwinds")
    if summary.risks_and_headwinds:
        for risk in summary.risks_and_headwinds:
            lines.append(f"- {risk.strip()}")
    else:
        lines.append("_No explicit risks or headwinds highlighted on the call._")

    return "\n".join(lines).strip() + "\n"
