# M002 private component contract and corrective qualification closure

This English contract records implemented private behavior and qualification.
It complements [ARCHITECTURE.md](ARCHITECTURE.md) and [ROADMAP.md](ROADMAP.md).
The Italian translation belongs to the separate bilingual documentation track.
The owner authorized the complete M002 milestone. This V3-M002-G4 amendment
records the confirmed G2 independent corrective review and G3 canonical
engineering requalification, preserving the earlier failed attempts and evidence.
Nothing here authorizes M003, changes a public contract, or demonstrates a
competitive advantage.

Current status: **independent corrective review PASS; canonical engineering
requalification PASS; M002 engineering acceptance PASS**. There are no unresolved
BLOCKER, MAJOR or MINOR findings. Official GitHub Actions CI, M002 publication
and merge, and permanent evidence archival remain pending. The 2068-test PASS
belongs to the historical M002-F snapshot; the definitive corrected G3 snapshot
passed 2178 tests and all seven canonical hooks. These results have separate
provenance and do not declare overall M002 publication complete.

```text
M002_F_HISTORICAL_ENGINEERING_GATE=PASS
G01_CORRECTION_GATE=PASS
G02_CORRECTION_GATE=PASS
G03_CORRECTION_GATE=PASS
M002_G2_GATE=PASS
CANONICAL_REQUALIFICATION=PASS
M002_ENGINEERING_ACCEPTANCE=PASS
OFFICIAL_GITHUB_ACTIONS_CI=PENDING
PUBLICATION_AND_MERGE=PENDING
PERMANENT_EVIDENCE_ARCHIVE=PENDING
M003_EXPERIMENTAL_PROTOCOL=NOT_RUN
COMPETITIVE_ADVANTAGE=NOT_DEMONSTRATED
```

Historical M002-F implementation baseline: branch `feat/v3-modular-components`, HEAD
`203d177a821ad6263f148a63bde4735003a69ae9`, package 0.3.0. The six existing
private balance modules and their six test modules were untracked at entry.
Their contents were snapshotted before editing; the initial focused suite
passed 977 tests. There were no applicable AGENTS.md files. Instructions read
include CONTRIBUTING.md, the public API and release/versioning contracts, the
canonical CI workflow, and the two V3 architectural documents.

## Implementation boundary

Lasagna has four transformation layers: S (Segmentation), P (Prediction),
Q (Quantization), C (Coding). The future Balance Engine is a transversal
Mediator coordinating their choices and feedback. It is not a fifth layer.
M002-F composes exactly one caller-supplied plan; it does not implement that
Mediator, an optimizer, candidate generation, fallback, or constraint relaxation.

| Private module | Implemented responsibility |
| --- | --- |
| `_balance_contracts.py` | Validated records, strategy Protocols, errors, cost and result contracts |
| `_balance_ingredients.py` | Existing V2 S/P/Q/C adapters and explicit preparation |
| `_balance_policy.py` | Deterministic configuration resolution and capability rejection |
| `_balance_specification.py` | Independent input, requested/represented plan, fidelity and size checks |
| `_balance_v2.py` | Explicit represented V2 assembly with canonical supplied payloads |
| `_balance_accounting.py` | Exact component costs, bounded wire ledger, reconciliation |
| `_balance_verification.py` | Independent artifact verification and single-plan evaluation |

Production modules do not import these private modules. No public exports,
CLI implementation, packaging, dependencies, fixtures or wire identifiers change.
Private symbols have no public stability promise. Wire version 3 remains occupied
by the existing experimental compact format; this work emits native V2 only.

## Strategy and immutable-data contracts

S proposes an ordered complete partition with inclusive indices. P fits source
parameters and predicts at segment-local indices. Q quantizes at an explicit
represented step and reconstructs by multiplication. C reversibly codes signed
int32 residuals, using one global codec per stream. The supported adapters are
fixed/adaptive segmentation, mean/linear prediction, explicit uniform steps,
and raw/varint/zero-run residual coding. An explicit plan may mix P and Q
between segments. Random walk, automatic P/C selection, and per-segment codecs
are excluded from this private composition.

Declarations name capabilities, state dependencies and state/reset scopes.
Predictors and quantization adapters are stateless; coding cursor/run state
lives inside each block call, with segment resets. No original samples, external
model, cache or encoder history are required by the supported decoder.

`RequestedPlan` and `ExplicitPlan` are deeply immutable under ordinary Python
use: frozen slotted exact record types, built-in tuples, and validated built-in
scalar values, excluding bool and mutable subclasses. Source parameters,
represented parameters, steps and residuals remain distinct. Python's explicit
`object.__setattr__` bypass is not a security boundary.

Enum-bearing declarations and evidence have frozen fields, but Python Enum
members can acquire mutable attributes. Deep immutability is not claimed for
that broader object graph. Plan graphs contain no Enum members. No qualified
plan requirement has been weakened to accommodate Enum behavior.

Runtime `isinstance(strategy, Protocol)` checks establish member presence,
not operation signatures or behavior. Substitutability additionally requires
actually invoking the declared operations and checking outputs. Wrong signatures
raise implementation errors; the evaluation boundary returns `EvaluationFailure`.
No reflective plugin registry or signature-discovery framework is introduced.

## Requested versus represented plans and numerical order

`RequestedPlan` contains sample count, exact partition, explicit predictor and
requested Q per segment, and global codec. `ExplicitPlan` retains those decisions
and adds source fitting parameters, all represented predictor fields, represented
Q and one int32 residual per sample. Structural construction alone does not
certify source correspondence, representability, fidelity or an artifact.

The implemented numerical operation order is:

1. Validate and snapshot canonical built-in sample values without normalization.
2. Fit with the existing V2 statistics helper, preserving its operation order.
3. Round all mean/slope/intercept/seed fields and requested Q through little-endian
   binary32, including inactive fields and the signs of zero.
