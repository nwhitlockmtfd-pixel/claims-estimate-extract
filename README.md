# claims-estimate-extract

Reads a property insurance estimate PDF and returns every line item, the header and the totals as checked, structured data. Anything that doesn't add up is flagged for a person, with the page and line it came from.

I write insurance claim supplements for roofing contractors. Most of that job is reading a carrier's estimate line by line and finding what's missing or short. This is the first step of that work, done by software: get the numbers off the PDF without trusting a language model to do arithmetic.

It has three parts:

1. **Extraction pipeline.** PDF to validated JSON, one page at a time, using the Claude API.
2. **Policy search.** Finds the policy language that answers a question and quotes it with the page number.
3. **MCP server.** Exposes both to Claude Desktop, Claude Code or the Agent SDK as tools.

## Status

This is a working demo, not a product.

- The 62 tests run offline against a scripted stand-in for the model. They prove the validation, retry, reconciliation and citation logic. They do not prove how well Claude reads a real estimate.
- The sample PDFs are synthetic. The estimate is laid out like a carrier estimate, but it is not a real Xactimate export, and real ones vary by carrier and version.
- Before using this on live claims it needs a test set of real, de-identified estimates with known correct answers, and an accuracy number measured against them.

## How it keeps the model honest

The model reads. Code checks.

| Risk | What stops it |
|---|---|
| Model returns the wrong shape or a bad value | Forced tool call into a strict schema. Unknown fields, negative money and junk units are rejected. |
| Model fixes or rounds a number | The prompt forbids calculating. The code redoes the math itself: quantity x price + tax = RCV, RCV - depreciation = ACV, lines sum to the stated totals, ACV - deductible = net claim. |
| Model invents a line | Each line's description and RCV must appear in that page's own text. |
| Model drops a line | Totals stop matching and line numbers show a gap. |
| API is down or times out | Retried with backoff. If it stays down, that page is marked failed and the rest of the document still comes back. |
| Page is a scan or unreadable | Sent to the model as an image and flagged for a visual check. The model can also mark a page unreadable, which fails it. |
| Policy answer isn't in the policy | Every quote is compared word for word against the source passage. No verified quote, no answer. |
| Agent reads files it shouldn't | The MCP server only opens PDFs under one configured folder. |

A run ends with `needs_review: true` or `false`. Nothing here sends anything to a carrier.

Example: the model swaps two digits on one line (8,616.45 read as 8,166.45).

```
[error] p1 Laminated - comp. shingle rfg. - w/out felt: the RCV amount 8166.45 does not appear in the text of page 1
[error] p1 Laminated - comp. shingle rfg. - w/out felt: 31.67 SQ x 265.40 + tax 211.23 = 8616.45, but the line shows RCV 8166.45
[error] p1 Laminated - comp. shingle rfg. - w/out felt: RCV 8166.45 - depreciation 2584.94 = 5581.51, but the line shows ACV 6031.51
[error]    Stated rcv total is 14632.59 but the extracted lines add up to 14182.59 (difference 450.00). A line may be missing, duplicated or misread.
```

## Run it

Requires Python 3.11 or newer.

```bash
pip install -r requirements-dev.txt
python -m pytest -q                      # 62 tests, no API key needed
```

With a key:

```bash
cp .env.example .env                     # add ANTHROPIC_API_KEY, then: export $(cat .env | xargs)
python -m claims_extract estimate samples/sample_estimate.pdf -o out.json
python -m claims_extract check out.json  # re-run the math after editing, no model call
python -m claims_extract policy samples/sample_policy.pdf "How long do I have to claim withheld depreciation?"
python -m claims_extract policy samples/sample_policy.pdf "Is matching covered?" --answer
```

As an API:

```bash
uvicorn claims_extract.api:app
curl -F file=@samples/sample_estimate.pdf localhost:8000/extract
```

## Use it from Claude (MCP)

Add this to your Claude Desktop or Claude Code MCP config:

```json
{
  "mcpServers": {
    "claims-extract": {
      "command": "python",
      "args": ["-m", "claims_extract.mcp_server"],
      "env": {
        "ANTHROPIC_API_KEY": "your key",
        "CLAIMS_DATA_DIR": "/path/to/a/folder/of/pdfs"
      }
    }
  }
}
```

| Tool | What it does |
|---|---|
| `list_documents` | Lists the PDFs in the data folder |
| `extract_estimate` | Runs the full pipeline on one estimate |
| `check_estimate` | Re-runs the arithmetic on edited data, no model call |
| `search_policy` | Returns the policy passages most relevant to a question, with page numbers |

All four are read-only.

## Layout

```
claims_extract/
  schemas.py      data contracts, money parsing, tool schema
  pdf_reader.py   page splitting, text layer detection
  extractor.py    Claude call, transport retry, validation repair loop
  reconcile.py    arithmetic and grounding checks (no model)
  pipeline.py     ties a whole document together
  retrieval.py    BM25 policy search and quote-verified answers
  mcp_server.py   MCP tools
  api.py          FastAPI endpoints
  cli.py          command line
scripts/          builds the synthetic sample PDFs
tests/            62 offline tests
```

## Design choices

- **One page per model call.** Smaller inputs, page-level citations for free, and one bad page doesn't sink the document.
- **Decimal everywhere.** No floats touch money.
- **BM25, not a vector database.** A policy is a few dozen pages and the questions use the policy's own words. Lexical search is easy to audit and has nothing to host. `PolicyIndex.search` is the one place to swap in embeddings if that stops being true.
- **Policy answers are a reading, not a coverage opinion.** The prompt says so and the tool descriptions say so.

## Next

- An evaluation set of real de-identified estimates with expected output, and a per-field accuracy score.
- Overhead and profit, sales tax summary lines and multi-coverage estimates (dwelling, other structures, contents).
- Comparing a carrier estimate against a contractor estimate line by line.

MIT license.
