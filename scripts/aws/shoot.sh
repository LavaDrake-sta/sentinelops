#!/usr/bin/env bash
# Run in CloudShell from infra/aws: takes 2x screenshots on the control plane and
# hands them back through a short-lived S3 bucket. Usage: shoot.sh [load-seconds]
set -euo pipefail
REGION=$(terraform output -raw region 2>/dev/null || echo eu-north-1)
CP=$(terraform output -raw control_plane_instance_id)
WEB2=$(terraform output -json web_instance_ids | jq -r '.[1]')
URL=$(terraform output -raw dashboard_url)
HOST=${URL#https://}; HOST=${HOST%%/*}
ACCT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="sentinelops-shots-$ACCT"
WAIT=${1:-0}

run() {  # run <instance> <timeout> <commands-json>
  local id; id=$(aws ssm send-command --region "$REGION" --instance-ids "$1" --document-name AWS-RunShellScript \
    --timeout-seconds "$2" --parameters "$3" --query Command.CommandId --output text)
  while :; do
    s=$(aws ssm get-command-invocation --region "$REGION" --command-id "$id" --instance-id "$1" --query Status --output text 2>/dev/null || echo Pending)
    case $s in Success|Failed|Cancelled|TimedOut) break;; esac; sleep 10
  done
  aws ssm get-command-invocation --region "$REGION" --command-id "$id" --instance-id "$1" \
    --query '[StandardOutputContent,StandardErrorContent]' --output text | tail -25
  echo "[$s]"
}

if [ "$WAIT" -gt 0 ]; then
  echo "CPU load on web-2 for $((WAIT + 240))s, waiting ${WAIT}s for the alert..."
  run "$WEB2" 60 "{\"commands\":[\"for i in 1 2; do nohup timeout $((WAIT + 240)) yes >/dev/null 2>&1 & done; echo started\"]}"
  sleep "$WAIT"
fi

aws s3api create-bucket --region "$REGION" --bucket "$BUCKET" \
  --create-bucket-configuration LocationConstraint="$REGION" >/dev/null 2>&1 || true
PUT=$(python3 -c "import boto3,sys;print(boto3.client('s3',region_name='$REGION').generate_presigned_url('put_object',Params={'Bucket':'$BUCKET','Key':'shots.tgz'},ExpiresIn=3600))")

CMD="set -e; cd /opt/sentinelops && git fetch -q --depth 1 origin shots-tooling && git show FETCH_HEAD:scripts/aws/capture.py > /tmp/capture.py; rm -rf /tmp/shots; mkdir -p /tmp/shots; docker run --rm --network host --add-host $HOST:127.0.0.1 -v /tmp/capture.py:/capture.py:ro -v /opt/sentinelops/.env:/env/.env:ro -v /tmp/shots:/out mcr.microsoft.com/playwright/python:v1.49.0-noble bash -c 'pip install -q playwright==1.49.0 >/dev/null 2>&1; python /capture.py https://$HOST /out'; tar -C /tmp -czf /tmp/shots.tgz shots; ls -la /tmp/shots.tgz; curl -sf -X PUT -T /tmp/shots.tgz '$PUT' && echo uploaded"
run "$CP" 900 "$(jq -nc --arg c "$CMD" '{commands:[$c]}')"

echo "GET_URL=$(aws s3 presign "s3://$BUCKET/shots.tgz" --region "$REGION" --expires-in 3600)"
