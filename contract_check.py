"""
Fineract OpenAPI contract checker (prototype).

Calls GET endpoints on a running Fineract instance and compares each JSON
response with the response schema documented in fineract.json. Reports:
  - fields the API returns but the docs don't mention  (UNDOCUMENTED)
  - fields the docs mention but the API didn't return  (NOT RETURNED)

NOT RETURNED can be a false alarm when a field is only sent in some cases
(for example when it isn't null), so treat it as "worth a look", not proof.

Usage:
  python contract_check.py
  python contract_check.py --spec path\to\fineract.json --base https://localhost:8443/fineract-provider/api
  python contract_check.py /v1/clients/1 /v1/offices/1
"""
import argparse
import base64
import json
import re
import ssl
import sys
import urllib.error
import urllib.request

DEFAULT_SPEC = r"E:\Projects\fineract\fineract-provider\build\resources\main\static\fineract.json"
DEFAULT_BASE = "https://localhost:8443/fineract-provider/api"

# Endpoints to check by default (they exist in the local test data).
DEFAULT_ENDPOINTS = [
    "/v1/fixeddepositproducts/1",
    "/v1/recurringdepositproducts/2",
    "/v1/fixeddepositaccounts",
    "/v1/fixeddepositaccounts/1",
    "/v1/recurringdepositaccounts",
    "/v1/recurringdepositaccounts/2",
    "/v1/clients/1",
    "/v1/offices/1",
]


class Spec:
    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            self.doc = json.load(f)
        self.paths = self.doc.get("paths", {})

    def resolve(self, schema, seen=None):
        """Follow $ref and merge allOf, so we get one schema with properties."""
        seen = seen or set()
        if not isinstance(schema, dict):
            return {}
        if "$ref" in schema:
            ref = schema["$ref"]
            if ref in seen:  # recursive schema, stop here
                return {}
            node = self.doc
            for part in ref.lstrip("#/").split("/"):
                node = node.get(part, {})
            return self.resolve(node, seen | {ref})
        if "allOf" in schema:
            merged = {"type": "object", "properties": {}}
            for sub in schema["allOf"]:
                r = self.resolve(sub, seen)
                merged["properties"].update(r.get("properties", {}))
            return merged
        return schema

    def find_operation(self, concrete_path):
        """Match /v1/clients/1 to the documented template /v1/clients/{clientId}."""
        best = None
        for template, ops in self.paths.items():
            if "get" not in ops:
                continue
            pattern = "^" + re.sub(r"\{[^/]+\}", "[^/]+", re.escape(template).replace(r"\{", "{").replace(r"\}", "}")) + "$"
            if re.match(pattern, concrete_path):
                params = template.count("{")
                if best is None or params < best[0]:
                    best = (params, template, ops["get"])
        return (best[1], best[2]) if best else (None, None)

    def response_schema(self, operation):
        responses = operation.get("responses", {})
        ok = responses.get("200") or responses.get("default") or {}
        content = ok.get("content", {})
        for media in ("application/json", "*/*"):
            if media in content and "schema" in content[media]:
                return content[media]["schema"]
        return None


def compare(spec, schema, value, where, report):
    schema = spec.resolve(schema)
    if isinstance(value, list):
        item_schema = schema.get("items") if schema.get("type") == "array" or "items" in schema else None
        if item_schema is None:
            if schema.get("type") not in (None, "array"):
                report.append(("TYPE", where, f"docs say {schema.get('type')}, API returned a list"))
            return
        for i, item in enumerate(value[:20]):  # enough items to see the shape
            compare(spec, item_schema, item, f"{where}[]", report)
        return
    if isinstance(value, dict):
        props = schema.get("properties")
        if props is None:
            # free-form object (Map, JsonNode, plain "object"): nothing to compare
            return
        for key in value:
            if key not in props:
                report.append(("UNDOCUMENTED", f"{where}.{key}", "returned by the API, not in the docs"))
            else:
                compare(spec, props[key], value[key], f"{where}.{key}", report)
        for key, prop in props.items():
            if key not in value and not spec.resolve(prop).get("deprecated", prop.get("deprecated", False)):
                report.append(("NOT RETURNED", f"{where}.{key}", "in the docs, not in this response"))


def fetch(base, path, user, password, tenant):
    req = urllib.request.Request(base + path)
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    req.add_header("Authorization", "Basic " + token)
    req.add_header("Fineract-Platform-TenantId", tenant)
    req.add_header("Accept", "application/json")
    ctx = ssl._create_unverified_context()  # local instance uses a self-signed certificate
    with urllib.request.urlopen(req, context=ctx, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main():
    ap = argparse.ArgumentParser(description="Compare real Fineract responses with fineract.json")
    ap.add_argument("endpoints", nargs="*", help="paths like /v1/clients/1 (default: built-in list)")
    ap.add_argument("--spec", default=DEFAULT_SPEC)
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--user", default="mifos")
    ap.add_argument("--password", default="password")
    ap.add_argument("--tenant", default="default")
    ap.add_argument("--json", help="also write the findings to this JSON file")
    args = ap.parse_args()

    spec = Spec(args.spec)
    endpoints = args.endpoints or DEFAULT_ENDPOINTS
    all_findings = {}
    total = 0

    for path in endpoints:
        print("=" * 70)
        print("GET " + path)
        template, op = spec.find_operation(path)
        if not op:
            print("  SKIP: no documented GET for this path")
            continue
        schema = spec.response_schema(op)
        if not schema:
            print(f"  SKIP: {template} has no documented JSON response schema")
            continue
        try:
            body = fetch(args.base, path, args.user, args.password, args.tenant)
        except urllib.error.HTTPError as e:
            print(f"  ERROR: HTTP {e.code} from the API")
            continue
        except Exception as e:
            print(f"  ERROR: could not call the API ({e})")
            continue

        report = []
        compare(spec, schema, body, "$", report)
        # the same field can repeat for every list item, keep one of each
        report = sorted(set(report), key=lambda r: (r[0], r[1]))
        print(f"  documented as {template}")
        if not report:
            print("  OK: response matches the docs")
        for kind, field, note in report:
            print(f"  {kind:<13} {field}")
        all_findings[path] = [{"kind": k, "field": f, "note": n} for k, f, n in report]
        total += len(report)

    print("=" * 70)
    print(f"{total} findings across {len(endpoints)} endpoints")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(all_findings, f, indent=2)
        print("Saved to " + args.json)


if __name__ == "__main__":
    sys.exit(main())