4. Predict using those represented parameters: mean, or intercept + slope * local
   index. Subtract prediction from the canonical original value.
5. Divide the float residual by represented Q, apply Python ties-to-even `round`,
   and require signed int32, inclusive `[-2147483648, 2147483647]`.
6. Reconstruct as prediction + integer * represented Q, in that order. Check
   finite intermediates and finally check the public decoder's actual values.

Non-Q binary32 underflow to signed zero is valid. Q must remain finite and
strictly positive after representation; positive binary32 subnormals are valid.
This is the existing V2 L32 numerical path. A theoretical Q/2 bound or fitting
MSE never replaces actual maximum absolute error. Cross-runtime, cross-platform
bit identity outside the tested environments is not demonstrated.

Preparation now classifies confirmed numeric-domain failures as structured
contract rejections: binary32 packing limits, Q underflow, int32 overflow, and
the frozen statistics helper's three explicit numeric-domain diagnostics.
Only known malformed-payload parser diagnostics become wire rejections.
Unknown helper/coder ValueError messages and other implementation exceptions propagate
to the internal-failure boundary. Recognizing those exact statistics diagnostics
is a deliberate private dependency on the current frozen helper; future helper
changes require requalification.

## Policy versus Specification

Policy resolves a valid request without executing strategies, finding feasibility,
or modifying thresholds. It retains requested and effective values; only Q is
rounded to binary32. Allowlist order and collisions between distinct requested
Q values are retained. Unsupported resource enforcement, search budgets,
rounding modes and automatic strategy selection are rejected explicitly.

Specification checks input-dependent configuration, an actual requested plan,
source-to-represented metadata and residual correspondence, and final constraints.
It does not repair plans, resolve policy again, propose candidates or certify
artifacts. Requested Q permission uses the original allowlist; independent wire
Q permission uses the effective binary32 allowlist. Those are different checks.
Adaptive fitting MSE remains a proposal control, not a reconstruction certificate.

## Explicit V2 assembly and complete accounting

The assembler receives represented plan records, identified encoded residual
blocks and explicit context bytes. It checks canonical payloads, global codec
identity and ordered segment/block identities. It emits precisely those choices
without refitting, requantizing or choosing a codec. It leaves reserved fields
with their native V2 semantics and does not change the public encoder/decoder.

For K segments, J context bytes and payload lengths L_i, complete native V2 cost is:

```text
28 + J + 32*K + 16 + 12*K + sum(L_i)
= 44 + J + 44*K + sum(L_i)
```

This includes inactive predictor parameters, Q, seed, all segment records and
residual framing. Native V2 has no additional checksum, trailer, dictionary or
padding component to omit. Any actual trailing bytes are rejected by the private
inspector, even where a legacy helper is permissive.

Component cost is measured from validated actual payload bytes before complete
serialization. Observed cost comes from the actual artifact. The wire ledger
covers ordered contiguous half-open intervals from zero to `len(artifact)`,
without gaps or overlap. Reconciliation checks component identity and size,
not just the sum. Estimates never satisfy acceptance. Incorrect ledgers and
component/observed disagreements block acceptance.

## Independent verification

`verify_artifact(artifact, samples, expected_context, policy)` receives exactly:
serialized bytes, canonical original values, `ExpectedContext(dt, t0, unit)`,
and resolved constraints. It accepts no explicit plan, encoder state, prepared
residuals or reconstruction buffer. A source snapshot created from its own
arguments is not an encoder reconstruction buffer.

The verifier independently walks the actual wire with the bounded existing
private inspector, validates represented metadata and permitted choices, and
decodes/re-encodes fresh residual slices to ensure canonical complete int32
payloads. It reconciles the complete observed ledger and invokes the unchanged
public `decode_timeseries` with bytes alone. Final finite values, sample count,
metadata, maximum error and complete size are checked against the supplied
originals and resolved constraints.

| Independently established | Not inferable from the artifact |
| --- | --- |
| LSG2 magic, native V2 identifier and complete structural consumption | Original segmentation algorithm or its execution |
| Mean/linear predictor and global raw/varint/zero-run codec allowlists | Original fitting parameters or fitting provenance |
| Finite represented fields, positive Q in effective binary32 allowlist | Requested Q before binary32 conversion; rounding history |
| Complete ordered sample coverage, count/length limits and required/prohibited boundaries | Adaptive guide MSE that produced the boundaries |
| Explicit caller partition, when constrained, and compatibility with at least one permitted segmentation shape | Proof that a matching fixed/adaptive shape was produced by that algorithm |
| Canonical residual values, payload consumption and block-local wire structure | Encoder reset implementation, preferences or resource expenditure |
| Expected dt/t0/unit and finite decoded values | Unrepresented original metadata or external audit provenance |
| Actual max absolute error <= epsilon, actual complete bytes <= optional ceiling | Global feasibility, optimality or competitive advantage |

When several segmentation strategies are allowed, matching any permitted shape
is sufficient; hard partition/boundary/length/count restrictions apply regardless.
Explicit segmentation permits arbitrary structurally valid shapes. The report's
`encoder_only` field lists the limitations instead of claiming independent proof.
Extra bounded JSON members are permitted; expected context preservation covers
exactly dt/t0/unit, not arbitrary absent caller metadata.

`ArtifactVerification` returns observations and evidence without any encoder
plan. `DECODER_AUTONOMY` attests a bytes-only call to the supported decoder in the
current process. Separate-process autonomy is demonstrated by tests, not by
spawning a subprocess on each evaluation. The tests launch an isolated Python
process in a temporary working directory and send only artifact bytes on stdin;
the fixed import path supplies the existing decoder implementation. No plan,
original samples, expected metadata or private balance modules enter the child.

