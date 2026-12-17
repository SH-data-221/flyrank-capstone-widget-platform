#!/usr/bin/env bash
# Runs the six acceptance probes (plus isolation, caching, idempotency) against a running server and prints a transcript.
# Prereqs: `python -m app.seed` then start the server with TRUST_PROXY=true python run.py   (TRUST_PROXY lets the
# transcript simulate different visitor IPs with X-Forwarded-For; with it off, every request is one IP).
# Usage: bash scripts/probes.sh [base_url]
B=${1:-http://localhost:8000}
O="Origin: http://localhost:5500"
KEY=$(python -c "import json;print(json.load(open('.seed-keys.json'))['Acme Books']['api_key'])")
GKEY=$(python -c "import json;print(json.load(open('.seed-keys.json'))['Globex Coffee']['api_key'])")
J="Content-Type: application/json"
SUB=$B/v1/public/submissions
n=0
post() { # post <ip> <json> [extra curl args...]
  n=$((n+1)); local ip=$1 body=$2; shift 2
  curl -s -o /tmp/probe_body -w "%{http_code}" -X POST "$SUB" -H "$O" -H "$J" -H "X-Forwarded-For: $ip" -H "Idempotency-Key: probe-$$-$n" "$@" -d "$body"
  echo " $(cat /tmp/probe_body)"
}
step() { echo; echo "### $1"; }

step "PROBE 1 - cross-origin preflight + valid submission, then visible in the dashboard"
curl -s -i -X OPTIONS "$SUB" -H "$O" -H "Access-Control-Request-Method: POST" -H "Access-Control-Request-Headers: content-type, idempotency-key" | tr -d '\r' | grep -iE '^HTTP|^access-control'
curl -s -i -X POST "$SUB" -H "$O" -H "$J" -H "X-Forwarded-For: 203.0.113.10" -H "Idempotency-Key: probe-$$-first" \
  -d '{"widget_id":"w_acme_signup","fields":{"email":"reader@example.com","name":"Sam"}}' | tr -d '\r' | grep -iE '^HTTP|^access-control-allow-origin|^\{'
echo "same Idempotency-Key again (a network retry):"
curl -s -i -X POST "$SUB" -H "$O" -H "$J" -H "X-Forwarded-For: 203.0.113.10" -H "Idempotency-Key: probe-$$-first" \
  -d '{"widget_id":"w_acme_signup","fields":{"email":"reader@example.com","name":"Sam"}}' | tr -d '\r' | grep -iE '^HTTP|^idempotent|^\{'
echo "dashboard (Acme's key):"
curl -s "$B/v1/dashboard/submissions?limit=1" -H "Authorization: Bearer $KEY"; echo

step "PROBE 2 - malformed and oversized payloads -> clean 4xx JSON"
echo -n "truncated JSON:      "; curl -s -o /tmp/probe_body -w "%{http_code}" -X POST "$SUB" -H "$O" -H "$J" -H "X-Forwarded-For: 203.0.113.20" -d '{"widget_id": "w_acme_signup", "fields": '; echo " $(cat /tmp/probe_body)"
echo -n "unexpected property: "; post 203.0.113.21 '{"widget_id":"w_acme_signup","fields":{"email":"a@b.co"},"admin":true}'
echo -n "invalid email:       "; post 203.0.113.22 '{"widget_id":"w_acme_signup","fields":{"email":"not-an-email"}}'
echo -n "field not on widget: "; post 203.0.113.23 '{"widget_id":"w_acme_signup","fields":{"email":"a@b.co","password":"x"}}'
echo -n "20 KB payload:       "; post 203.0.113.24 "{\"widget_id\":\"w_acme_signup\",\"fields\":{\"email\":\"a@b.co\",\"name\":\"$(head -c 20000 /dev/zero | tr '\0' x)\"}}"
echo -n "form-encoded body:   "; curl -s -o /tmp/probe_body -w "%{http_code}" -X POST "$SUB" -H "$O" -H "X-Forwarded-For: 203.0.113.25" -H "Content-Type: application/x-www-form-urlencoded" -d 'email=a@b.co'; echo " $(cat /tmp/probe_body)"
echo -n "unknown widget:      "; post 203.0.113.26 '{"widget_id":"w_does_not_exist","fields":{"email":"a@b.co"}}'

step "PROBE 3 - burst of 12 rapid submissions from one IP, then a normal visitor"
codes=""; for i in $(seq 1 12); do codes="$codes $(curl -s -o /dev/null -w '%{http_code}' -X POST "$SUB" -H "$O" -H "$J" -H 'X-Forwarded-For: 198.51.100.7' -H "Idempotency-Key: burst-$$-$i" -d '{"widget_id":"w_acme_signup","fields":{"email":"bot@example.com"}}')"; done
echo "burst status codes:$codes"
curl -s -i -X POST "$SUB" -H "$O" -H "$J" -H 'X-Forwarded-For: 198.51.100.7' -H "Idempotency-Key: burst-$$-13" -d '{"widget_id":"w_acme_signup","fields":{"email":"bot@example.com"}}' | tr -d '\r' | grep -iE '^HTTP|^retry-after|^\{'
echo -n "normal visitor right after (other IP): "; post 198.51.100.8 '{"widget_id":"w_acme_signup","fields":{"email":"human@example.com"}}'
echo -n "health during the flood: "; curl -s -w " %{http_code} in %{time_total}s" $B/health; echo
sleep 2; echo -n "same flooding IP 2 s later (a token refilled): "; post 198.51.100.7 '{"widget_id":"w_acme_signup","fields":{"email":"later@example.com"}}'

step "PROBE 4 - geo fallback chain (mock providers, toggled)"
curl -s -X POST $B/dev/geo -H "$J" -d '{"a":"down","b":"up"}'; echo
echo -n "provider A down:  "; post 192.0.2.1 '{"widget_id":"w_acme_signup","fields":{"email":"geo1@example.com"}}'
curl -s -X POST $B/dev/geo -H "$J" -d '{"a":"down","b":"down"}'; echo
echo -n "both down:        "; post 192.0.2.2 '{"widget_id":"w_acme_signup","fields":{"email":"geo2@example.com"}}'
curl -s -X POST $B/dev/geo -H "$J" -d '{"a":"up","b":"up"}'; echo

step "PROBE 5 - the side effects throw -> the submission still succeeds and is stored"
curl -s -X POST $B/dev/side-effects -H "$J" -d '{"email":"fail","webhook":"fail"}'; echo
out=$(post 192.0.2.3 '{"widget_id":"w_acme_signup","fields":{"email":"sidefx@example.com"}}'); echo "submit: $out"
sid=$(echo "$out" | python -c "import sys,json;print(json.loads(sys.stdin.read().split(' ',1)[1])['submission_id'])")
echo "waiting 5 s for the worker's 3 attempts (1 s, 2 s backoff)..."; sleep 5
curl -s "$B/dev/jobs?submission_id=$sid"; echo
curl -s "$B/v1/dashboard/submissions?limit=1" -H "Authorization: Bearer $KEY" | python -c "import sys,json;s=json.load(sys.stdin)['submissions'][0];print('stored:', s['id'], s['data'])"
curl -s -X POST $B/dev/side-effects -H "$J" -d '{"email":"ok","webhook":"ok"}'; echo

step "PROBE 6 - a bot fills the honeypot"
before=$(curl -s "$B/v1/dashboard/stats" -H "Authorization: Bearer $KEY" | python -c "import sys,json;print(json.load(sys.stdin)['total_submissions'])")
echo -n "bot:  "; post 192.0.2.4 '{"widget_id":"w_acme_signup","fields":{"email":"bot@spam.example"},"website":"http://cheap-pills.example"}'
after=$(curl -s "$B/v1/dashboard/stats" -H "Authorization: Bearer $KEY" | python -c "import sys,json;print(json.load(sys.stdin)['total_submissions'])")
echo "stored submissions before: $before, after: $after"

step "Tenant isolation - Globex's key against Acme's widget and data"
for m in "GET /v1/widgets/w_acme_signup" "PATCH /v1/widgets/w_acme_signup" "DELETE /v1/widgets/w_acme_signup" "GET /v1/dashboard/submissions?widget_id=w_acme_signup"; do
  set -- $m; echo -n "$m -> "; curl -s -o /tmp/probe_body -w "%{http_code}" -X $1 "$B$2" -H "Authorization: Bearer $GKEY" -H "$J" $( [ "$1" = PATCH ] && echo -d '{"title":"pwned"}' ); echo " $(cat /tmp/probe_body)"
done
echo -n "Globex stats: "; curl -s "$B/v1/dashboard/stats" -H "Authorization: Bearer $GKEY" | python -c "import sys,json;d=json.load(sys.stdin);print({k:d[k] for k in ('tenant','total_submissions')})"
echo -n "no key: "; curl -s -w " %{http_code}" "$B/v1/widgets"; echo

step "Delivery - snippet, cache headers, versioned bundle"
curl -s "$B/v1/widgets/w_acme_signup/snippet" -H "Authorization: Bearer $KEY"; echo
curl -s -i "$B/widget.js?id=w_acme_signup" | tr -d '\r' | grep -iE '^HTTP|^cache-control|^\(function'
BUNDLE=$(curl -s "$B/widget.js?id=w_acme_signup" | grep -o '/static/widget\.[0-9a-f]*\.js')
curl -s -I "$B$BUNDLE" | tr -d '\r' | grep -iE '^HTTP|^cache-control|^content-length' | sed "s|^|$BUNDLE  |"
curl -s -i "$B/v1/public/widgets/w_acme_signup/config" -H "$O" | tr -d '\r' | grep -iE '^HTTP|^cache-control|^etag|^content-length|^\{'
ETAG=$(curl -s -I "$B/v1/public/widgets/w_acme_signup/config" | tr -d '\r' | grep -i '^etag' | cut -d' ' -f2)
echo -n "If-None-Match $ETAG -> "; curl -s -o /dev/null -w "%{http_code}\n" "$B/v1/public/widgets/w_acme_signup/config" -H "If-None-Match: $ETAG"
