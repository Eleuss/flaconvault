# Sealing: requests of the marketplace

FlaconVault seals a bottle on the marketplace, which knows the people. The pass lives here, in the verifier, which knows the bottles and the seals. This is how the two talk. No blockchain and no wallet is involved.

The marketplace calls, the verifier answers. Always `POST`, always JSON, always signed. A browser never calls these routes.

## How a bottle is sealed

A signed request alone makes no pass. It also takes two taps of the new seal.

1. The person puts the seal on the bottle and holds a phone to it. The tap page says "This seal has no pass". Its address carries the number of the tap (`tap`) and a one-time token (`k`), and "Seal a bottle (staff only)" hands both to the marketplace (`STAFF_URL`).
2. `look` tells what this tap is good for, and changes nothing. `start` reserves the chip for half an hour and uses the tap up. Nothing about the bottle is sent yet.
3. On the marketplace the person takes the photo and fills in the form.
4. They hold the phone to the seal again. The tap page now says "Sealing not finished", and "Carry on sealing (staff only)" hands over the new tap.
5. The marketplace shows everything once more. When the person confirms, `finish` sends exactly that. Pass, seal and history are written together, or not at all.

A tap may be at most 5 minutes old when it is used, and works once. The second one has to come from the same chip, with a higher counter than any the verifier had seen when the sealing started.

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

To stop sealing, empty `FV_MARKET_KEYS`. The seal check and all passes go on as before.

## Values

| Name | Form |
|---|---|
| `staff` | who asks: 16 hex characters, the marketplace's number for a person. Never a name |
| `tap`, `k` | number and token of a tap, from the address of the tap page. Only taps of a chip without a pass get a token for this |
| `sealing` | 32 hex characters, made by the marketplace before it asks for the first time. A new one for every first tap |
| `place` | `carton` or `neck` |
| `photo` | sha256 of the photo, 64 hex characters. The photo itself stays with the marketplace |
| `bottle` | `{brand, name, concentration, volumeMl, batch}`: at most 80, 120, 20 and 40 characters, `volumeMl` a whole number from 1 to 1000. `concentration` and `batch` may be `null`, all the others are required |

Texts must already look the way a page would show them: one line, single spaces, none at either end, no invisible characters, composed form (NFC). Anything else is refused and never changed, so the pass says what the person has read. A field that isn't in this description is refused as well. All times are seconds since 1970.

## Requests

A **sealing** in an answer:

```
{ id, state, chip, chipKey, startedAt, endsAt, sealedAt, serial, content }
```

`state` is `open`, `done`, `cancelled` or `expired`. `chip` is the chip's number and `chipKey` the number of its key. `sealedAt`, `serial` (the number of the pass) and `content` (`{place, photo, bottle}`, as confirmed) are `null` until it is done.

A **pass** in an answer:

```
{ serial, sealing, chip, chipKey, photo, place, bottle, sealedAt, correctedAt, closed, closedAt }
```

It is the pass as it is now. `correctedAt` is the time of the last correction, `closedAt` that of the closing, both `null` if there was none.

### `/api/sealing/look`

`{ staff, tap, k }` → `{ chip, state, problem, limitUntil, sealing, serial }`

What this tap is good for. Changes nothing, and doesn't use the tap up.

| `state` | Meaning | `problem` |
|---|---|---|
| `free` | the tap can start a sealing | why it can't: `chip_old_key`, `tap_used`, `tap_too_old`, `daily_limit` (then `limitUntil` is the time when the next one can start) |
| `open` | the chip is being sealed, and the tap can finish that. `sealing` is the sealing, with `mine`: whether `staff` started it | why it can't: `other_staff`, `tap_other_chip`, `tap_used`, `tap_too_old` |
| `sealed` | the chip has a pass by now, `serial`. `sealing` is the sealing that made it, `null` if it came another way | `chip_sealed` |

### `/api/sealing/start`

`{ staff, tap, k, sealing }` → the sealing

First tap. The chip belongs to this sealing until it is done, cancelled or over. Only a chip with the newest key can start one, and never one with key 1, unless the simulator is on.

