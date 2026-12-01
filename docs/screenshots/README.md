# Screenshots: sources and licenses

| Files | What they show | Source data | License of the data shown |
|---|---|---|---|
| `01_summary.jpg`, `02_cycle_label1.jpg`, `03_scatter_gather_label1.jpg`, `04_edge_budget_omissions.jpg` | HTML report of `fni demo` | **FNI synthetic sample** (`data/synthetic/`), generated for this project; no IBM data | Project's [MIT License](../../LICENSE) |
| `explorer_01_overview.jpg` | Explorer overview: aggregate results only (counts, average precision, thresholds) | Aggregate results computed from IBM AML-Data HI-Small | Results of computational use (CDLA-Sharing-1.0 §3.5 places no obligations on Results) |
| `explorer_02_alerts.jpg` … `explorer_06_case_label_revealed.jpg` | Explorer alerts and case pages | **Records of IBM AML-Data HI-Small** (synthetic transactions: account identifiers, amounts, timestamps; `explorer_06` also shows a simulator label) | **CDLA-Sharing-1.0** |

## IBM AML-Data records in `explorer_02` to `explorer_06`

* **Data provider and source:** IBM, [IBM/AML-Data](https://github.com/IBM/AML-Data) (the repository's code is
  Apache-2.0; its README states that the data is released under CDLA-Sharing-1.0). Dataset hosted on Kaggle:
  `ealtman2019/ibm-transactions-for-anti-money-laundering-aml`. The data is synthetic, produced by IBM's
  multi-agent simulator (Altman et al., arXiv 2306.16424).
* **License:** Community Data License Agreement – Sharing, Version 1.0, unmodified:
  <https://cdla.dev/sharing-1-0/>. The records shown here are made available under that agreement, without
  additional restrictions. The agreement's disclaimer of warranties (§6) applies.
* **Changes (CDLA-Sharing-1.0 §3.1(b)):** the records are shown as the FNI explorer displays them, not as the raw
  CSV: bank and account columns are joined as `bank:account`, timestamps are written as `YYYY-MM-DD HH:MM`,
  and the records are accompanied by this project's model scores, decisions and per-currency totals.
* Each of these images carries a caption band with the source and license, so that a copy of the image taken on
  its own still identifies them.

This is a description of how the project tries to meet the agreement's conditions, not legal advice.