## One explicit evaluation and result semantics

`evaluate_explicit_plan` performs these mandatory gates in order:

1. Validate input, context and resolved policy.
2. Validate the requested plan and declared segmentation controls.
3. Prepare represented parameters and residuals; immediately reconcile sample
   count, partition, predictors, requested Q and global codec with the original
   caller request, before any represented-plan or wire checks.
4. Independently validate represented metadata/residual correspondence.
5. Prepare encoded residual payloads.
6. Measure exact complete component cost.
7. Serialize the explicit plan.
8. Independently inspect actual wire structure, metadata and canonical payloads.
9. Reconcile component costs, observed intervals and actual complete byte length.
10. Check emitted choices, all represented metadata including signed zeros, and
    wire-decoded residuals against the evaluated plan, outside the independent
    verifier. This catches serialization of another permitted decision.
11. Decode through the unchanged public V2 decoder using only artifact bytes.
12. Apply actual fidelity and complete-size constraints and return the result.

`AcceptedArtifact` is a private alias for the existing `VerifiedArtifact` result
contract. The evaluator creates it only after every gate passes. No parallel
success contract or public API is added. Direct construction of an evidence
record is a caller attestation, not cryptographic proof that verification ran.

| Result | Meaning |
| --- | --- |
| `RejectedPlan(CONFIGURATION, violations)` | Invalid input/context or unsupported/unresolved configuration; no feasibility claim |
| `RejectedPlan(PLAN, violations)` | Explicit requested choices or known numeric domain infeasible, or actual fidelity/size violation |
| `EvaluationFailure(stage, code, message)` | Unexpected implementation failure, invalid internally prepared/emitted data, or cost disagreement |
| `VerifiedArtifact` / private `AcceptedArtifact` alias | Exact plan, immutable bytes, observed complete cost, complete verification evidence |

For independent verification of caller-supplied bytes, malformed wire/payloads
are plan rejections. An internally generated malformed artifact is an evaluation
failure. Unexpected public decoder exceptions remain internal failures. Diagnostic
ordering and results are deterministic for the same inputs and implementation;
no exception traceback, timing or object address is placed into normal results.
Arbitrary externally injected exception text need not be cross-run deterministic.

## M002-B2 findings closure and integration corrections

| Finding | Reproduction / original defect | Targeted correction or disposition | Regression evidence | Closure |
| --- | --- | --- | --- | --- |
| F1 | Adding a list attribute to `StateScope.NONE` succeeds; an Enum leaf check does not establish deep immutability | Narrow the broad documentation claim; retain exact deep plan requirements and unchanged Enum contracts | `test_enum_attributes_are_outside_the_deep_plan_immutability_claim`; tests restore Enum state | CLOSED, justified disposition |
| F2 | Invalid ConstraintViolation fields raised plain ValueError instead of structured ContractError | Use ContractError with valid nested literal diagnostic, avoiding recursion | 18 field/value cases in `test_malformed_violation_uses_consistent_structured_diagnostic` | CLOSED, corrected |
| F3 | Wrong-signature operations still pass runtime Protocol isinstance checks | Document member-presence semantics and exercise calls/output checks; no reflection framework | Bad signatures for S/P/Q/C; P/Q/C evaluation returns internal failure | CLOSED, justified disposition |
| F4 | Coverage was incomplete for exact ceilings, invalid declaration text, reordered explicit data and mutable scalar/nested subclasses | Add boundary and invalid-input tests without changing old assertions | New contracts tests plus wire segment/block reorder and exact fidelity/size boundary tests | CLOSED, coverage added |

Missing constructor arguments or unexpected keyword arguments still use normal
Python TypeError. F2 standardizes malformed *field values*, rather than redefining
Python call binding. The preexisting reversed partition test is retained; new
checks also cover a reordered accepted partition and actual serialized records.

Additional confirmed integration defect: `[1e100]` metadata and `[-1e10, 1e10]`
residuals at Q=1 originally raised undifferentiated ValueError. Likewise
`[0, 1e200, -1e200]` failed during statistics with plain ValueError. Those known
numeric infeasibilities would have become internal failures during composition.
Only `_balance_ingredients.py` receives the targeted domain classification
checks described above. Regression tests also inject unknown ValueError,
TypeError and RuntimeError failures and require `EvaluationFailure`.

At the M002-F implementation checkpoint, previously qualified files changed:
`_balance_contracts.py`, `_balance_ingredients.py`, `test_balance_contracts.py`,
and `test_balance_ingredients.py`. Existing test bodies were preserved
byte-for-byte; only regression tests were appended. Policy, Specification,
assembler, accounting, and their other existing tests remained unchanged from
the entry snapshot. At that checkpoint, all 3332
tracked files matched their entry SHA-256 digests and Git HEAD. The implementation
scope was exactly four new files and these four previously qualified private
files; `.lab` and the separate documentation worktree received no modifications.
Subsequent canonical formatting and its preservation gates are recorded below;
the earlier byte-preservation statements describe the implementation checkpoint,
not the later formatted versions.

## Historical offline M002-F qualification evidence

This section preserves the original offline checkpoint, not current blockers.
The later M002-F3 evidence below supersedes its blocked qualification status.

The final focused run at that checkpoint used Python 3.12.3 and pytest 9.0.2
on Ubuntu 26.04.1.
The initial system Python was 3.14.4. This was local engineering evidence, not
canonical Ubuntu 24.04 qualification or an M003 runtime freeze.

