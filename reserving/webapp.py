"""
Local web UI for the reserving engine.

Launch:  .venv/bin/python app.py   then open http://127.0.0.1:5051

Design notes:
  - Everything still flows through data/policy_book.xlsx — the UI is a
    front end over exactly the same engine and files as the CLI scripts,
    so results are identical either way.
  - No external assets (fonts/CDNs): works fully offline.
"""

import os
import traceback

import pandas as pd
from flask import Flask, render_template_string, request, send_file

from reserving.assumptions import make_base_assumptions
from reserving.excel_io import read_assumptions, read_policies, write_input_workbook
from reserving.model_points import read_model_points, validate_model_points
from reserving.service import run_valuation

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_DIR = os.path.join(ROOT, "data")
BOOK_PATH = os.path.join(DATA_DIR, "policy_book.xlsx")

app = Flask(__name__)

# Shared stylesheet (also used by the stateless online UI in webapp_online.py)
STYLE = """
<style>
  :root { --navy:#1f4e78; --light:#d9e1f2; --bg:#f6f8fb; --text:#1c2733; }
  * { box-sizing: border-box; }
  body { font-family: -apple-system, "Segoe UI", Arial, sans-serif; margin:0;
         background:var(--bg); color:var(--text); }
  header { background:var(--navy); color:#fff; padding:16px 32px; }
  header h1 { margin:0; font-size:20px; font-weight:600; }
  header .sub { font-size:13px; opacity:.8; margin-top:2px; }
  main { max-width:1080px; margin:0 auto; padding:24px 32px 64px; }
  .banner { padding:10px 16px; border-radius:8px; margin:16px 0; font-size:14px; }
  .banner.err { background:#fdecea; color:#8a1f11; border:1px solid #f5c6c0; }
  .banner.ok  { background:#e8f5e9; color:#1b5e20; border:1px solid #c8e6c9; }
  .cards { display:flex; gap:16px; flex-wrap:wrap; margin:20px 0; }
  .card { background:#fff; border:1px solid #e3e9f2; border-radius:10px;
          padding:16px 20px; flex:1 1 200px; }
  .card .label { font-size:12px; text-transform:uppercase; letter-spacing:.05em;
                 color:#5b6b7c; }
  .card .value { font-size:26px; font-weight:650; margin-top:4px; }
  .card.capital .value { color:var(--navy); }
  section { background:#fff; border:1px solid #e3e9f2; border-radius:10px;
            padding:20px 24px; margin:20px 0; }
  section h2 { margin:0 0 6px; font-size:16px; color:var(--navy); }
  section .hint { font-size:13px; color:#5b6b7c; margin:0 0 14px; }
  label { font-size:13px; color:#39485a; display:block; margin-bottom:4px; }
  input[type=number] { width:110px; padding:7px 9px; border:1px solid #c6d0dd;
                       border-radius:6px; font-size:14px; }
  input[type=file] { font-size:13px; }
  .row { display:flex; gap:24px; align-items:flex-end; flex-wrap:wrap; }
  button { background:var(--navy); color:#fff; border:0; border-radius:6px;
           padding:9px 20px; font-size:14px; font-weight:600; cursor:pointer; }
  button:hover { background:#173a5a; }
  a.dl { display:inline-block; margin:4px 12px 4px 0; color:var(--navy);
         font-size:14px; font-weight:600; text-decoration:none; }
  a.dl:hover { text-decoration:underline; }
  table.tbl { border-collapse:collapse; width:100%; font-size:13px; margin-top:8px; }
  table.tbl th { background:var(--navy); color:#fff; padding:7px 10px; text-align:right;
                 font-weight:600; }
  table.tbl th:first-child, table.tbl td:first-child { text-align:left; }
  table.tbl td { padding:6px 10px; text-align:right; border-bottom:1px solid #edf1f7; }
  table.tbl tr:last-child td { border-top:2px solid var(--navy); font-weight:650;
                               background:var(--light); }
  .scroll { overflow-x:auto; }
  footer { font-size:12px; color:#7a8798; margin-top:32px; }
</style>
"""

PAGE = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Reserving Engine</title>
""" + STYLE + """
</head>
<body>
<header>
  <h1>Term Assurance Reserving Engine</h1>
  <div class="sub">Net premium reserve method &middot; valuation date {{ book.valuation_date }}
    &middot; basis {{ book.basis_id }}</div>
