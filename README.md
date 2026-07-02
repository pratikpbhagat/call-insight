# CallInsight

An AWS-native, event-driven pipeline that turns raw call recordings into
structured, actionable email summaries: **S3 → Amazon Transcribe → Claude →
Amazon SES**, with a weekly digest on top. Full design rationale lives in
[`docs/design.md`](docs/design.md).

Built as an original portfolio project demonstrating serverless/event-driven
architecture rather than another CRUD app: one Lambda per pipeline stage,
each handing off via an event so a failure in one stage never requires
reprocessing everything from scratch.

## Architecture

```
S3 /incoming/  --S3 event-->  Ingest Lambda  --StartTranscriptionJob-->  Amazon Transcribe
                                    |                                          |
                              calls table                      EventBridge (job state change)
                              (DynamoDB)                                       |
                                    |                                          v
                                    |                          Process Transcript Lambda
                                    |                           (writes /transcripts/, enqueues)
                                    |                                          |
                                    |                                    SQS: SummarizeQueue (+DLQ)
                                    |                                          |
                                    |                                          v
                                    |                              Summarize Lambda (Claude API)
                                    |                           (writes /summaries/, enqueues)
                                    |                                          |
                                    |                                    SQS: EmailQueue (+DLQ)
                                    |                                          |
                                    |                                          v
                                    |                                 Send Email Lambda (SES)
                                    |                              (archives audio, marks emailed)
                                    v
                    EventBridge (Mon 8am) --> Weekly Digest Lambda --> SES --> digest recipient

              Both DLQs --> DLQ Handler Lambda --> marks call failed, moves file to /failed/, alerts SNS
```

Each Lambda checks the call's current `status` before acting, so a
re-delivered event (S3, EventBridge, or SQS redelivery) is a no-op rather
than a duplicate email or double-billed API call.

## Repo layout

```
template.yaml                 SAM template: S3, DynamoDB, SQS+DLQ, SNS,
                               EventBridge rules, Lambdas, CloudWatch alarms
layers/common/python/common/  Shared code: DynamoDB access, S3 helpers,
                               filename parsing, structured logging, error handling
functions/
  ingest/                     Stage 1 — validates filename, starts Transcribe job
  process_transcript/         Stage 2 — saves transcript, enqueues Summarize
  summarize/                  Stage 3 — Claude API call, structured JSON output
  send_email/                 Stage 4 — per-call SES email + archives audio
  weekly_digest/              Stage 5 — scheduled digest to SES
  dlq_handler/                Stage 5.6 — marks dead-lettered calls failed + alerts
docs/design.md                Full design doc
tests/unit/                   Unit tests for filename parsing, prompt
                               validation, and email template rendering
```

## S3 layout & retention

```
/incoming/                incoming recordings land here
/processing/              picked up, in flight (avoids double-processing)
/transcripts/{YYYY}/{MM}/ Transcribe output (JSON + TXT)
/summaries/{YYYY}/{MM}/   Claude output (JSON + TXT)
/failed/{call_id}/        original file + error.log, on any pipeline failure
/archive/{YYYY}/{MM}/     original audio, moved here once emailed
```

Retention is enforced by S3 lifecycle rules in `template.yaml` (adjustable
via the `AudioRetentionDays` / `TranscriptRetentionDays` parameters), not
hardcoded cleanup logic — audio expires after ~180 days, transcripts and
summaries transition to Infrequent Access after 90 days and expire after
~3 years.

## Expected recording filename

```
<e164_phone_number>_<YYYYMMDDTHHMMSSZ>_<call_uuid>.<wav|mp3|mp4|flac|ogg>
+15551234567_20260702T143000Z_8f14e45f-ceea-467e-b2e8-9a86b6b5c8e5.wav
```

A file that doesn't match this pattern is **not** treated as fatal: the
Ingest Lambda falls back to a generated `call_id` and S3 object metadata,
flags the record with `filename_warning`, and keeps processing — see
`layers/common/python/common/filename_parser.py`.

## Deploying

Prerequisites: AWS SAM CLI, an SES-verified sender address (and recipient,
if your account is still in the SES sandbox), and a Claude API key stored
in Secrets Manager:

```bash
aws secretsmanager create-secret \
  --name call-insight/claude-api-key \
  --secret-string '{"api_key":"sk-ant-..."}'
```

Then:

```bash
sam build
sam deploy --guided
```

You'll be prompted for the stack parameters (`ClaudeApiSecretArn`,
`SummaryFromEmail`, `SummaryToEmail`, `DigestToEmail`, `AlertEmailAddress`,
etc.) — `sam deploy --guided` saves them to `samconfig.toml` (gitignored)
for repeat deploys.

## Testing

```bash
pip install -r tests/requirements.txt
pytest
```

Unit tests cover filename parsing, Claude response validation, and email
template rendering. There's no integration/E2E test harness in this repo —
the demo path is dropping a sample recording into `/incoming/` on a
deployed stack and watching the summary email arrive.

## Reliability notes

- **Idempotency:** every stage checks `calls.status` before acting.
- **Retries:** Summarize and Send Email are SQS-driven with a redrive
  policy (5 attempts) before landing in a DLQ; only the DLQ handler marks
  a call permanently `failed`, so transient errors (rate limits) retry
  transparently.
- **Alerting:** CloudWatch alarms on each function's `Errors` metric and
  on both DLQs' depth, all wired to an SNS topic (`AlertEmailAddress`
  parameter to subscribe an inbox).
- **Structured logs:** JSON logs (see `common/logging_utils.py`) keyed by
  `call_id` and `stage`, so a single call can be traced end-to-end in
  CloudWatch Logs Insights.
