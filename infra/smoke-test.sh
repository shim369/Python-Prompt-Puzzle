#!/usr/bin/env bash
# Checks a deployment from the internet: smoke-test.sh <web url> <admin url> <admin deployed>
# The game answers, the API is not reachable, and the admin console demands a sign-in.
set -euo pipefail

web=${1:?web url} admin=${2:?admin url} admin_deployed=${3:?true or false}
api=${web/prompt-puzzle-web/prompt-puzzle-api}

status() { curl -s -o /dev/null -m 60 -w '%{http_code}' "$@" || true; }

failed=0
report() { # <ok|fail> <message>
  echo "$1: $2"
  [ "$1" = ok ] || failed=1
}

# Starting from zero takes a while, for the web app, the API and the database in turn.
code=000
for _ in 1 2 3 4 5 6 7 8; do
  code=$(status "$web/en")
  # The page answers 200 even without the API, so look for a puzzle.
  if [ "$code" = 200 ]; then
    curl -s -m 60 "$web/en" | grep -q "/en/puzzles/" && break
    code="200 without puzzles"
  fi
  sleep 10
done
[ "$code" = 200 ] && report ok "the game lists puzzles" || report fail "the game returned $code"

code=$(status "$api/healthz")
[ "$code" != 200 ] && report ok "the API is not public ($code)" || report fail "THE API IS PUBLIC"

if [ "$admin_deployed" = true ]; then
  # Including the paths of Chainlit's known vulnerability, and with a forged identity.
  for path in / /auth/header "/ws/socket.io/?EIO=4&transport=polling"; do
    code=$(status -H "X-MS-CLIENT-PRINCIPAL-NAME: forged" "$admin$path")
    case $code in
      302 | 401 | 403) report ok "the console demands a sign-in at $path ($code)" ;;
      *) report fail "THE CONSOLE ANSWERED $code WITHOUT A SIGN-IN AT $path" ;;
    esac
  done
fi
exit "$failed"