</header>
<main>
  {% if error %}<div class="banner err"><strong>Error:</strong> {{ error }}</div>{% endif %}
  {% if message %}<div class="banner ok">{{ message }}</div>{% endif %}

  <div class="cards">
    <div class="card"><div class="label">Policies in book</div>
      <div class="value">{{ book.count }}</div></div>
    <div class="card"><div class="label">In force (valued)</div>
      <div class="value">{{ book.in_force }}</div></div>
    <div class="card"><div class="label">Sum assured in force</div>
      <div class="value">{{ book.sum_assured }}</div></div>
    <div class="card"><div class="label">Annual premium in force</div>
      <div class="value">{{ book.premium }}</div></div>
  </div>

  <section>
    <h2>Run valuation</h2>
    <p class="hint">Values every in-force policy at {{ book.valuation_date }} on the base
      basis, plus a stressed basis derived with the multipliers below.
      Capital requirement = stressed reserve &minus; base reserve.</p>
    <form method="post" action="/run" class="row">
      <div><label>Mortality &times;</label>
        <input type="number" name="mortality" step="0.01" min="0.1" max="5"
               value="{{ form.mortality }}"></div>
      <div><label>Lapse &times;</label>
        <input type="number" name="lapse" step="0.01" min="0" max="5"
               value="{{ form.lapse }}"></div>
      <div><button type="submit">Run valuation</button></div>
    </form>
  </section>

  {% if run %}
  <div class="cards">
    <div class="card"><div class="label">Base reserve</div>
      <div class="value">{{ run.base_reserve }}</div></div>
    <div class="card"><div class="label">Stressed reserve</div>
      <div class="value">{{ run.stressed_reserve }}</div></div>
    <div class="card capital"><div class="label">Capital requirement</div>
      <div class="value">{{ run.capital }}</div>
      <div class="label">{{ run.capital_pct }} of base</div></div>
  </div>

  <section>
    <h2>Downloads</h2>
    <a class="dl" href="/download/report">&#8595; Board report (Excel)</a>
    <a class="dl" href="/download/book">&#8595; Input policy book</a>
    <p class="hint">Board report tabs: Summary, Reserves, Base_vs_Stress, Policy_Reserves,
      Policy_Cashflows. Stress basis: {{ run.stress_basis_id }}.
      Note: the lapse stress affects cash flows only — the net premium reserve uses
      mortality and interest, so capital is mortality-driven.</p>
  </section>

  <section>
    <h2>Base vs stress by start-year cohort</h2>
    <div class="scroll">{{ run.by_cohort | safe }}</div>
  </section>

  <section>
    <h2>Base reserves by entry-age band</h2>
    <div class="scroll">{{ run.by_age_band | safe }}</div>
  </section>

  <section>
    <h2>Ten largest policy reserves</h2>
    <div class="scroll">{{ run.top_policies | safe }}</div>
  </section>
  {% endif %}

  <section>
    <h2>Load a new model point file</h2>
    <p class="hint">Excel file in the standard 14-column layout ("term assurance data"
      sheet). It is validated (ages, premium terms, maturity dates), then replaces the
      current policy book. You can also edit
      <code>data/policy_book.xlsx</code> directly in Excel and just re-run.</p>
    <form method="post" action="/upload" enctype="multipart/form-data" class="row">
      <div><input type="file" name="file" accept=".xlsx" required></div>
      <div><button type="submit">Validate &amp; load</button></div>
    </form>
  </section>

  <footer>All formulas are documented in the engine source (reserving/projection.py).
    Every figure traces to an assumption set id. UI and CLI scripts share the same
    engine and input workbook.</footer>
