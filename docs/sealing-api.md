# Sealing: requests of the marketplace

FlaconVault seals a bottle on the marketplace, which knows the people. The pass lives here, in the verifier, which knows the bottles and the seals. This is how the two talk. No blockchain and no wallet is involved.

The marketplace calls, the verifier answers. Always `POST`, always JSON, always signed. A browser never calls these routes.

## Signature

| Header | Content |
|---|---|
| `X-FV-Key` | number of the key, 1 to 99 |
| `X-FV-Time` | seconds since 1970 |
| `X-FV-Request` | a new UUID in lower case for every request, also for a repeat |
| `X-FV-Signature` | Ed25519 signature, base64url without `=` |

The signed text is UTF-8, joined by line breaks (`\n`), with nothing after the last line:

```
FVREQ1
<origin of the verifier (FV_VERIFIER_HOST), e.g. https://verify.flaconvault.com>
POST
<path, e.g. /api/sealing/start>
<number of the key>
<time>
<request id>
<sha256 of the raw body, lower-case hex>
```

`apps/verify/tests/data/market-request.json` holds one request with its text and its signature. The marketplace's tests use the same file.

A request may be at most 60 seconds old and at most 10 seconds ahead of the verifier's clock. Its id is used up as soon as the signature is right, whatever becomes of the request.

| Status | `detail` | Meaning |
|---|---|---|
| 503 | `sealing_off` | the verifier has no key of the marketplace (`FV_MARKET_KEYS` is empty) |
| 401 | `signature_invalid` | wrong signature, unknown key, or a header is missing. Counts against the sender's address (`FV_RATE_LIMIT_PER_MIN`) |
| 401 | `request_expired` | too old, or too far ahead |
| 409 | `request_used` | the request id was seen before |
| 429 | `rate_limited` | more than 120 signed requests a minute with this key, or too many wrong ones from this address (`Retry-After`) |

## Keys

The marketplace holds the private key, the verifier only the public one: `FV_MARKET_KEYS=1:<64 hex characters>`. Two may be set at the same time (`1:…,2:…`), so a key can be changed without a gap: add the new one here, switch the marketplace to it, take the old one out. The verifier refuses to start with a broken list, or with one of its own keys in it.
