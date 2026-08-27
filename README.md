# News Trend Detector

Detect **trending topics** in the news using classic [TF-IDF](https://en.wikipedia.org/wiki/Tf%E2%80%93idf)
term weighting (via [scikit-learn](https://scikit-learn.org/)) over fresh articles pulled from the
[newsdata.io](https://newsdata.io/) news API — then optionally email yourself a clean daily trend report.

The tool scores the most distinctive, high-signal terms and phrases across the latest batch of
articles, ranks them, and shows the headlines driving each trend.

```
#  Trend                         Score   Articles
1  artificial intelligence       0.418   12
2  interest rates                0.371   9
3  general election              0.330   7
...
```

## Features

- Pulls the latest news from newsdata.io `/news` (works on the **FREE plan**).
- Ranks trending unigrams **and** bigrams with `TfidfVectorizer`.
- Shows the top headlines behind each trend.
- **Compares several categories side by side** in one table with `--compare`.
- Prints a report to the terminal, writes it to a file, and can **email** it (optional SMTP).
- Graceful degradation: rate limits, empty results, paid-only responses and a single failing
  category never crash the run.

## Install

```bash
git clone https://github.com/<you>/news-trend-detector.git
cd news-trend-detector
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # then paste your free newsdata.io key
```

Get a free API key at <https://newsdata.io/register> and set it in `.env`:

```
NEWSDATA_API_KEY=your_newsdata_api_key_here
```

## Usage

One category at a time:

```bash
python main.py --category technology
python main.py --query "climate" --country us --top 15
```

### Compare categories side by side

`--compare` takes a comma-separated list. Each category is fetched and scored with the **same**
TF-IDF pass independently, then the ranked results are printed as columns:

```bash
python main.py --compare technology,business,sports
```

```
NEWS TREND COMPARISON: technology vs business vs sports
Generated: 2026-08-27 09:14 UTC
Filters: query=-  country=any  language=en  pages=3

    | TECHNOLOGY                   | BUSINESS                     | SPORTS
------------------------------------------------------------------------------------------
  1 | artificial intelligence 0.418| interest rates          0.377| world cup          0.402
  2 | data centre             0.361| federal reserve         0.344| transfer window    0.355
  3 | chip makers             0.318| oil prices              0.301| premier league     0.298
------------------------------------------------------------------------------------------
technology:  58 articles analysed, 10 trends
business:    61 articles analysed, 10 trends
sports:      54 articles analysed, 10 trends

Overlapping terms (in every category shown): none - the categories are trending independently.
```

Notes:

- Column width adapts to how many categories you pass; override it with `--col-width`.
- A category that fails (rate limit, bad name, empty result) shows `(unavailable)` in its column —
  the other columns still render.
- Any other filters (`--query`, `--country`, `--language`, `--pages`, `--top`) apply to every
  category in the comparison.
- `--compare` overrides `--category`.
- Each category costs its own API calls, so on the free plan keep the list short (2–4) or lower
  `--pages`.

### Save or email the report

```bash
python main.py --compare health,science --output report.txt
python main.py --category top --email you@example.com
```

Emailing needs the optional SMTP variables from `.env.example` (`SMTP_HOST`, `SMTP_PORT`,
`SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`). If they are missing, the report is still printed and
saved — only the send is skipped with a warning.

### Daily report with cron

```cron
0 8 * * * cd /path/to/news-trend-detector && .venv/bin/python main.py --compare technology,business --email you@example.com
```

## Options

| Flag | Description | Default |
| --- | --- | --- |
| `-q`, `--query` | Keyword to search for | none |
| `-c`, `--category` | Single newsdata.io category | none |
| `--compare` | Comma-separated categories, scored separately and shown side by side | none |
| `--country` | 2-letter country code (`us`, `gb`, …) | any |
| `--language` | Language code | `en` |
| `--pages` | Pages pulled per category | `3` |
| `--top` | Trends shown per category | `10` |
| `--min-articles` | Minimum articles a term must appear in | `2` |
| `--max-ngram` | Largest phrase length scored | `2` |
| `--headlines` | Headlines per trend (single-category mode) | `2` |
| `--col-width` | Column width for `--compare` tables | automatic |
| `-o`, `--output` | Also write the report to a file | none |
| `--email` | Also email the report to this address | none |

Valid categories: `business`, `crime`, `domestic`, `education`, `entertainment`, `environment`,
`food`, `health`, `lifestyle`, `other`, `politics`, `science`, `sports`, `technology`, `top`,
`tourism`, `world`.

## Free-tier notes

This project deliberately sticks to what the newsdata.io **free plan** offers: the `/news` endpoint
with basic parameters and `nextPage` pagination. The paid `/archive` endpoint, sentiment and the
`ai_*` enrichment fields are never required. If the API answers with a rate-limit or an
upgrade-required message, the tool reports it in plain English instead of crashing.

## How it works

1. `newsdata_client.py` pages through `/news` and returns raw article dicts.
2. `trend_detector.py` cleans `title` + `description`, builds a TF-IDF matrix over the batch
   (unigrams + bigrams), and ranks terms by summed weight, keeping the headlines behind each term.
3. `main.py` formats the ranking — as a detailed list for one category, or as a table when several
   categories are compared — and hands it to `emailer.py` if `--email` was passed.

## License

MIT
