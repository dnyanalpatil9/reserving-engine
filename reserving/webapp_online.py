"""
Stateless public web UI — the deployable variant.

Privacy model (this is the whole point of the design):
  - NOTHING is stored server-side beyond a short-lived results cache.
    Each request: upload -> validate -> value -> results page + download
    links. The uploaded file itself is deleted as soon as the policy book
    is built from it.
  - Generated results (input book + board report) live in a per-run temp
    folder named by an unguessable token, deleted after RESULT_TTL_MINUTES
    (and opportunistically on every new run). Nothing survives a restart.
  - There are no accounts and no database; two users never share state.
  - Upload size is capped (MAX_UPLOAD_MB) and only .xlsx is accepted.

Run locally:   .venv/bin/python -m flask --app reserving.webapp_online run -p 5052
In production: gunicorn reserving.webapp_online:app  (see render.yaml)
"""

import os
import re
import secrets
import shutil
import tempfile
import time
import traceback

import pandas as pd
from flask import Flask, render_template_string, request, send_file

from reserving.assumptions import make_base_assumptions
from reserving.excel_io import write_input_workbook
from reserving.model_points import read_model_points, validate_model_points
from reserving.sample_data import make_sample_policies
from reserving.service import run_valuation
from reserving.webapp import STYLE, _money, _table

RESULT_TTL_MINUTES = 30
MAX_UPLOAD_MB = 2
RUNS_DIR = os.path.join(tempfile.gettempdir(), "reserving_online_runs")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024

PAGE = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Term Assurance Reserving — Online</title>
""" + STYLE + """
</head>
<body>
<header>
  <h1>Term Assurance Reserving Engine</h1>
  <div class="sub">Net premium reserve method &middot; upload a model point file, get
    reserves, stress capital and a board-ready workbook back</div>
</header>
<main>
  {% if error %}<div class="banner err"><strong>Error:</strong> {{ error }}</div>{% endif %}
  {% if message %}<div class="banner ok">{{ message }}</div>{% endif %}

  <section>
    <h2>Run a valuation</h2>
    <p class="hint">Upload an Excel model point file (standard 14-column layout,
      "term assurance data" sheet, max {{ max_mb }} MB) or tick "use sample data" to try
      the tool. Your file is processed in memory, never stored, and results are
      deleted after {{ ttl }} minutes.</p>
    <form method="post" action="/run" enctype="multipart/form-data" class="row">
      <div><label>Model point file (.xlsx)</label>
        <input type="file" name="file" accept=".xlsx"></div>
      <div><label>Mortality &times;</label>
        <input type="number" name="mortality" step="0.01" min="0.1" max="5"
               value="{{ form.mortality }}"></div>
      <div><label>Lapse &times;</label>
        <input type="number" name="lapse" step="0.01" min="0" max="5"
               value="{{ form.lapse }}"></div>
      <div><label><input type="checkbox" name="sample" value="1"
               {{ 'checked' if form.sample }}> use sample data</label></div>
      <div><button type="submit">Run valuation</button></div>
    </form>
  </section>

  {% if run %}
  <div class="cards">
    <div class="card"><div class="label">Policies valued</div>
      <div class="value">{{ run.in_force }}</div>
      <div class="label">of {{ run.book_size }} in file &middot; valuation
        {{ run.valuation_date }}</div></div>
    <div class="card"><div class="label">Base reserve</div>
      <div class="value">{{ run.base_reserve }}</div></div>
    <div class="card"><div class="label">Stressed reserve</div>
      <div class="value">{{ run.stressed_reserve }}</div></div>
    <div class="card capital"><div class="label">Capital requirement</div>
      <div class="value">{{ run.capital }}</div>
      <div class="label">{{ run.capital_pct }} of base</div></div>
  </div>

  <section>
    <h2>Downloads (available for {{ ttl }} minutes)</h2>
    <a class="dl" href="/download/{{ run.token }}/report">&#8595; Board report (Excel)</a>
    <a class="dl" href="/download/{{ run.token }}/book">&#8595; Input book as valued
      (policies + assumptions)</a>
    <p class="hint">Basis: {{ run.base_basis_id }} vs {{ run.stress_basis_id }}.
      The lapse stress affects cash flows only — the net premium reserve uses
      mortality and interest, so capital is mortality-driven.</p>
  </section>

  <section>
    <h2>Base vs stress by start-year cohort</h2>
    <div class="scroll">{{ run.by_cohort | safe }}</div>
  </section>

  <section>
    <h2>Ten largest policy reserves</h2>
    <div class="scroll">{{ run.top_policies | safe }}</div>
  </section>
  {% endif %}

  <footer>Net premium reserve method (PV future benefits &minus; PV future net premiums,
    mortality and interest only). Placeholder Gompertz mortality basis — for
    demonstration, not statutory filing. Nothing you upload is retained.</footer>
