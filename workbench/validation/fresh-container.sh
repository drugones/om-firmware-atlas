#!/bin/sh
# Set up the workbench in a brand-new container, from a public clone of the Atlas only.
#   workbench/validation/fresh-container.sh restore  FIRMWARE [BRANCH]   restore from $OMFW_PRIVATE_CACHE
#   workbench/validation/fresh-container.sh generate FIRMWARE [BRANCH]   no cache: download from OM and analyse
# SETUP_ARGS replaces the selection, e.g. SETUP_ARGS='--camera "OM-5 Mark II" --camera OM-3 --firmware-graph'
# Nothing from the host is mounted except, when set, a CA bundle for an intercepting proxy ($CA_BUNDLE).
# The container's workspace is discarded when it exits, so no private material stays behind.
set -e
MODE=${1:?restore or generate}; FW=${2:?firmware id}; BRANCH=${3:-main}
[ "$MODE" = restore ] && [ -z "$OMFW_PRIVATE_CACHE" ] && { echo "set OMFW_PRIVATE_CACHE"; exit 2; }
CA_ARGS=""
if [ -n "$CA_BUNDLE" ]; then
  CA_ARGS="-v $CA_BUNDLE:/ca.crt:ro -e SSL_CERT_FILE=/ca.crt -e GIT_SSL_CAINFO=/ca.crt -e CURL_CA_BUNDLE=/ca.crt -e REQUESTS_CA_BUNDLE=/ca.crt"
fi
CACHE_ARGS=""
[ "$MODE" = restore ] && CACHE_ARGS="-e OMFW_PRIVATE_CACHE=$OMFW_PRIVATE_CACHE"
NOCACHE=""
[ "$MODE" = generate ] && NOCACHE="--no-cache"
# shellcheck disable=SC2086
exec docker run --rm --network host $CA_ARGS $CACHE_ARGS \
  -e HTTPS_PROXY -e https_proxy -e NO_PROXY -e no_proxy -e OMFW_GHIDRA_MAXMEM \
  python:3.12 sh -c "
    set -e
    start=\$(date +%s)
    if [ -f /ca.crt ]; then cp /ca.crt /usr/local/share/ca-certificates/proxy.crt && update-ca-certificates >/dev/null; fi
    git clone -q --depth 1 --branch $BRANCH https://github.com/xulfr/om-firmware-atlas /atlas
    cd /atlas && pip install -q -r requirements.txt 2>/dev/null
    t0=\$(date +%s)
    python workbench/workbench.py setup ${SETUP_ARGS:---firmware $FW} $NOCACHE --threads 3 > /tmp/setup.json
    t1=\$(date +%s)
    python workbench/workbench.py query function image_entry --fw $FW > /tmp/q.json
    t2=\$(date +%s)
    python workbench/workbench.py gortex run --scope public -- call search_symbols --arg query=malloc --arg limit=3 --quiet > /tmp/g.json || true
    t3=\$(date +%s)
    python - <<'EOF'
import json
setup = json.load(open('/tmp/setup.json'))
meta = json.load(open('/root/.cache/om-firmware-workbench/private/analysis/$FW/export/meta.json'))
q = json.load(open('/tmp/q.json'))
print(json.dumps({'mode': '$MODE', 'firmware': '$FW', 'setup': setup['firmware'], 'seconds_setup': setup['seconds'],
                  'program_sha256': meta['program_sha256'], 'functions': meta['functions'],
                  'instructions': meta['instructions'], 'calls': meta['calls'], 'decompiled': meta['decompiled'],
                  'first_query_callees': q['callees']['count'],
                  'index': {k: (v if not isinstance(v, dict) else {x: y for x, y in v.items() if x in ('seconds', 'error', 'status')})
                            for k, v in setup.get('index', {}).items() if k != 'public'},
                  'bundles': {k: setup.get(k) for k in ('research_bundle', 'firmware_graph_bundle')}}, indent=1))
EOF
    echo \"wall: clone+deps \$((t0-start)) s, setup \$((t1-t0)) s, first query \$((t2-t1)) s, first Gortex query \$((t3-t2)) s (\$(wc -c < /tmp/g.json) bytes)\"
  "
