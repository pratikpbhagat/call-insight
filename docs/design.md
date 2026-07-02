# CallInsight — Automated Call Recording Transcription & AI Summary Pipeline (Design Doc)

An AWS-native, event-driven pipeline that turns raw call recordings into structured, actionable email summaries — built as an original portfolio project inspired by real-world property-management call workflows, generalizable to any business that handles inbound/outbound call recordings (property management, customer support, sales, healthcare intake).

**Why this is a strong portfolio piece:** unlike the SaaS dashboard builds, this demonstrates serverless/event-driven architecture, AWS service orchestration, and "invisible" backend reliability — a different (and highly hireable) skill set from CRUD apps.

---

## 1. Problem Being Solved

A business receives call recordings via a phone system (e.g. GoTo Connect, RingCentral, Twilio) that lands audio files in S3. Today, someone manually downloads, transcribes, summarizes with AI, and emails the result — slow, error-prone, and doesn't scale. The pipeline automates every step from "file lands in S3" to "structured summary email sent," with zero manual intervention.

---

## 2. Architecture Overview

```
Phone System (e.g. GoTo Connect)
        │  uploads recording
        ▼
   S3 Bucket: /incoming/
        │  S3:ObjectCreated event
        ▼
┌─────────────────────┐
│ Lambda: Ingest &     │  validates file, extracts phone number
│ Trigger Transcribe   │  from filename/metadata, starts transcribe job
└──────────┬───────────┘
           ▼
   Amazon Transcribe (async job)
           │  completion → EventBridge/S3 event
           ▼
┌─────────────────────┐
│ Lambda: Process      │  saves transcript to /transcripts/
│ Transcript           │  triggers summarization
└──────────┬───────────┘
           ▼
┌─────────────────────┐
│ Lambda: Summarize    │  calls Claude API, classifies category,
│ (Claude API)         │  detects urgency flags, formats summary
└──────────┬───────────┘
           ▼
   S3: /summaries/  +  DynamoDB: call_log table (or a simple CSV/sheet log)
           │
           ▼
┌─────────────────────┐
│ Lambda: Send Email   │  formats per-call email, sends via SES
└──────────┬───────────┘
           ▼
      Amazon SES → system email address

┌──────────────────────────┐
│ EventBridge (weekly cron) │──▶ Lambda: Weekly Digest ──▶ SES ──▶ "bosses" email
└──────────────────────────┘        (queries call_log table,
                                      groups by category/urgency)
```