| Evidence | Actual result |
| --- | --- |
| Initial existing balance suite | 977 passed |
| Final focused balance suite | 1206 passed, 0 skipped |
| Existing corresponding public V2 configurations | All 36 retained and byte-identical |
| Consolidated end-to-end equivalence matrix | 72 passed: 36 matching fixed + 36 matching adaptive configurations |
| Mixed P/Q | All three codecs interoperate with unchanged decoder; no artificial uniform-public equivalence claim |
| Separate-process decoder tests | 9 passed: 6 singleton P/C combinations and 3 mixed P/Q codec cases |
| Frozen V1 compatibility test | Passed; 1575 cases, 1875150 complete reference bytes |
| Dedicated CLI modules | All 19 passed with genuinely installed entry point |
| Previously failing subprocess CLI round trips | Both trend and sine/noise tests passed |
| V2 wire/format; numeric; malformed; resource limits | 22; 127; 15; 18 passed respectively |
| Public API; release versioning; residual zero-run | 12; 9; 7 passed respectively |
| Full regression attempt, continuing past collection errors | 1661 passed, 5 collection errors; BLOCKED overall |
| Ruff existing CI rule categories E4/E7/E9/F, whole repository | PASS with available Ruff 0.17.5, not pinned CI Ruff 0.6.9 |
| Available Ruff formatter, three new Python files | PASS |
| Whitespace / tracked content preservation | Checked separately against entry snapshot and Git HEAD |
| Canonical Black/pre-commit qualification | BLOCKED: Black and cached pinned hook environments unavailable offline |

The 72 equivalence cases compare complete bytes, decoded values, metadata,
complete lengths and actual partition/P/Q/C decisions. Matching public V2 calls
use `C_Q=0` and `Q_MIN=requested Q`; `C_Q=requested Q` would select other decisions.
The old 36 tests remain unchanged as additional preservation evidence.

Focused tests cover malformed artifacts and noncanonical payloads, independent
verification without preparation, represented metadata, epsilon equality and the
next representable value above it, zero tolerance, exact complete-size ceiling
and one byte over it, incorrect ledgers, same-size emitted decision corruption,
component/observed cost disagreement, internal failures, configuration rejection,
plan/input immutability, deterministic accepted/rejected results and emitted bytes.

### Historical CLI environment and full-regression limitations

No existing installed `lasagna-v2` distribution or `lasagna2` executable was
found. `pyproject.toml` declares `lasagna2 = lasagna2.cli:main`. A genuine wheel
was built from a temporary copy of the unchanged project packaging and installed
into an isolated `/tmp` venv, without network, dependencies, global installation
or workspace build products. Python 3.12 uses system-site packages for the
already available pytest/build tooling. The installed CLI/core bytes match the
workspace production files. Its real generated entry point resolved the previous
FileNotFoundError; no wrapper or fake CLI was created. Specifically,
`test_core_roundtrip.py::test_cli_roundtrip_trend` and
`test_core_roundtrip.py::test_cli_roundtrip_sine_noise` both pass.
The semantic-events CLI pipeline test passes as well.

The full-suite attempt collected five module errors. The root cause is absent
`gorillacompression==1.0.2`, an existing dev extra, with subsequent partial-import
errors in dependent harness modules:

- `test_tools_benchmark_codec.py`;
- `test_tools_benchmark_compact_wire.py`;
- `test_tools_benchmark_entropy_coding.py`;
- `test_tools_benchmark_local_model_value.py`;
- `test_tools_benchmark_predictors.py`.

They were collection failures, not silently skipped tests or product regressions.
No local package source/wheel for Gorilla was found. Other available tests were
executed using `--continue-on-collection-errors`. No collected test failed.
The command explicitly excludes
`test_tools_benchmark_codec.py::test_benchmark_trend_contains_expected_matrix`
because it invokes a real comparative benchmark; the original mission forbade
competitive benchmarks. Its enclosing module failed collection first, so pytest did not count
it as a collected deselection. There are zero pytest skips. Full-suite PASS was
not claimed at that checkpoint. The benchmark restriction then required an
explicit scope decision; subsequent owner authorization and the unrestricted
qualification result are recorded below.

Black was absent. Pre-commit 4.5.1 was installed, but no cached pinned hook
repositories/environments were available; initializing them would require forbidden
network access. The network-dependent canonical pre-commit command was therefore
not run. The available Ruff executable is invoked directly under `/snap/ruff/current/bin`
because the snap launcher attempts forbidden writes outside the workspace.
Ruff 0.17.5's broader defaults also report two preexisting findings (UP035 in the
contracts import and C408 in an old test); these are absent under the pinned-era
CI categories and were not altered outside authorized corrections.

### Historical commands and evidence location

The recorded local evidence directory was `/tmp/lasagna-m002f-dm9ykm6v`; it is ephemeral,
not a tracked deliverable. It contains the pre-edit private files, tracked
SHA-256 manifest, isolated installations, logs and targeted diffs. The Python
3.12 environment used for the final evidence is its `venv312` directory.

```bash
export PATH=/tmp/lasagna-m002f-dm9ykm6v/venv312/bin:$PATH
/tmp/lasagna-m002f-dm9ykm6v/venv312/bin/python -m pytest -q tests/test_balance_*.py
/tmp/lasagna-m002f-dm9ykm6v/venv312/bin/python -m pytest -vv \
  --continue-on-collection-errors \
  --deselect=tests/test_tools_benchmark_codec.py::test_benchmark_trend_contains_expected_matrix
/snap/ruff/current/bin/ruff check --isolated --no-cache --select E4,E7,E9,F .
/snap/ruff/current/bin/ruff format --isolated --no-cache --check \
  lasagna2/_balance_verification.py tests/test_balance_verification.py \
  tests/test_balance_v2_equivalence.py
git diff HEAD --exit-code
git diff --check
sha256sum --check /tmp/lasagna-m002f-dm9ykm6v/tracked-sha256.txt
```