</main>
</body>
</html>
"""


def _money(x: float) -> str:
    return f"{x:,.0f}"


def _table(df: pd.DataFrame, money_cols, total_cols=None) -> str:
    """DataFrame -> styled HTML table with an appended TOTAL row."""
    df = df.copy()
    if total_cols:
        total = {c: df[c].sum() for c in total_cols}
        label_col = df.columns[0]
        row = {c: total.get(c, "") for c in df.columns}
        row[label_col] = "TOTAL"
        if "policy_count" in df.columns and "policy_count" not in total:
            row["policy_count"] = df["policy_count"].sum()
        df.loc[len(df)] = row
    for c in money_cols:
        if c in df.columns:
            df[c] = df[c].map(lambda v: _money(v) if v != "" else "")
    return df.to_html(index=False, classes="tbl", border=0)


def _book_overview() -> dict:
    policies = read_policies(BOOK_PATH)
    assumptions = read_assumptions(BOOK_PATH)
    in_force = [p for p in policies if p.status == "IN_FORCE"]
    return {
        "count": len(policies),
        "in_force": len(in_force),
        "sum_assured": _money(sum(p.sum_assured for p in in_force)),
        "premium": _money(sum(p.annual_premium for p in in_force)),
        "valuation_date": str(assumptions.effective_date),
        "basis_id": assumptions.assumption_set_id,
    }


def _render(run=None, form=None, error=None, message=None):
    try:
        book = _book_overview()
    except Exception as exc:  # unreadable book: show the reason, keep UI up
        book = {"count": "—", "in_force": "—", "sum_assured": "—", "premium": "—",
                "valuation_date": "—", "basis_id": "—"}
        error = error or f"Could not read policy book: {exc}"
    return render_template_string(
        PAGE, book=book, run=run,
        form=form or {"mortality": "1.10", "lapse": "0.80"},
        error=error, message=message,
    )


@app.route("/")
def index():
    return _render()


@app.route("/run", methods=["POST"])
def run():
    form = {"mortality": request.form.get("mortality", "1.10"),
            "lapse": request.form.get("lapse", "0.80")}
    try:
        result = run_valuation(BOOK_PATH, float(form["mortality"]), float(form["lapse"]))
    except Exception as exc:
        traceback.print_exc()
        return _render(form=form, error=str(exc))

    money = ["sum_assured", "annual_premium", "base_reserve", "stressed_reserve",
             "capital_requirement", "total_reserve"]
    run_view = {
        "base_reserve": _money(result.base_reserve),
        "stressed_reserve": _money(result.stressed_reserve),
        "capital": _money(result.capital_requirement),
        "capital_pct": f"{result.capital_requirement / result.base_reserve:.1%}",
        "stress_basis_id": result.stress_basis_id,
        "by_cohort": _table(result.by_cohort, money,
                            total_cols=["sum_assured", "base_reserve",
                                        "stressed_reserve", "capital_requirement"]),
        "by_age_band": _table(result.by_age_band, money,
                              total_cols=["sum_assured", "annual_premium", "total_reserve"]),
        "top_policies": _table(result.top_policies, money),
    }
    return _render(run=run_view, form=form,
                   message=f"Valuation complete on {result.base_basis_id} vs "
                           f"{result.stress_basis_id}. Board report written.")


@app.route("/upload", methods=["POST"])
def upload():
    file = request.files.get("file")
    if not file or not file.filename:
        return _render(error="No file selected.")
    tmp_path = os.path.join(DATA_DIR, "_upload_tmp.xlsx")
    try:
        file.save(tmp_path)
        policies, source = read_model_points(tmp_path)
        problems = validate_model_points(source)
        if problems:
            shown = "; ".join(problems[:5]) + (" …" if len(problems) > 5 else "")
            return _render(error=f"Source file failed validation ({len(problems)} issues): {shown}")
        val_dates = source["DOV"].unique()
        if len(val_dates) != 1:
            return _render(error="Source file has mixed valuation dates (DOV column).")
        dov = pd.Timestamp(val_dates[0]).date()
        assumptions = make_base_assumptions(
            assumption_set_id=f"BASE-{dov:%Y%m%d}-v1", effective_date=dov
        )
        write_input_workbook(BOOK_PATH, policies, assumptions, source_data=source)
        return _render(message=f"Loaded {len(policies)} policies from {file.filename}; "
                               f"valuation date {dov}. Policy book replaced.")
    except Exception as exc:
        traceback.print_exc()
        return _render(error=f"Import failed: {exc}")
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


@app.route("/download/report")
def download_report():
    return send_file(os.path.join(DATA_DIR, "board_report.xlsx"), as_attachment=True)


@app.route("/download/book")
def download_book():
    return send_file(BOOK_PATH, as_attachment=True)
