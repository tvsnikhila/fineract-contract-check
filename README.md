# fineract-contract-check

A small prototype that checks whether the [Apache Fineract](https://github.com/apache/fineract) OpenAPI docs match what the API actually returns.

It calls GET endpoints on a running Fineract instance, finds the matching response schema in the generated `fineract.json`, and compares the two field by field.

## Why

While testing deposit accounts locally, I kept finding responses that didn't match the docs. Some fields had different names, some weren't documented at all, and the enum objects return `value` where the docs say `description`. I reported and fixed these by hand:

- [FINERACT-3641](https://issues.apache.org/jira/browse/FINERACT-3641): enum `value` in deposit product responses
- [FINERACT-3654](https://issues.apache.org/jira/browse/FINERACT-3654): fixed deposit account response
- [FINERACT-3655](https://issues.apache.org/jira/browse/FINERACT-3655): recurring deposit accounts reported as fixed deposits
- [FINERACT-3668](https://issues.apache.org/jira/browse/FINERACT-3668): recurring deposit account response
- [FINERACT-3669](https://issues.apache.org/jira/browse/FINERACT-3669): deposit account list responses

Comparing JSON with the Swagger classes by hand is slow and easy to get wrong. Generated clients (fineract-client, fineract-client-feign) depend on these docs, so a wrong field name means an empty field for whoever uses the client. This tool does the comparison automatically.

## What it reports

| Finding | Meaning |
|---|---|
| `UNDOCUMENTED` | the API returns the field, the docs don't mention it |
| `NOT RETURNED` | the docs mention the field, this response didn't have it (can be a null value, so it's worth a look, not proof) |
| `TYPE` | the type doesn't match |
| `DATE ARRAY` | the docs say a date string, the API returns `[year, month, day]` (hidden by default, use `--show-dates`) |

Fields marked `deprecated` in the docs are not reported as missing.

## Usage

Needs Python 3 only, no extra packages. Start Fineract locally first (for example with `docker-compose-postgresql.yml`), then:

```
python contract_check.py
python contract_check.py /v1/clients/1 /v1/offices/1
python contract_check.py --spec path/to/fineract.json --json findings.json
```

By default it reads `fineract.json` from `fineract-provider/build/resources/main/static/` and calls `https://localhost:8443/fineract-provider/api` as `mifos` on the `default` tenant.

## First results

On 8 endpoints, run against a build without my fixes, it found the gaps from FINERACT-3654, 3668 and 3669 without being told where to look. It also found new ones in the deposit product, client and office responses. That's 273 findings in total, including date fields.

## Ideas for next steps

- Run it from the Fineract integration tests, so every endpoint the tests call is checked
- Generate a report per module and track it over time
- Fail CI only on new mismatches, so existing gaps can be fixed gradually
- Check request bodies and error responses too

## Note

This is an early prototype. I built it with help from Claude (an AI assistant), the same way I disclose it in my Fineract commits.