The documented canonical commands remain `pytest -vv` and
`pre-commit run --all-files --show-diff-on-failure` on Ubuntu 24.04/Python 3.12.
Local passing subsets did not substitute for the required CI result. The offline
wheelhouse, Gorilla installation, cached hook provisioning and benchmark
scope-decision tasks recorded at that checkpoint are resolved by the authorized
isolated network-enabled qualification below; they are not outstanding tasks.
The commands above are historical evidence, not instructions to repeat the
restricted offline attempt.

## M002-F1/F2 and M002-F3 engineering qualification closure

The results in this section are confirmed owner-provided terminal evidence.
M002-F4 records that evidence without rerunning tests or hooks, accessing the
network, operating Docker, or inspecting the container logs. The owner authorized
the complete M002 milestone, including isolated network-enabled provisioning and
execution of the historical 200-sample benchmark regression. That authorization
resolved the earlier offline and benchmark-scope blockers; it did not authorize
an M003 experiment or establish competitive advantage.

M002-F1/F2 inspected the canonical CI requirements: Ubuntu 24.04, Python 3.12,
existing declared development extras, `pytest -vv` and
`pre-commit run --all-files --show-diff-on-failure`. Development extras and
dependency declarations remained unchanged.

### Isolated environment and source provenance

M002-F3-A used the official `ubuntu:24.04` image in the dedicated isolated
container `lasagna-v3-m002-qualification`, with image digest:

```text
sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18
```

The environment was Ubuntu 24.04.5 LTS, Python 3.12.3, Git 2.43.0 and Zstandard
CLI 1.5.5. No host installations were performed.

M002-F3-B copied and verified 3332 existing tracked files plus 16 new M002 files,
3348 source files in total. Installation used the declared `.[dev]` extras,
including gorillacompression 1.0.2, pytest 9.2.0 and pre-commit 4.7.0, with an
authentic editable installation of lasagna-v2 0.3.0. `pip check` passed.
No dependency declaration changes were required.

### Regression and canonical hooks

| Stage | Confirmed result and interpretation |
| --- | --- |
| M002-F3-C | Initial full suite: 2065 passed, 3 failed. All three failures arose from an unborn Git HEAD in the isolated qualification repository; no product correction was required. |
| M002-F3-C1 | Isolated qualification snapshot `18eb98352851e1ca0e85cd8720ee02d159fb9829` created; four targeted provenance tests passed. This snapshot is NOT a source repository commit. |
| M002-F3-C2 | Full suite: 2068 passed in 20.96 seconds, with no deselection or skip reported. The historical 200-sample benchmark regression was included with explicit owner authorization. Six canonical hooks passed; Black reformatted five new M002 files. No legacy files changed. |
| M002-F3-C3 | Exact five-file formatting scope verified; AST equivalence PASS for each file. Canonical Black 24.4.2 and Ruff 0.6.9 used. All seven canonical pre-commit hooks PASS. Post-formatting full suite: 2068 passed in 25.52 seconds. |

The five qualified formatted files were:

- `lasagna2/_balance_contracts.py`;
- `lasagna2/_balance_ingredients.py`;
- `lasagna2/_balance_specification.py`;
- `lasagna2/_balance_verification.py`;
- `tests/test_balance_contracts.py`.

The earlier M002-F evidence remains preserved: 1206 focused pytest tests passed,
1575 frozen V1 corpus cases and 1875150 frozen reference bytes preserved,
36 original and 72 additional V2 equivalence cases, four M002-B2 findings closed,
and independent decoder autonomy verified. These engineering results do not
constitute performance or commercial evidence.

### Source transfer, final identity gate and evidence custody

M002-F3-D verified the original pre-transfer baseline against the isolated
snapshot across 3348 files. Exactly the five qualified formatted files were
transferred to the source repository. Complete post-transfer SHA-256 identity
passed for all 3348 source files; all existing tracked files were preserved.
Engineering qualification PASS.

That final source identity gate preceded this M002-F4 documentation-only
amendment to `docs/v3/M002-CONTRACT.md`. The amended document's current bytes
were not covered by the earlier 3348-file SHA-256 gate. The earlier gate remains
evidence for the qualified source snapshot, not a retroactive qualification of
this documentation amendment.

The recorded evidence is in container `lasagna-v3-m002-qualification` at:

- `/qualification-evidence/pytest.log`;
- `/qualification-evidence/pytest-c2.log`;
- `/qualification-evidence/pytest-c3.log`;
- `/qualification-evidence/pre-commit-c2.log`;
- `/qualification-evidence/pre-commit-c3.log`.

These logs have not yet been permanently archived. Their locations and the
confirmed terminal results are recorded here without claiming durable archival
or independent log verification during M002-F4.

## M002-G1 corrections after independent review

The initial independent M002-G review was **FAIL**: G-01 was a BLOCKER and
G-02/G-03 were MAJOR findings. That failure and all three findings remain
historical evidence; the G2 corrective review below closes them without
retroactively changing the initial verdict. This G1 section records corrective
engineering, distinct from independent review and canonical requalification.
All three findings were reproduced before edits
on Python 3.12.3, using the existing environment with no installation or dependency
change. Entry branch/HEAD was `feat/v3-modular-components` /
`203d177a821ad6263f148a63bde4735003a69ae9`. SHA-256 manifests cover all 3332
tracked files, all sixteen M002 additions and the existing `.lab` files. Copies
of all sixteen additions were retained before correction in temporary evidence.

