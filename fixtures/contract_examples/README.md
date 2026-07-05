# Contract example payloads

Verbatim copies of the JSON examples embedded in
`docs/hazmat-validation-api-contract-v1.md`, extracted to files so they can be
exercised as executable tests (`tests/test_contract_roundtrip.py`, the M0 DoD).

**One sanctioned edit:** the response/error examples in the contract doc use the
field name `hmtEdition`; per reference-data-schema §11.2 and DECISIONS **D-0004**
the canonical response field is `hmrEdition`. These fixtures use `hmrEdition`.
The contract-doc examples predate that rename; everything else is byte-faithful.

Files:
- `validate_request.json` — contract §3.1
- `validate_response_200.json` — contract §3.3
- `validate_error_400.json` — contract §3.4
- `threshold_finding.json` — contract §3.3 (LQ_INNER_QUANTITY_EXCEEDED finding)
- `classify_request.json` — contract §4.1
- `classify_response_200.json` — contract §4.2