</main>
</body>
</html>
"""


def _purge_old_runs() -> None:
    """Delete run folders older than the TTL. Called on every /run."""
    if not os.path.isdir(RUNS_DIR):
        return
    cutoff = time.time() - RESULT_TTL_MINUTES * 60
    for name in os.listdir(RUNS_DIR):
        path = os.path.join(RUNS_DIR, name)
        try:
            if os.path.getmtime(path) < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


def _render(run=None, form=None, error=None, message=None):
    return render_template_string(
        PAGE, run=run, error=error, message=message, ttl=RESULT_TTL_MINUTES,
        max_mb=MAX_UPLOAD_MB,
        form=form or {"mortality": "1.10", "lapse": "0.80", "sample": False},
    )


@app.errorhandler(413)
def too_large(_):
    return _render(error=f"File too large (limit {MAX_UPLOAD_MB} MB)."), 413


@app.route("/")
def index():
    return _render()


@app.route("/run", methods=["POST"])
def run():
    form = {"mortality": request.form.get("mortality", "1.10"),
            "lapse": request.form.get("lapse", "0.80"),
            "sample": bool(request.form.get("sample"))}
    _purge_old_runs()
    token = secrets.token_urlsafe(24)
    run_dir = os.path.join(RUNS_DIR, token)
    os.makedirs(run_dir, exist_ok=True)
    book_path = os.path.join(run_dir, "policy_book.xlsx")
    try:
        if form["sample"]:
            # Built-in synthetic book: lets anyone try the tool with no data.
            policies = make_sample_policies()
            assumptions = make_base_assumptions()
            write_input_workbook(book_path, policies, assumptions)
            source_name = "built-in sample (25 synthetic policies)"
        else:
            file = request.files.get("file")
            if not file or not file.filename:
                shutil.rmtree(run_dir, ignore_errors=True)
                return _render(form=form, error="Choose a file or tick 'use sample data'.")
            upload_path = os.path.join(run_dir, "_upload.xlsx")
            file.save(upload_path)
            try:
                policies, source = read_model_points(upload_path)
                problems = validate_model_points(source)
                if problems:
                    shown = "; ".join(problems[:5]) + (" …" if len(problems) > 5 else "")
                    return _render(form=form, error=f"File failed validation "
                                                    f"({len(problems)} issues): {shown}")
                val_dates = source["DOV"].unique()
                if len(val_dates) != 1:
                    return _render(form=form, error="Mixed valuation dates (DOV column).")
                dov = pd.Timestamp(val_dates[0]).date()
                assumptions = make_base_assumptions(
                    assumption_set_id=f"BASE-{dov:%Y%m%d}-v1", effective_date=dov)
                write_input_workbook(book_path, policies, assumptions, source_data=source)
                source_name = file.filename
            finally:
                # The raw upload is never kept — only the validated book.
                if os.path.exists(upload_path):
                    os.remove(upload_path)

        result = run_valuation(book_path, float(form["mortality"]), float(form["lapse"]))
    except Exception as exc:
        traceback.print_exc()
        shutil.rmtree(run_dir, ignore_errors=True)
        return _render(form=form, error=str(exc))

    money = ["sum_assured", "annual_premium", "base_reserve", "stressed_reserve",
             "capital_requirement"]
    run_view = {
        "token": token,
        "in_force": result.in_force_count,
        "book_size": result.book_size,
        "valuation_date": result.valuation_date,
        "base_basis_id": result.base_basis_id,
        "stress_basis_id": result.stress_basis_id,
        "base_reserve": _money(result.base_reserve),
        "stressed_reserve": _money(result.stressed_reserve),
        "capital": _money(result.capital_requirement),
        "capital_pct": f"{result.capital_requirement / result.base_reserve:.1%}"
                       if result.base_reserve else "n/a",
        "by_cohort": _table(result.by_cohort, money,
                            total_cols=["sum_assured", "base_reserve",
                                        "stressed_reserve", "capital_requirement"]),
        "top_policies": _table(result.top_policies, money),
    }
    return _render(run=run_view, form=form,
                   message=f"Valued {result.in_force_count} in-force policies from "
                           f"{source_name}.")


@app.route("/download/<token>/<which>")
def download(token: str, which: str):
    if not TOKEN_RE.match(token) or which not in ("report", "book"):
        return _render(error="Invalid download link."), 404
    filename = "board_report.xlsx" if which == "report" else "policy_book.xlsx"
    path = os.path.join(RUNS_DIR, token, filename)
    if not os.path.isfile(path):
        return _render(error="This download has expired — run the valuation again."), 404
    return send_file(path, as_attachment=True)