| Finding | Pre-fix evidence | Correction and regression evidence |
| --- | --- | --- |
| G-01, blocker | Ordinary execution accepted `[2**53 + 1]`, epsilon=0, mean/Q=1: decoded `float(2**53)`, reported error 0, exact error 1. It also accepted `[-2**-149, 1.0]`, epsilon=0.5, mean/Q=1: decoded `(0.5, 0.5)`, reported error 0.5, exact error `0.5 + 2**-149`. Both evaluator and independent verifier accepted both cases for raw, varint and zero-run. | Exact rational subtraction/comparison in Specification and exact post-decoding measurement. Both original examples now reject at both boundaries for all three codecs. 73 new G-01 pytest cases cover exact equality, strictly above/below epsilon, zero/positive epsilon, mixed originals, large integers, signed zeros, subnormals, finite extremes and diagnostic overflow. Independently assembled outside-bound artifacts reject; eligible boundaries remain accepted. |
| G-02, major | Injected mean prediction `()` for two samples, or quantization `(True, True)`, returned `RejectedPlan(PLAN, ...)`. These are injected ingredient faults, not ordinary numerical-domain examples. | Only a private `NumericInfeasibility` subtype raised at known numeric checks is caught as a preparation rejection. Other ingredient contract failures reach `EvaluationFailure`. Revalidate source/payload records, declarations and reset results; check represented-metadata, prediction and reconstruction postconditions. 30 new evaluator-boundary cases cover the original faults, invalid counts/containers/scalars/records/state, invalid metadata conversion and postconditions, S partition and C payload/decode failures. Existing configuration, numeric infeasibility and actual fidelity rejection tests remain intact. |
| G-03, major | Injected preparation substituted an otherwise permitted S, P, requested Q or global C decision. All four substitutions yielded `VerifiedArtifact`; wire-to-prepared correspondence could not detect replacement of the caller request. | Immediately compare prepared `RequestedPlan` with the original caller request; substitution yields `EvaluationFailure(request_integrity, ...)` before represented-plan validation. Seven new cases exercise S/P/Q/C, sample count, a requested-Q binary32 collision, and an unchanged-request control. All existing emitted-decision verification remains. |

### Exact fidelity and diagnostic representation

Canonical built-in int/float originals are snapshotted without conversion.
For each finite original x, actual reconstructed value y and resolved epsilon e,
the acceptance predicate is exactly `max(abs(Fraction(x) - Fraction(y))) <=
Fraction(e)`. Fraction consumes the represented integer/binary float values,
not decimal strings. Large integers are never first converted to float for this
predicate. There is no tolerance, favorable subtraction rounding, threshold
enlargement or change to frozen V1/V2 arithmetic. Signed zeros have exact error
zero; wire-metadata signed-zero correspondence remains separately enforced.

The existing `ArtifactVerification.max_abs_error: float` schema is retained.
Its value is the **least binary64 upper bound** on the exact maximum error,
or positive infinity when no finite binary64 upper bound exists. Exact
representable boundaries remain unchanged; an inexact conversion is rounded
upward using `nextafter` on the diagnostic alone. Epsilon is never adjusted.
The exact acceptance predicate is evaluated before and independently of this
diagnostic. For an integer epsilon not exactly representable in binary64, an
eligible exact-boundary result can have a diagnostic greater than epsilon;
near the binary64 ceiling it can even have an infinite diagnostic. Tests cover
both cases. Consumers must not reinterpret this upper bound as the predicate.
Rejection messages state the exact rational maximum rather than a favorable
rounded error. The legacy `nonfinite` error diagnostic for overflowing
outside-bound differences remains; it cannot reject an otherwise eligible
exact comparison. Existing invalid/nonfinite input and reconstruction rejection
semantics are retained.

### Ingredient failure and request-integrity boundaries

`NumericInfeasibility` is a private ContractError subtype, not a result-schema
change or an error framework. Its qualified sites are binary32 representation
limits/Q underflow, residual-ratio nonfiniteness/int32 limits, and the same three
exact frozen statistics diagnostics documented above. An arbitrary ContractError,
even one carrying a familiar numerical code, is not ordinary infeasibility.
An invalid prediction that triggers a ratio-domain diagnostic remains an internal
failure; metadata conversion is checked before downstream numerical preflight.
No broad exception-message heuristics were added. S output checks are exercised
through the existing `propose_spans` composition boundary; explicit evaluation
does not start a segmentation proposal algorithm.

Prepared-request equality compares sample count, the ordered complete partition,
predictor and original requested Q per segment, and global codec. It does not
replace requested Q with represented Q: distinct requests colliding in binary32
are still distinguished. This gate supplements represented-plan and final
wire-to-plan checks; the independent artifact verifier continues to receive no
encoder plan and makes no claim to recover an unrepresented original request.

### Local verification and evidence custody

| Check on corrected code | Result |
| --- | --- |
| Focused suite before edits | 1206 passed |
| Focused suite after corrections | 1316 passed, zero failures, skips or deselections; all 1206 original cases retained plus 110 new regressions |
| Independent integer-ratio oracle probes | 2023 Specification comparisons, 2023 diagnostic upper-bound checks and 1785 independently assembled artifact verifications passed |
| Exact original reproducer after correction | All six ordinary G-01 cases reject at evaluation and verification; both G-02 faults and all four G-03 substitutions return EvaluationFailure |
| Frozen V1 compatibility | 1 pytest test passed, covering 1575 cases and 1875150 byte-identical complete reference bytes |
| Available Ruff 0.17.5, E4/E7/E9/F, five changed Python files | PASS; not canonical Ruff/hook qualification |
| Legacy/addition preservation | 3332 tracked files remain byte-identical; the same sixteen M002 additions remain; only the six correction files listed below change; no `.lab` byte changes |

The corrected Python files are `_balance_ingredients.py`,
`_balance_specification.py`, `_balance_verification.py`,
`test_balance_specification.py` and `test_balance_verification.py`; this contract
is the sixth changed addition. At the G1 checkpoint, all original test files
retained their complete pre-edit bytes as prefixes; new regression bodies were
appended. Later G3 formatting is recorded separately below. No public API,
productive module, optimizer, Mediator, wire format or M003 implementation changes.

