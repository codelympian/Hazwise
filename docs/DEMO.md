# Recording the Hazwise demo

A script for a 2–3 minute screen recording. It shows the four things that set Hazwise apart from a PDF chatbot: cited answers that decline when evidence is missing, reviewed incident extraction, rule-based risk findings, and measured results.

## Preparing the recording

Do these steps before you start recording.

1. Use a real model, so answers aren't labelled `[MOCK]`. In `.env`, set:

   ```bash
   LLM_PROVIDER=anthropic
   LLM_MODEL_STRONG=claude-sonnet-5-5
   LLM_MODEL_FAST=claude-haiku-5-5
   ANTHROPIC_API_KEY=<your key>
   ```

   Then restart the backend: `docker compose up -d api worker`. The whole demo costs a few cents.
2. Make sure the incidents were extracted by the real model: `make extract ARGS=--force` (about $0.07 with Haiku). Wait until the worker log goes quiet.
3. Start the production frontend, which is faster than the dev server on a laptop: `cd frontend && pnpm build && pnpm start`.
4. In a private browser window at 1440 × 900, open http://localhost:3000 and sign in as `engineer@kestrel.example`.
5. In a second private window, sign in as `reviewer@kestrel.example`.
6. Open the Assistant once and ask any question, so the models are warm and the first answer on camera isn't slow.
7. Close notifications and hide bookmarks. Zoom the browser to 110% so text reads well in the video.

## Running the demo

### 0:00–0:20 Overview: the problem

**Show:** the Overview page as the engineer.

**Say:** "Hazwise helps HSE teams use what's buried in their safety documents: incident reports, procedures, permits. It answers questions with citations, turns reports into a reviewable incident library, and flags dangerous combinations of work before a job starts. All the data here is synthetic, and every AI output is advisory."

Point at the document tiles (all ready), the recent incidents and the SYNTHETIC labels.

### 0:20–1:00 Assistant: cited answers, and knowing when to decline

**Show:** Assistant. Click the suggested question **"What are the gas testing requirements before confined space entry?"**

**Say:** "Search combines meaning and exact words, which matters for jargon like H2S and LEL, then a small local model reorders the best matches. Every claim cites a source."

Click a citation chip. The evidence panel opens. Click **Open in document** to show the passage in the source document.

**Then ask:** "What is the noise exposure limit for the cooling tower area?"

**Say:** "None of the documents covers this, so Hazwise says there's insufficient evidence instead of inventing an answer. Citations are checked by code after generation: an uncited claim never reaches the saved answer."

### 1:00–1:35 Incident Library: extraction with evidence

**Show:** Incident Library. Use the **All types** filter to pick a fire or gas release and open an incident.

**Say:** "A model extracts these fields from the reports, but the confidence isn't the model's opinion. Each field carries a quote, and code checks that the quote is really in the source."

Point at a field's quote and confidence badge, then scroll to **Similar incidents** and read one reason, for example "same activity: hot work".

**Say:** "Reviewers can correct any field. The original extraction is kept for evaluation."

### 1:35–2:30 Job Risk Analysis: rules first, model second

**Show:** Job Risk Analysis → **New assessment**. Enter a short title, then add two activities in the **same zone** at **overlapping times**:

- "Welding repair on the pipe rack" (zone `Unit 3`, any one day, 08:00–12:00)
- "Diesel transfer to the generator" (zone `Unit 3`, the same day, 09:00–11:00)

The **Start** and **End** fields take a date and a time.

Confirm both mappings (hot work, fuel transfer). Skip to **Run analysis** and run it.

Point at **Why it was flagged**: "same zone met: both in 'Unit 3'; same time met: overlap 09:00-11:00", in your timezone.

**Say:** "The LLM doesn't decide whether a risk exists. A deterministic rule engine does: hot work near a fuel transfer, same zone, overlapping time. The rule, the matrix score and why it fired are all data."

On **Findings**, open the top finding and expand **Why it was flagged**. Then show the score, the evidence (a past incident with the same hazard) and the proposed controls.

**Say:** "The model only writes the explanation from this evidence, with citations, and can suggest extra risks, which are labelled AI-suggested and need a reviewer."

Submit for review. Switch to the reviewer window, open the assessment, accept the findings and sign off. Show the audit trail.

**Say:** "Sign-off needs a second person, and every action is in the audit log."

### 2:30–2:50 Results: measured, not claimed

**Show:** the README's results table on GitHub.

**Say:** "Every AI component is evaluated: retrieval recall, answer faithfulness and citations, extraction accuracy, and risk detection with false-positive traps. The numbers are published with their caveats: the data is synthetic, so they're likely optimistic."

### 2:50–3:00 Close

**Say:** "Hazwise is decision support. It never says a job is safe. The code, the evaluation and every design decision are in the repository."

## After recording

- Trim pauses while answers stream or the analysis runs.
- Add captions if you can; many reviewers watch muted.
- Upload the video and put its link in the README's first section.
- Set `LLM_PROVIDER=mock` again in `.env` if you don't want later local use to cost money.
