# Crypto Pro Data Feed Roadmap

**Project:** Crypto Pro Data Feed  
**Document:** Roadmap  
**Version:** 1.1.0  
**Status:** Stable  
**Owner:** Rogerio Raposo  
**Language:** English  
**Last Updated:** 2026-12-30  
**Documentation Standard:** [DOCUMENTATION_STANDARD.md](DOCUMENTATION_STANDARD.md)

---

# Vision

The Crypto Pro Data Feed aims to become the standardized market data layer for the Crypto Pro Suite.

# Version 1.0.0 — Foundation

Current baseline includes Binance Spot, BTCUSDT, snapshot publication, status reporting, the public JSON contract, GitHub Actions execution, structured `src/`, `data/`, and `docs/` directories, and governed engineering documentation.

# Version 1.1 — Configurability

Planned capabilities include multiple trading pairs, configurable symbols, and improved validation.

# Version 1.2 — Resilience

Planned capabilities include multiple exchanges, exchange failover, and health monitoring.

# Version 1.3 — Market Context

Planned capabilities include stablecoin metrics, BTC dominance, and market breadth.

# Version 2.0 — Extended Market Data

Planned capabilities include funding rates, open interest, on-chain metrics, and extended market statistics.

# Cross-cutting Backlog — Historical OHLCV Quality Review (DF-QA-001)

**Status:** Open — owner-approved for subsequent review; release allocation and implementation deferred.

Evidence: Crypto Pro Suite Asset PRO, ASSET-P1-D1-002, CP81, 2026-12-30. A checksum-verified Binance Spot BTCUSDT 1h archive for December 2020 contained 740 rows; one candle had an impossible close timestamp (2020-12-21 13:47:20.521 UTC preceding its 14:00:00 UTC open). The producer and independent verifier rejected the archive. The owner approved a narrow Asset-side quarantine policy; its adaptation to the Data Feed is not yet specified. See the [CP81 evidence](https://github.com/rogerio-raposo/CRYPTO-PRO-SUITE/blob/d64e25c224f2ed2ace4b9b7625c8b214f05a25b6/archive/handoffs/asset/CPS_Asset_PRO_Continuidade_Metodologica_2026-12-30_CP81.md) and [diagnostic run](https://github.com/rogerio-raposo/CRYPTO-PRO-SUITE/actions/runs/52678225670).

Review the historical acquisition and quality-control contract before allocating a release:

- Preserve provider bytes, checksums, provenance, timestamp units and dataset versions; detect corrupt, incomplete or revised archives rather than treating availability as integrity.
- Define strict validation of time bounds, open/close ordering, candle alignment, duplicates, gaps, OHLCV consistency and source schema. Distinguish fatal integrity faults from recoverable, explicitly quarantined invalid rows.
- Specify explicit reason codes, row identifiers, counts, hashes and traceability; never silently correct, interpolate or discard invalid prices.
- Preserve gap semantics when aggregating native intervals; prevent incomplete derived candles from entering analytical streams without an explicit policy.
- Define independent verification, deterministic fixtures and regression tests, quality observability and consumer-facing status/provenance. Assess provider corrections, source revisions and fallback without silent data mixing or look-ahead.

Acceptance for closing this backlog item: a reviewed design and explicit release decision, reproducible tests (including the observed timestamp anomaly using artificial prices), producer/verifier agreement, demonstrated provenance and gap propagation, and consumer contract/compatibility review. This is a roadmap requirement, not a new release, change to the stable snapshot contract, or authorization to acquire other historical phases.

# Long-Term Vision

Serve as a trusted standardized data provider for analytical modules within the Crypto Pro Suite while keeping acquisition concerns separate from interpretation.

# Guiding Principle

> Stable foundations enable sustainable innovation.

---

# Document History

| Version | Date | Description |
|---------|------------|-------------|
| 1.0.0 | 2026-07-18 | First stable baseline. |
| 1.0.0 | 2026-09-15 | Aligned current baseline with the reorganized repository. |
| 1.1.0 | 2026-12-30 | Registered DF-QA-001, owner-approved deferred historical OHLCV quality review; roadmap document only. |

---

**End of Document**
