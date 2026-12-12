# DEV-05: one-time book preparation and enrollment

Outcome: PASS for offline owner-side interoperability only; DEV-05 remains HOLD. No setup was installed for the real batch, no private targets were read, and no provider was called. Historical evidence, preferred budget A and the clock window are unchanged.

## Operator boundary

`scripts/provision_g6_dev05_money.py` is deliberately separate from the research runner. Run its CLI as a module with the project and src on PYTHONPATH. It accepts public keys and detached signatures, never private keys. The approval authority and the pins must come from an independently controlled channel, not from the run directory. A preparation grant is not permission to spend.

- `check` verifies the signed preparation grant, canonical plan path and file hash, the public ten-slot order and model binding, signed funding coverage and a current time interval no longer than five hours. It does not create files or validate the rest of an execution manifest.
- `provision` uses those checks to create the native money book and policy once. Keep the printed policy SHA-256 outside the batch. A partial or already used directory must not be reset or automatically resumed.
- `request` requires the existing native run marker, an unused matching request journal, the policy pin and the independently supplied authorization-file pin. It reconstructs the full native config, including method and limits. The output is binary: have the external enrollment signer sign those exact bytes, including the domain prefix and without adding a newline.
- `install` rechecks those bindings and verifies the detached signature before exclusively writing the two receipt files. There is no command to send a model request. Reading an authorization file to check its digest is not validating the authority of its contents.

The grant is UTF-8 JSON signed over the exact bytes prefixed with `GRANT_DOMAIN` in the tool. Required fields: purpose (`prepare_money_book_only_v1`), absolute plan_path and plan_sha256, enrollment_public_key (32-byte Ed25519 in hex), not_before and expires_at (Unix seconds), input_rate and output_rate (integer nano-USD/token), slot_cap, unit_cap, batch_cap and covered_nano_usd (integer nano-USD). Any live rates must conservatively cover settlement terms; never round a fractional per-token cost down. Coverage is a signed assertion, not an API balance check. Do not use display pricing, historical budgets, or test credentials to mint a grant.

## Evidence and limits

One focused test exercised ten public slot identities, two local SDK completions each, 10 distinct native owners and 20 settled entries in one book. Synthetic terms/amounts only. A second exercised the CLI signing handoff byte for byte. Mismatch, incomplete initialization, wrong method, wrong signature, cap, role sharing and legacy refusal tests are included in the attached pytest transcript. This is not an experiment result or an end-to-end test of the production launcher.

The remaining engineering task is the launcher handoff: stage a native owner and empty journal before SDK construction, supply a separately trusted policy/key to *both* worker processes, validate the executable manifest/release, and retain independent deadline and sequential first-stop checks. The default route still denies dispatch. A real external signing authority, attested funds, settlement terms and a separately approved exact batch are not installed. Never promote transient test keys or reuse an expired window.
