# ASSET-P1-D1-002 — DEV source preparation, operational design (disabled)

Increment 10, 2026-12-25. No market data accessed. No new GitHub Actions workflow,
dispatch, credentials, production storage or keys. This is NOT an execution freeze.
Previous frozen eligibility metadata: Suite
03-componentes/24-asset/experimental/P1/P1_D1_002_SOURCE_ELIGIBILITY.json
(SHA256 fd04e9067ad55e94a8b787b6c0443b4bd68ac71701b826252a2829dd0cfed4ad).
No new HEAD checks. Copy the exact bytes into a temporary local file or pass
D1002_ELIGIBILITY_PATH; do not regenerate. Python 3 + cryptography (tested 50.0.0;
lock production dependency versions before activation). No real key generated.

## Rehearsal contract
- DEV only 124 asset-month pairs, checksum then ZIP (248 simulated calls);
  strict Binance Spot 1h monthly URL whitelist, no arbitrary URL, no redirect,
  bounded content length and stream, checksum/ZIP/CSV validation. 20 MiB compressed
  and uncompressed archive cap, 4 KiB checksum cap are conservative test
  engineering limits, not experimental criteria; oversized content stops and
  requires investigation. Source timestamps for DEV are ms. No VAL/HOLDOUT access.
- Ed25519 signed grant binds phase, source plan digest, eligibility, code identity,
  audience, run identity, expected authority head, validity window (max 1 h).
  Test authority uses SQLite atomic claim, one run, separate directory, signed
  terminal receipt. Claim precedes first request; invalid grant causes zero calls.
  Replayed and concurrent grants rejected, failure leaves CLAIMED and .pending,
  no auto-retry. Crash between signed completion and final rename fails closed.
  Persistent DB is a stand-in, NOT an independent service or rollback-proof
  authority. Fixed private key in cross-repo probe is test-only. Test code digest
  is a placeholder; deployment must compute and pin actual source digest.
- POSIX owner-only 0700 directories, exclusive 0600 files, no-follow writes,
  fsync and final same-filesystem rename. Same user can access both directories in
  the rehearsal: NOT independent OS principals or a durable production store.
  No formal enabled entry. Transport module checks whitelist and bounded response
  stream with fake response; does not call opener/network.
- Consumer in Suite independently recomputes plan, verifies signed manifest,
  trusted terminal head and all 124 pairs' byte integrity before accepting source
  rehearsal; rejects extra files, changed bodies/manifests, key/head/code mismatch.
  Source preparation does not adjudicate gaps, derive formal packets, or compute
  D1 outputs. Previous increment's derivation remains offline tested.

## Deployment decision required before any body acquisition
Recommended: private persistent runner/storage with phase-specific access and a
separate approval authority (separate identity/service), not public repository
or its public Actions artifacts. One DEV-specific write/read identity, no access
to future phase storage. User must confirm available private infrastructure;
no assumption that current scratch environment persists or grants isolation.
Alternative: privately hosted runner/isolated restricted storage with equivalent
controls. Avoid introducing new infrastructure if suitable private facilities
already exist. A public code repo remains source-only; no prices or keys committed.

Operational sequence (must remain disabled until provisioned):
1. Provision durable phase-private storage, distinct approval authority, secure
   key handling and independently protected monotonic head; backups, recovery
   and access-denial checks. Record public key fingerprint, code+dependency digest
   and exact phase plan. Verify permission denial from VAL/HOLDOUT identities.
2. Implement actual isolated authority service + HTTPS opener with default TLS
   trust, no redirects, explicit proxy policy, bounded per-request timeout and
   total deadline; stream and cap both payloads; no arbitrary URL or fallback
   venue. Test offline, then authorize DEV real acquisition explicitly; no
   implicit authorization from implementation approval.
3. Authority issues signed DEV grant, claim atomically, execute allowlisted
   GETs and verify source checksum, persist private staging, complete signed
   receipt and validate independently with externally provided head. On failure
   quarantine, never overwrite or repeat automatically; explicit adjudication
   and new authorized run if necessary. Do not treat authenticity of a checksum
   fetched from the same source as an independent signature by Binance.
4. Only with verified receipt, prepare DEV 16 asset-segment native inputs and
   32 analytical cells (4h/1d), exact frozen score/prefix windows, gap audit and
   adjudication, no model outputs. Publish only permitted metadata and immutable
   identifiers, no historical price bodies. Execution Freeze and formal DEV
   require their separate approvals; VAL/HOLDOUT remain blocked.

## Offline evidence
Data Feed: D1002_ELIGIBILITY_PATH=/absolute/path/to/frozen.json python -m unittest discover -s . -v
15 PASS (5 previous, 8 preparation, 2 transport). Synthetic complete request
scope only; fixtures include one row per ZIP, not complete real datasets.
Suite cross-repo: PYTHONPATH=<suite code/engine>:<legacy>:<suite code>:<this directory>
python <suite code>/prep_cross_repo_probe.py /absolute/path/to/frozen.json.
Expected 124 archives, 248 simulated calls, 6 consumer adversarial checks;
identical manifest SHA256 d38a0626994f4724b4662330f810efb043881e4267015732ce2cc1943c5106ff
and receipt head 90e305fc33feee274824e96fd31d45f324f52ea2b2ced15eb4fce43b71982c9c.