**Design principle driving this:** each Lambda does exactly one job and hands off via an event (S3 event, EventBridge, or a completion trigger) rather than one giant Lambda doing everything — this is what makes it "not fragile" (the brief's own stated concern) since a failure in one stage doesn't require reprocessing everything, and each stage can be retried/re-run independently.

---

## 3. S3 Folder Structure

```
/incoming/                      ← raw uploads land here (from phone system)
/processing/                    ← moved here once picked up (avoids double-processing)
/transcripts/{YYYY}/{MM}/       ← raw Transcribe output (JSON + plain text)
/summaries/{YYYY}/{MM}/         ← AI-generated summary (structured JSON + formatted text)
/failed/                        ← files that errored at any stage, with an error log alongside
/archive/                       ← original audio, retained per retention policy
```

Organizing by year/month keeps folders from becoming unmanageable and makes retention-policy cleanup (e.g. "delete audio older than 12 months, keep transcripts/summaries for 3 years") a simple prefix-based lifecycle rule rather than custom logic.

---

## 4. Data Model (call metadata / log)

A lightweight table (DynamoDB, or even a simple structured log if you want to keep it minimal) tracking each call:

### `calls`
- call_id (uuid), s3_audio_key, phone_number, extracted_name (nullable), call_datetime
- status (received/transcribing/transcribed/summarizing/summarized/emailed/failed)
- category (maintenance/rent_payment/leasing/complaint/vendor/other)
- urgency_flags (array: maintenance_emergency/rent_issue/legal_threat/angry_tenant/habitability_safety/complaint/lease_violation)
- transcript_s3_key, summary_s3_key
- action_items (text/array)
- error_message (nullable, populated on failure)
- created_at, updated_at

This table is what powers both the per-call email content and the weekly digest query — designing it well up front avoids re-deriving data at digest time.

---

## 5. Lambda Function Breakdown

### 5.1 Ingest & Trigger Transcribe
- Triggered by S3 `ObjectCreated` on `/incoming/`
- Extracts phone number from filename (define and document the expected filename pattern from the phone system — this is the #1 source of the "fragile if a filename changes" risk the brief called out, so validate defensively and log/flag anything that doesn't match rather than silently failing)
- Writes an initial `calls` record with status `received`
- Starts an async `StartTranscriptionJob` call, moves the file to `/processing/`

### 5.2 Process Transcript
- Triggered on Transcribe job completion (via EventBridge rule watching Transcribe job state, or S3 event on Transcribe's output location)
- Saves formatted transcript to `/transcripts/`
- Updates `calls` record status to `transcribed`
- Invokes the Summarize Lambda (direct invoke or via an SQS queue if you want built-in retry/backoff)

### 5.3 Summarize (Claude API)
- Sends transcript to Claude with a structured prompt requesting: category classification, urgency flags, 1-3 paragraph tenant-note-style summary, bullet action items
- Ask the model to return **structured JSON** (category, flags, summary_text, action_items) so downstream email formatting doesn't need fragile text parsing
- Different prompt templates per category is a nice "nice-to-have" from the brief — implement as a lookup: classify first, then re-prompt (or single-prompt with category-specific formatting instructions) for the tailored format
- Saves output to `/summaries/`, updates `calls` record
- API key stored in AWS Secrets Manager (or SSM Parameter Store), never hardcoded or in Lambda env vars in plaintext

### 5.4 Send Per-Call Email
- Triggered on summarization completion
- Formats the email (see template below), attaches transcript as TXT
- Sends via SES
- Updates `calls` status to `emailed`

### 5.5 Weekly Digest
- Triggered by EventBridge scheduled rule (e.g. every Monday 8am)
- Queries `calls` table for the past 7 days
- Groups by category, flags unresolved action items, highlights urgent/high-risk calls
- Sends formatted digest via SES to the "bosses" address

### 5.6 Error Handler / Dead Letter Handling
- Any Lambda failure should move the file to `/failed/` with an error log, update `calls.status = failed` with `error_message`, and (recommended addition beyond the brief) send a lightweight alert so failures don't go unnoticed
- Use SQS dead-letter queues on the async invocations so failures are retryable without reprocessing everything from scratch

---

## 6. Email Templates

### Per-call email
```
Subject: Call Summary — {phone_number} — {call_date} {urgency_flag_badge}

Call Date/Time: {datetime}
Caller: {phone_number} {extracted_name if available}
Category: {category}
{if urgency_flags: ⚠ FLAGGED: {flag list}}

Summary:
{1-3 paragraph AI summary}

Action Items:
- {item 1}
- {item 2}

Full transcript: attached (TXT) | View in S3: {link}
Audio recording: {link}
```

### Weekly digest email
```
Subject: Weekly Call Summary — {week_of}

Total calls processed: {count}

By category:
  Maintenance: {n}   Rent/Payment: {n}   Leasing: {n}
  Complaint: {n}      Vendor: {n}         Other: {n}

⚠ Urgent/High-Risk Calls ({n}):
  - {short summary + link}, per call

Unresolved Action Items ({n}):
  - {short summary + link}, per call

[Full call log: link to S3/spreadsheet]
```

---

## 7. Retention Policy (recommendation to include in deliverables)

- **Audio recordings:** 90-180 days in `/archive/` via S3 lifecycle rule, then delete or transition to Glacier if long-term retention is legally required
- **Transcripts + summaries:** 2-3 years (text is cheap to store, useful for historical tenant disputes), also via lifecycle rule to Infrequent Access after 90 days to control cost
- Document this as a configurable lifecycle policy, not hardcoded logic — a good callout in a case study ("retention is managed via S3 lifecycle rules, adjustable without code changes")

---

## 8. Reliability & Error Handling (the brief explicitly prioritized this over feature complexity)

- **Idempotency:** design each Lambda so re-running it on the same file doesn't create duplicate emails/records (check `calls` status before proceeding)
- **Defensive filename parsing:** never let an unexpected filename format silently break the pipeline — flag to `/failed/` with a clear error rather than crashing or mis-tagging
- **Retry via SQS + DLQ:** transient failures (API rate limits, Transcribe throttling) should retry automatically; persistent failures land in a dead-letter queue for review
- **CloudWatch alarms** on Lambda error rates and DLQ depth — a small but very "production-minded" addition worth including
- **Structured logging** (JSON logs to CloudWatch) at each stage so a support engineer can trace a single call_id through the whole pipeline

---

## 9. Tech Stack

| component | choice | notes |
|---|---|---|
| Storage | S3 | incoming/processing/transcripts/summaries/archive/failed prefixes |
| Compute | AWS Lambda (Python) | one function per pipeline stage |
| Transcription | Amazon Transcribe | async jobs, completion via EventBridge |
| Summarization | Anthropic Claude API | per brief's stated preference; store key in Secrets Manager |
| Email | Amazon SES | per-call + weekly digest |
| Scheduling | EventBridge (scheduled rule) | weekly digest trigger |
| Queueing/retry | SQS (+ DLQ) | between stages, for reliability |
| Metadata store | DynamoDB | `calls` table; alternatively a simple structured log if you want to keep infra minimal for a portfolio demo |
| Secrets | AWS Secrets Manager or SSM Parameter Store | API keys, never hardcoded |
| IaC | AWS SAM or Terraform | strongly recommended for a portfolio piece — shows you can deploy this repeatably, not just click around the console |

---

## 10. Suggested Build Order

1. **S3 bucket + folder structure + lifecycle rules** — foundation first.
2. **Ingest Lambda + Transcribe integration** — get raw audio → transcript working end to end before adding AI.
3. **Summarize Lambda (Claude API)** — structured JSON output, category + urgency classification.
4. **Per-call email Lambda (SES)** — close the loop on the primary use case.
5. **DynamoDB `calls` table + status tracking wired through all stages** — retrofit this early rather than late, since the weekly digest depends on it.
6. **Weekly digest Lambda + EventBridge schedule**.
7. **Error handling, DLQ, CloudWatch alarms** — don't treat this as optional polish; it's the brief's explicit top priority.
8. **IaC (SAM/Terraform) + documentation/handoff guide** — package it so a non-author could deploy and maintain it.

---

## 11. Portfolio / Case Study Framing

- **Problem statement:** Businesses handling call recordings (property management, support, sales) waste hours manually downloading, transcribing, and summarizing calls — with no structured record of urgent issues or unresolved action items.
- **What you built:** A fully automated, event-driven AWS pipeline — S3 trigger → Transcribe → Claude summarization → categorized email alerts → weekly digest — with defensive error handling and no manual steps.
- **Technical highlights to call out:** event-driven serverless architecture (not a single monolithic function), idempotent processing, structured LLM output for reliable downstream formatting, IaC-based deployment, retention policy via S3 lifecycle rules rather than custom cleanup code.
- **Demo tip:** Record a short video dropping a sample audio file into the S3 bucket and showing the resulting email arrive a minute later, plus a second clip showing the weekly digest output — the "trigger to inbox" demo is the single most convincing thing you can show for this kind of infra work, since it's normally invisible.

---

## 12. Originality Note

Built as a generalized, original pipeline design inspired by the category of problem (call recording automation for service businesses), not a copy of any specific company's exact requirements, filenames, or business content. When building, use your own sample audio/test data, your own bucket naming, and your own documentation — this keeps it clearly your independent portfolio work while demonstrating the same technical capability.