Temporary evidence is `/tmp/lasagna-m002g1-rlgy3t79`: `before/`,
`tracked-sha256.json`, `m002-sha256.json`, `lab-sha256.json`,
`pre-fix-reproduction.log`, `post-fix-reproduction.log`, `reproduce.py`,
`focused-final.log`, `focused.xml`, `frozen-v1.log`, `oracle-probes.py`,
`oracle-probes.log`, `ruff-check.log`, `changes.diff`, `integrity.log` and
`final-integrity.json`. This location is ephemeral, not a new repository
deliverable or a durable archive. Tests use the already available
`/tmp/lasagna-m002f-dm9ykm6v/venv312/bin/python` (Python 3.12.3, pytest 9.0.2).

```bash
PYTHONDONTWRITEBYTECODE=1 /tmp/lasagna-m002f-dm9ykm6v/venv312/bin/python \
  -m pytest -vv -p no:cacheprovider \
  --junitxml=/tmp/lasagna-m002g1-rlgy3t79/focused.xml tests/test_balance_*.py
PYTHONDONTWRITEBYTECODE=1 /tmp/lasagna-m002f-dm9ykm6v/venv312/bin/python \
  -m pytest -vv -p no:cacheprovider tests/test_v1_frozen_compatibility.py
```

At the G1 checkpoint, the historical **2068 passed** qualification did **not**
qualify the corrected snapshot. Canonical full regression and pinned hooks,
along with independent re-review, were still pending; G1 local passing results
did not close M002-G. Black was unavailable locally, and no alternate formatter
result was claimed as canonical qualification. No network, installations, Git
mutations, Docker operations, cleanup, competitive experiments or M003 execution
occurred during G1. These pending G1 statuses are historical and are superseded
by the confirmed G2 and G3 results below.

## M002-G2 independent corrective review closure

The owner confirmed the independent corrective review: **G01_CORRECTION_GATE=PASS,
G02_CORRECTION_GATE=PASS, G03_CORRECTION_GATE=PASS and M002_G2_GATE=PASS**.
No unresolved BLOCKER, MAJOR or MINOR findings remain. The independent reviewer
reproduced the evidence summarized here; this G4 documentation amendment records
the supplied review results without rerunning the review or independently
inspecting its logs.

The reviewed pre-formatting SHA-256 manifest of exactly 16 M002 additions was:

```text
3166e8805c211630a5357e6c2e3297d7d20bd335118efe09775751608c9ecc85
```

### Independent numerical and error-semantics evidence

| Independent G2 check | Confirmed result |
| --- | --- |
| Specification comparisons | 25392 |
| Conservative diagnostic checks | 2123 |
| Independently assembled artifact checks | 11646 |
| Evaluator/oracle comparisons | 2016: 1305 expected acceptances and 711 expected rejections; no observed false acceptance or false rejection |
| Independently injected faults | 64 |
| Legitimate numeric rejections | 18 |
| Input/configuration/request/fidelity rejections | 12 |
| Payload probes | 516: 473 structured rejections and 43 valid verifications |

The independent numerical oracle used exact integer-ratio cross multiplication,
rather than the implementation's Fraction predicate. This independently checks
the exact acceptance decision; it does not substitute the conservative binary64
diagnostic for that predicate. The 2123 diagnostic checks concern the upper-bound
representation described in G1, separately from exact eligibility. The G1 local
oracle counts remain their own historical evidence and are not the G2 counts.

Request-integrity probes confirmed that S/P/Q/C and sample-count substitutions
are internal `EvaluationFailure` results. Distinct requested Q values with
identical binary32 representations were also detected. After detection of a
substituted request there were zero subsequent plan-validation or assembly calls.

### Focused-suite result and decoder autonomy

The independent focused pytest invocation reported **1307 passed, 9 setup
errors**. The nine errors arose from unavailable writable temporary directories
in the read-only sandbox. All nine corresponding decoder autonomy test bodies
passed separately with adapted temporary-directory use. This is not an integral
1316-test pytest PASS, and the original setup errors remain part of the record.

The distinct G1 implementation qualification remains **1316 focused tests
passed**, comprising all 1206 original cases and 110 new regression tests.
Frozen V1 evidence remains 1575 cases and 1875150 preserved reference bytes.
These engineering counts do not measure performance or competitive advantage.

### Nonblocking observations retained

| Observation | Disposition and limits |
| --- | --- |
| O-01 | Repeated exact rational calculations for diagnostics are a potential future optimization. This is a static observation, with no measured M003 resource noncompliance. It does not weaken the exact predicate or justify threshold changes. |
| O-02 | The private dependency on exact legacy statistics/parser diagnostics remains documented. Changes to those diagnostics require requalification; no public exception-message stability promise is introduced. |

Neither observation is an unresolved review finding blocking G2 acceptance.
Neither is an M003 measurement or authorization to begin future work.

## M002-G3 canonical corrective requalification closure

The following results are confirmed **owner-provided qualification evidence**,
distinct from the independently reproduced G2 review evidence. G4 records them
without rerunning tests or hooks, inspecting container logs, accessing the
network, installing packages, operating Docker or mutating Git. The canonical
environment remains the existing isolated Ubuntu 24.04/Python 3.12.3 container
`lasagna-v3-m002-qualification` described in the M002-F qualification history.