### `/api/sealing/finish`

`{ staff, tap, k, sealing, place, photo, bottle }` → the sealing, done

Second tap, by the person who started. Writes the pass with a random number (`SN-<year>-` and 8 letters or digits), its seal, and three entries of its history: pass created, seal attached, first check after sealing.

### `/api/sealing/cancel`

`{ staff, sealing }` → the sealing

Frees the chip. A sealing that has already ended stays as it ended: `state` in the answer says how.

### `/api/sealing/state`

`{ sealing }` → the sealing

### `/api/sealing/correct`

`{ staff, serial, place, bottle }` → the pass

For a typing mistake: sets all these values, in the first 24 hours after the sealing. The pass page shows the day of the correction. What the pass said before is kept, but not shown.

### `/api/sealing/close`

`{ staff, serial }` → the pass

For a torn seal or a wrong bottle: the pass is closed and its seal is out of use, for good. The history says when. Nothing in this interface opens it again; the bottle gets a new seal and a new pass.

### `/api/sealing/list`

`{ after }` → `{ passes, next }`

Every pass made by sealing, ordered by number, 200 at a time. `after` is `null`, or `next` of the answer before; `next` is `null` on the last page. The marketplace compares the list with its own once a day. A difference means that one of the two has lost something, or that somebody else has used the key: that is also why `correctedAt` is in it.

The same check should look at `GET /health`: `ok`, and `backup.ok` (the last good copy of this database is at most 48 hours old, [`deploy.md`](deploy.md#backup)).

## Repeats

An answer can get lost. The same request can then be sent again, with a new request id and a new signature:

- `start` with the same `sealing`, person and tap: the sealing as it is now, whatever has become of it.
- `finish` of a sealing that is done, with the same content: the same answer as before. With other content: `sealing_done`.
- `cancel` of a sealing that has ended, `close` of a closed pass, `correct` with the values the pass has: the same answer, and nothing new is written.

`state` tells how far a sealing got.

## Limits

`FV_SEALS_PER_DAY` (100): sealings in 24 hours, the finished and the open ones. A cancelled or expired one doesn't count. `FV_CHANGES_PER_DAY` (5): corrections and closings in 24 hours, together. 0 means that nothing can be sealed, or nothing changed. There is no setting for "no limit".

## Refusals

`detail` in the answer is the code. A refused request has changed nothing.

| Status | `detail` | Meaning |
|---|---|---|
| 422 | `content_invalid` | a value is missing, has another form or isn't known here |
| 429 | `daily_limit` | the limit of the last 24 hours is used up |
| 409 | `tap_invalid` | no such tap, a wrong token, or not the tap of a chip without a pass |
| 409 | `tap_used` | this tap has already started or finished a sealing |
| 409 | `tap_too_old` | made more than 5 minutes ago, or read from the chip before the sealing started |
| 409 | `tap_other_chip` | the second tap comes from another seal than the first |
| 409 | `chip_sealed` | the chip has a pass by now |
| 409 | `chip_open` | the chip is being sealed already |
| 409 | `chip_old_key` | the seal wasn't written with the newest chip key |
| 403 | `other_staff` | somebody else has started this sealing |
| 404 | `sealing_unknown` | no sealing with this id |
| 409 | `sealing_conflict` | the id belongs to another person's sealing, or to another tap |
| 409 | `sealing_ended` | cancelled, or half an hour is over |
| 409 | `sealing_done` | done, but with other content than this |
| 404 | `pass_unknown` | no pass with this number |
| 409 | `pass_not_own` | the pass wasn't made by sealing |
| 409 | `pass_closed` | a closed pass can't be corrected |
| 409 | `correct_too_late` | sealed more than 24 hours ago |

## What a visitor sees

`GET /t` and `GET /api/tap/<tap>` say in `sealing` whether a chip without a pass is `open` (being sealed right now) or `done` (it has a pass by now, and the next tap will show it), otherwise `null`. Who seals, the photo and the sealing's id are never shown.
