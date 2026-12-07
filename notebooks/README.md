# Cleaning walkthrough notebook

Open `cleaning-walkthrough.ipynb` in VS Code with Jupyter support or JupyterLab. Select your Python kernel and Run All from top to bottom. Saved checked outputs are included, so you can review the process without rerunning it.

Install notebook dependencies in your chosen environment:

```sh
python3 -m pip install -r notebooks/requirements.txt
```

For a browser interface, additionally install JupyterLab and run `jupyter lab` from the project root. Do not install packages inside the notebook during the presentation.

The notebook locates the project from its working directory or `NYC_PROJECT_DIR`. It needs the real raw files, existing clean exports and production pipeline in the same project. The code ZIP excludes raw data, so restore the recorded inputs before executing an extracted copy.

## Presentation path

1. Setup and fingerprints: explain preserved original versions.
2. Raw structure: compare detailed and summary CSV headers.
3. Production functions and examples: explain currency parsing, missing and zero prices, invalid minimum stays and absent bedrooms.
4. Full September check and quality report: all 29,918 shared-field transformations match the saved clean output; eleven-release totals reconcile to 381,451 rows.
5. Geography and StreetEasy: fragments combine into 230 identities; monthly rent/inventory columns become long records.
6. CSV staging and validator: inspect actual exported columns and checks.
7. Optional PostgreSQL check: change CHECK_LIVE_DATABASE to True only if you want online verification, or switch to pgAdmin and queries.sql.

Raw inputs and clean exports are never rewritten. The full cleaner is not rerun and the database is not loaded. The notebook imports and applies existing normalization functions to the real records, asserts agreement with saved output and runs the read-only export validator. PostgreSQL verification is optional and off by default; no credentials appear in saved outputs.

All 13 code cells were executed successfully against the project files when this notebook was prepared. This is not a new full pipeline run or proof of live database values when the optional check is disabled.
