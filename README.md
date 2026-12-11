# Risk Miner

Institutional memory for public water and sewage investments: it mines Polish public-procurement notices for what actually went wrong in finished contracts and uses that history to flag risks in a new investment.

Built at HackNation 2026 (Bydgoszcz, 21–22 November 2026) for the challenge set by the Polish Ministry of Funds and Regional Policy (task 02). Project page: [riskminer.madejski.it](https://riskminer.madejski.it).

![Backtest on historical contracts](docs/img/dowod-liczby.png)

## What it does

- **Builds a case base on its own.** Downloads contract-amendment and contract-completion notices from the public e-Zamówienia API (BZP) and from TED, links them into one record per contract and computes the real cost and time deviation.
- **Finds risk events with a quote.** Reasons for amendments are mapped to a risk catalogue (ground conditions, extra works, design documentation, weather, indexation and more), each with the quoted sentence and the notice number.
- **Assesses a new investment.** From a description or a PDF/DOCX: similar finished contracts, delay risk with a per-feature explanation, a schedule check, a cost reserve from the p75/p90 cost deviation of similar contracts, red flags and suggested contract clauses, each with its basis.
- **Monitors contracts in progress.** Raises an alert for every new amendment of a contract that has no completion notice yet.
- **Keeps the expert in charge.** Every event and every link between notices waits for approval, correction or rejection; an approved event can become a pattern for similar sentences.

| New investment | Expert panel | Monitoring |
|---|---|---|
| ![New investment](docs/img/nowa-plan.png) | ![Expert panel](docs/img/ekspert.png) | ![Monitoring](docs/img/monitor.png) |

## How it works

```mermaid
flowchart LR
  BZP[e-Zamówienia API] --> ING[ingest]
  TED[TED API v3] --> ING
  XLS[project records .xls/.csv] --> PRJ[projects]
  DOC[PDF / DOCX] --> DOCS[documents]
  ING --> ENR[enrich: chain of notices]
  ENR --> DB[(SQLite)]
  PRJ --> DB
  DOCS --> DB
  DB --> RISK[analyze: risk events]
  RISK --> SIGN[score at signing]
  SIGN --> BT[backtest]
  SIGN --> NEW[new investment]
  DB --> MON[monitor]
```

1. **Linking.** Notices are joined by identifiers found in their text (OCID, BZP notice number, contractor tax ID, contract date) and verified automatically.
2. **Score at signing.** A transparent logistic regression on what is known on the day the contract is signed: value, spending pace, EU funding, design-and-build, type of contracting authority, CPV scope. Each score has a breakdown of feature contributions.
3. **Backtest without leakage.** Every finished contract is scored by a model that has not seen it or any contract of the same contracting authority, and the score is compared with the completion notice. A strictly time-ordered variant only uses results published before signing. On 2,607 finished contracts (Jan 2024 – Jun 2025) the top fifth by score ended late 3.1 times as often as the bottom fifth (47% vs 15%), AUC 0.65.
4. **New sector without code changes.** A sector is two JSON files: CPV codes and features in `config/sectors/<code>.json` and a risk catalogue in `config/catalog/<code>_start.json`. A road-construction sector is included as an example.
5. **Optional local model.** Everything runs on rules. A local model (e.g. Ollama with `qwen2.5:7b`) can propose categories for amendments the rules did not classify; each proposal carries a quote checked against the source and waits for the expert.

## Tech stack

Python 3.11+, SQLite, NumPy, Streamlit, pypdf, python-docx, openpyxl/xlrd · public APIs: e-Zamówienia (BZP), TED v3 · optional Ollama · pytest · uv.

## Run it locally

```bash
uv run python -m riskminer demo     # loads an 8 MB database snapshot built by the same pipeline
uv run streamlit run app.py
```

Without uv (Python 3.11+):

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m riskminer demo && .venv/bin/streamlit run app.py
```

Live ingestion and other steps:

```bash
uv run python -m riskminer ingest --from 2025-07-01 --to 2025-07-07
uv run python -m riskminer analyze
uv run python -m riskminer backtest --mode time
uv run python -m riskminer monitor --days 7
uv run python -m riskminer new "opis inwestycji"     # analysis of a new investment to JSON
RISKMINER_SECTOR=drogi uv run streamlit run app.py   # road sector, separate database
uv run pytest -q
```

No API key is needed. The optional model is configured in `config/config.toml` (template: `config/config.example.toml`).

## Project structure

```
riskminer/sources   BZP and TED clients with cache and request log
riskminer/parse     parsing of BZP notice text
riskminer/          ingest, enrich, projects, documents, risk, signing, backtest, analysis, monitor, review, export
config/             sector definitions and risk catalogues
app.py              Streamlit UI: new investment, backtest, expert panel, case base, monitoring, data feed
data/demo           database snapshot for the demo
tests/              pytest suite
docs/               architecture, demo script, screenshots, presentation
```

## Status

Hackathon prototype, not maintained. The UI and documentation are in Polish.

More of my work: [madejski.ai](https://madejski.ai)
