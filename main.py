#!/usr/bin/env python3
"""News Trend Detector.

Detects trending topics in the latest news using TF-IDF over articles from the
newsdata.io API, then prints / saves / emails a daily trend report.

Two modes:
  * single category   --category technology
  * comparison        --compare technology,business,sports

In comparison mode the exact same TF-IDF pass from trend_detector.py is run
separately for each category, and the ranked results are printed side by side
as a table.

Built for the newsdata.io FREE tier: only the /news endpoint with basic params
is used. The paid /archive endpoint is intentionally avoided.
"""
import argparse
import os
import sys
from datetime import datetime, timezone

from newsdata_client import NewsDataClient, NewsDataError
from trend_detector import detect_trends
from emailer import send_email, EmailError


# Categories accepted by newsdata.io on the free plan. Unknown names are still
# sent (the API may add more over time) but the user gets a warning.
VALID_CATEGORIES = (
    "business", "crime", "domestic", "education", "entertainment",
    "environment", "food", "health", "lifestyle", "other", "politics",
    "science", "sports", "technology", "top", "tourism", "world",
)


def _load_dotenv():
    """Minimal .env loader (no external dependency required)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        # A broken .env should never take the tool down.
        pass


# --------------------------------------------------------------------------
# small formatting helpers
# --------------------------------------------------------------------------
def _utc_stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _fit(text, width):
    """Truncate `text` so it never exceeds `width` characters."""
    text = (text or "").strip()
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."


def _context_lines(args):
    return [
        "Generated: %s" % _utc_stamp(),
        "Filters: query=%s  country=%s  language=%s  pages=%s"
        % (args.query or "-", args.country or "any", args.language, args.pages),
    ]


def _column_width(n_cols):
    """Pick a per-column width that keeps the table readable in a terminal."""
    if n_cols <= 2:
        return 34
    if n_cols == 3:
        return 28
    if n_cols == 4:
        return 22
    return 18


def _parse_categories(raw):
    """Parse a comma-separated category list, de-duplicated, order preserved."""
    names = []
    for part in (raw or "").split(","):
        name = part.strip().lower()
        if name and name not in names:
            names.append(name)
    unknown = [n for n in names if n not in VALID_CATEGORIES]
    if unknown:
        print(
            "warning: unrecognised category name(s): %s (sending anyway)"
            % ", ".join(unknown),
            file=sys.stderr,
        )
    return names


# --------------------------------------------------------------------------
# report builders
# --------------------------------------------------------------------------
def build_single_report(category, trends, article_count, args):
    """Classic one-category report: ranked terms plus driving headlines."""
    label = category or args.query or "latest news"
    lines = ["NEWS TRENDS - %s" % label]
    lines.extend(_context_lines(args))
    lines.append("Articles analysed: %d" % article_count)
    lines.append("")

    if not trends:
        lines.append(
            "No trends detected. Try more --pages, a broader --query, "
            "or a different --category."
        )
        return "\n".join(lines)

    lines.append("%3s  %-34s%7s%10s" % ("#", "Trend", "Score", "Articles"))
    lines.append("-" * 55)
    for rank, item in enumerate(trends, 1):
        lines.append(
            "%3d  %-34s%7.3f%10d"
            % (rank, _fit(item.get("term", ""), 34),
               item.get("score", 0.0), item.get("article_count", 0))
        )
        for headline in (item.get("headlines") or [])[: args.headlines]:
            title = _fit(headline.get("title", ""), 66)
            if title:
                lines.append("       - %s" % title)
    return "\n".join(lines)


def _format_cell(item, width, result, row_index):
    """Render one table cell (term + score), padded to `width`."""
    if item is None:
        if row_index == 0 and result.get("error"):
            return _fit("(unavailable)", width).ljust(width)
        if row_index == 0 and not result.get("trends"):
            return _fit("(no trends found)", width).ljust(width)
        return " " * width
    suffix = "  %.3f" % item.get("score", 0.0)
    term = _fit(item.get("term", ""), max(4, width - len(suffix)))
    return (term + suffix).ljust(width)


def _overlap_lines(results):
    """Terms that show up in every category that returned data."""
    usable = [r for r in results if r.get("trends")]
    if len(usable) < 2:
        return []
    term_sets = [{t.get("term") for t in r["trends"]} for r in usable]
    shared = set.intersection(*term_sets)
    shared.discard(None)
    if not shared:
        return ["", "Overlapping terms: none - the categories are trending independently."]

    def total_score(term):
        return sum(
            t.get("score", 0.0)
            for r in usable for t in r["trends"] if t.get("term") == term
        )

    ordered = sorted(shared, key=total_score, reverse=True)
    return ["", "Overlapping terms (in every category shown): %s" % ", ".join(ordered)]


def build_comparison_report(results, args):
    """Side-by-side table of per-category TF-IDF results.

    `results` is a list of dicts:
        {category, trends, article_count, error}
    """
    n_cols = len(results)
    width = args.col_width if args.col_width and args.col_width > 0 else _column_width(n_cols)
    rank_w = 3
    sep = " | "
    rule_len = rank_w + n_cols * (width + len(sep))

    lines = [
        "NEWS TREND COMPARISON: %s"
        % " vs ".join(r["category"] for r in results)
    ]
    lines.extend(_context_lines(args))
    lines.append("")

    header = " " * rank_w + sep + sep.join(
        _fit(r["category"].upper(), width).ljust(width) for r in results
    )
    lines.append(header.rstrip())
    lines.append("-" * rule_len)

    depth = 0
    for result in results:
        depth = max(depth, len(result.get("trends") or []))
    depth = min(depth, args.top)

    if depth == 0:
        lines.append("No trends detected for any of the requested categories.")
    else:
        for row in range(depth):
            cells = []
            for result in results:
                trends = result.get("trends") or []
                item = trends[row] if row < len(trends) else None
                cells.append(_format_cell(item, width, result, row))
            lines.append(("%*d" % (rank_w, row + 1)) + sep + sep.join(cells).rstrip())

    lines.append("-" * rule_len)
    for result in results:
        if result.get("error"):
            lines.append("%-12s could not be fetched: %s"
                         % (result["category"] + ":", result["error"]))
        else:
            lines.append(
                "%-12s %d articles analysed, %d trends"
                % (result["category"] + ":",
                   result.get("article_count", 0),
                   len(result.get("trends") or []))
            )

    lines.extend(_overlap_lines(results))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# data collection
# --------------------------------------------------------------------------
def _trends_for_category(client, args, category):
    """Run the standard fetch + TF-IDF pass for a single category.

    Never raises: any failure is captured in the returned dict so that one bad
    category cannot wipe out the whole comparison table.
    """
    entry = {
        "category": category or "all",
        "trends": [],
        "article_count": 0,
        "error": None,
    }
    try:
        articles = client.fetch_latest(
            query=args.query,
            country=args.country,
            language=args.language,
            category=category,
            pages=args.pages,
        )
        entry["article_count"] = len(articles)
        entry["trends"] = detect_trends(
            articles,
            top_n=args.top,
            min_articles=args.min_articles,
            max_ngram=args.max_ngram,
        )
    except NewsDataError as exc:
        entry["error"] = str(exc)
    except Exception as exc:  # keep the other columns usable
        entry["error"] = "unexpected error: %s" % exc
    return entry


def _deliver(report, subject, args):
    """Print the report, optionally save it, optionally email it."""
    print(report)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as fh:
                fh.write(report + "\n")
            print("Saved report to %s" % args.output, file=sys.stderr)
        except OSError as exc:
            print("warning: could not write %s: %s" % (args.output, exc),
                  file=sys.stderr)

    if args.email:
        try:
            send_email(args.email, subject, report)
            print("Emailed report to %s" % args.email, file=sys.stderr)
        except EmailError as exc:
            print("warning: email not sent: %s" % exc, file=sys.stderr)
        except Exception as exc:
            print("warning: email not sent: %s" % exc, file=sys.stderr)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def build_parser():
    parser = argparse.ArgumentParser(
        prog="news-trend-detector",
        description="Detect trending topics in the latest news with TF-IDF "
                    "(newsdata.io free tier friendly).",
        epilog=(
            "examples:\n"
            "  python main.py --category technology\n"
            "  python main.py --compare technology,business,sports\n"
            "  python main.py --compare health,science --top 15 --output report.txt\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-q", "--query", help="keyword to search for")
    parser.add_argument("-c", "--category",
                        help="single newsdata.io category (e.g. technology)")
    parser.add_argument("--compare",
                        help="comma-separated categories to analyse separately "
                             "and print side by side "
                             "(e.g. technology,business,sports)")
    parser.add_argument("--country", help="2-letter country code (e.g. us, gb)")
    parser.add_argument("--language", default="en", help="language code (default: en)")
    parser.add_argument("--pages", type=int, default=3,
                        help="pages to pull per category (default: 3)")
    parser.add_argument("--top", type=int, default=10,
                        help="trends to show per category (default: 10)")
    parser.add_argument("--min-articles", dest="min_articles", type=int, default=2,
                        help="minimum articles a term must appear in (default: 2)")
    parser.add_argument("--max-ngram", dest="max_ngram", type=int, default=2,
                        help="largest phrase length to score (default: 2)")
    parser.add_argument("--headlines", type=int, default=2,
                        help="headlines shown per trend in single mode (default: 2)")
    parser.add_argument("--col-width", dest="col_width", type=int, default=0,
                        help="column width for --compare tables (default: automatic)")
    parser.add_argument("-o", "--output", help="also write the report to this file")
    parser.add_argument("--email", help="also email the report to this address")
    return parser


def main(argv=None):
    _load_dotenv()
    args = build_parser().parse_args(argv)

    if args.pages < 1:
        args.pages = 1
    if args.top < 1:
        args.top = 1

    api_key = os.environ.get("NEWSDATA_API_KEY")
    if not api_key:
        print(
            "error: NEWSDATA_API_KEY is not set. Get a free key at "
            "https://newsdata.io/register and put it in .env or your "
            "environment.",
            file=sys.stderr,
        )
        return 2

    try:
        client = NewsDataClient(api_key)
    except NewsDataError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    # ---- comparison mode -------------------------------------------------
    if args.compare:
        categories = _parse_categories(args.compare)
        if not categories:
            print("error: --compare needs at least one category name, "
                  "e.g. --compare technology,business", file=sys.stderr)
            return 2
        if args.category:
            print("note: --category is ignored while --compare is used.",
                  file=sys.stderr)

        results = []
        for index, category in enumerate(categories, 1):
            print("Fetching '%s' (%d/%d)..." % (category, index, len(categories)),
                  file=sys.stderr)
            results.append(_trends_for_category(client, args, category))

        report = build_comparison_report(results, args)
        subject = "News trend comparison: %s" % " vs ".join(categories)
        _deliver(report, subject, args)

        if all(r["error"] for r in results):
            return 1
        return 0

    # ---- single-category mode -------------------------------------------
    result = _trends_for_category(client, args, args.category)
    if result["error"]:
        print("error: %s" % result["error"], file=sys.stderr)
        return 1

    report = build_single_report(
        args.category, result["trends"], result["article_count"], args
    )
    subject = "News trends: %s" % (args.category or args.query or "latest news")
    _deliver(report, subject, args)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