| Stage | Confirmed result and interpretation |
| --- | --- |
| G3-A | Verified the exact G2 manifest and transferred the 16 M002 additions into the existing isolated container. Complete integrity of 3348 source files confirmed. Isolated qualification commit: `7c901b5b512069a74eda993574b8a7fff40e59cf`. This is NOT a source repository commit. |
| G3-B | Six of seven canonical hooks passed initially. Black 24.4.2 reformatted exactly the three files listed below. The hook gate stopped progression, so regression was not executed in this attempt. This attempt is preserved rather than rewritten as a PASS. |
| G3-C | Exact three-file formatting scope verified; AST equivalence PASS before and after qualification. All seven canonical pre-commit hooks PASS. Full canonical `pytest -vv`: 2178 passed in 21.51 seconds, with no failures, skips or deselections reported. Historical frozen V1 corpus test PASS. |
| G3-D | Original G2 reviewed manifest verified again. Exactly three qualified formatted files transferred back to the original repository. Complete SHA-256 source identity: 3348/3348 files. All 3332 existing tracked files unchanged; exactly 16 M002 additions remain. Canonical engineering requalification PASS. |

The exact G3 formatting and return-transfer scope was:

- `lasagna2/_balance_ingredients.py`;
- `tests/test_balance_specification.py`;
- `tests/test_balance_verification.py`.

The G2 manifest identifies the reviewed pre-formatting additions. G3 verified
that manifest, bounded the formatting changes to these three files and confirmed
AST equivalence; the historical manifest is not presented as a digest of the
later formatted bytes.

### Source identity timing and evidence custody

The G3-D complete source identity gate **preceded this G4 documentation-only
amendment** to `docs/v3/M002-CONTRACT.md`. The amended document's current bytes
were not covered by that earlier 3348/3348-file gate. The gate qualifies the
transferred source snapshot, not this subsequent documentation amendment.
The earlier M002-F4 identity caveat likewise remains historical evidence for
its own snapshot.

New qualification logs are recorded in `lasagna-v3-m002-qualification` at:

- `/qualification-evidence/pre-commit-g3.log` (initial G3-B hook attempt);
- `/qualification-evidence/pre-commit-g3c.log` (definitive G3-C hook PASS);
- `/qualification-evidence/pytest-g3c.log` (definitive G3-C regression PASS).

The earlier M002-F logs listed above, G1 temporary evidence at
`/tmp/lasagna-m002g1-rlgy3t79`, and earlier F temporary evidence at
`/tmp/lasagna-m002f-dm9ykm6v` remain separate provenance locations. Permanent
evidence archival is still pending. Recorded paths and confirmed results do not
constitute durable archival or independent log verification by G4.

## Status and remaining limitations

**Implemented:** private S/P/Q/C contracts/adapters, Policy and Specification,
explicit native V2 assembly, exact components and complete observed ledger,
independent artifact verification and one explicit-plan evaluation.

**Historical evidence preserved:** original M002-F canonical qualification with
2068 tests, initial M002-G review FAIL with all three findings, G1 corrective
engineering, G2's nine setup errors and separate autonomy checks, and G3-B's
formatting gate attempt without regression execution. Later passes do not erase
those results.

**Independent corrective review PASS:** G-01/G-02/G-03 are closed by G2;
no unresolved BLOCKER, MAJOR or MINOR findings remain. O-01/O-02 remain
nonblocking observations with the limits stated above.

**Canonical engineering requalification PASS; M002 engineering acceptance PASS:**
G3 establishes the corrected snapshot's definitive full regression and canonical
hook results. The historical M002-F qualification and local G1 regressions do
not substitute for this corrected-snapshot qualification. None of these results
is an M003 run or a performance measurement.

**Not yet implemented:** transversal Balance Engine, candidate search/frontier,
optimization, automatic resource enforcement, M003 corpus/protocol execution,
new wire representation or public API integration.

**Official CI pending:** official GitHub Actions `CI / Lint & Test` has not yet
executed for the M002 publication. Canonical-environment and hook PASS does not
substitute for the required successful CI result on the publication commit.
M002 publication and merge remain pending; overall publication is not complete.
Permanent evidence archival also remains pending.

**Not yet demonstrated:** cross-platform bit identity, search effectiveness,
resource-budget enforcement, global optimality, competitive superiority or
commercial readiness. No performance result is invented here.

G01/G02/G03 corrections, independent re-review and G3 canonical requalification
are resolved and are no longer current blockers. M002-H is ready for subsequent
publication/CI and evidence-custody work; this readiness is not an authorization
to commit, push, merge or publish in G4. The M003 experimental protocol is
**NOT_RUN** and M003 is not authorized by this amendment. It requires its own
authorization and prerequisite freezes under the unchanged architecture and
roadmap, regardless of M002 engineering acceptance. Competitive advantage remains
**NOT_DEMONSTRATED**.

```text
M002_F_HISTORICAL_ENGINEERING_GATE=PASS
M002_G_INITIAL_REVIEW=FAIL
M002_G1_GATE=LOCAL_IMPLEMENTATION_PASS
G01_CORRECTION_GATE=PASS
G02_CORRECTION_GATE=PASS
G03_CORRECTION_GATE=PASS
M002_G2_GATE=PASS
INDEPENDENT_RE_REVIEW=PASS
CANONICAL_REQUALIFICATION=PASS
M002_G=PASS
M002_ENGINEERING_ACCEPTANCE=PASS
OFFICIAL_GITHUB_ACTIONS_CI=PENDING
PUBLICATION_AND_MERGE=PENDING
PERMANENT_EVIDENCE_ARCHIVE=PENDING
DOCUMENTARY_GATE=PASS
M002_H_READINESS=READY_FOR_PUBLICATION_CI_AND_EVIDENCE_CUSTODY_WORK
M003_EXPERIMENTAL_PROTOCOL=NOT_RUN
M003_AUTHORIZATION=NOT_GRANTED_BY_G4
COMPETITIVE_ADVANTAGE=NOT_DEMONSTRATED
```
