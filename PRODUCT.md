# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Mauro's portfolio visitors, including recruiters and technical reviewers. They should be able to try a meaningful
example before installing the project. The full local explorer supports deeper investigation.

## Product Purpose

Fraud Network Investigator joins chronological machine-learning evaluation with traceable transaction-network
context. The static browser demo demonstrates investigation on the project's own synthetic sample.

## Capabilities and Constraints

The public demo has three authored cases, each with two precomputed graph views. It includes earlier transfers,
a timeline, per-currency totals, CSV traceability, HTML/JSON reports and an explicit retrospective label reveal.
It uses no model or IBM records. The IBM benchmark is separate and has frozen results; visual work must not
change its data, models, thresholds, evaluation, or artifact bindings. The static site calls no external service.

## Brand Commitments

The project name is Fraud Network Investigator. Mauro requested a distinctive frontend that feels less like an
AI-generated template, using the available design guidance and the craft developed on his family website.
On 2026-12-02 Mauro chose the "Security Print" direction for the browser demo in a design decision round. The
built result was approved and published on 2026-12-03. See `docs/STATIC_PREVIEW.md` for the deployment and live verification.

## Evidence on Hand

`src/fni/explorer/static_preview.py` generates the demo from the existing investigation API and graph builder.
`reports/benchmark-v1/summary.json` holds the separate benchmark evidence. `docs/STATIC_PREVIEW.md` records prior
public deployments. Data provenance and licenses must remain visible and traceable.

## Product Principles

- Let visitors examine the actual artifact early.
- Keep model decisions, observed context and retrospective labels distinct.
- Preserve every transaction, history limit and source-file reference through presentation changes.
- Use plain English and working, keyboard-accessible controls.
