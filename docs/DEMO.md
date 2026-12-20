# Recording the Hazwise demo

A script for a 2½-minute screen recording, aimed at people who aren't AI engineers: recruiters, hiring managers and HSE professionals. It follows one person planning one job, and shows how Hazwise helps at each step. Technical detail stays out of the narration; it lives in the README and docs for anyone who wants it.

**The story in one line:** a maintenance planner is about to book two jobs that once caused a fire, and Hazwise catches it before work starts, using the company's own past reports.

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
4. **Turn off technical details.** The demo logins show the model, tokens and cost under each answer, and the chunk list on documents. In Settings, switch **Show technical details** off for both demo accounts used below. Viewers should see what a real user sees.
5. Use dark mode, 1440 × 900, browser zoom 125%. Close notifications and hide bookmarks.
6. In a private window, sign in as `engineer@kestrel.example`. In a second private window, sign in as `reviewer@kestrel.example`.
7. Open the Assistant once and ask any question, so the first answer on camera isn't slow. Then start a new chat.
8. Check that the hot work and fuel transfer analysis below finds a past incident as evidence. If it doesn't, pick the pair of activities that does, and adjust the narration.

## Running the demo

Speak slowly and plainly. Every line below should make sense to someone who has never heard of RAG. Pause on each result for a second or two before moving on.

### 0:00–0:20 The hook

**Show:** the Overview page as the engineer. Hover over the recent incidents.

**Say:** "Most serious accidents have happened before, somewhere in a company's own files. The lessons are in old incident reports and procedures, but when the next job is planned, nobody has time to dig through hundreds of PDFs. Hazwise reads them for you."

**Caption:** *The lessons are already in your reports. Hazwise finds them.*

### 0:20–0:55 Ask a question, see where the answer comes from

**Show:** Assistant. Click the suggested question **"What are the gas testing requirements before confined space entry?"**

**Say:** "Say I'm planning work inside a tank. I can just ask. The answer comes from our own procedures, and every point has a number I can click."

Click a citation. The evidence panel opens. Click **Open in document**.

**Say:** "It takes me straight to the passage in the original document, so I never have to take the AI's word for it."

**Caption:** *Every answer shows its source.*

### 0:55–1:15 When it doesn't know, it says so

**Ask:** "What is the noise exposure limit for the cooling tower area?"

**Say:** "None of our documents covers this. Instead of making something up, Hazwise tells me it doesn't have the evidence. In safety work, a confident wrong answer is worse than no answer."

**Caption:** *No evidence, no answer.*

### 1:15–2:05 The main event: catching a dangerous combination before work starts

**Show:** Job Risk Analysis → **New assessment**. Enter a short title, then add two activities in the **same zone** at **overlapping times**:

- "Welding repair on the pipe rack" (zone `Unit 3`, any one day, 08:00–12:00)
- "Diesel transfer to the generator" (zone `Unit 3`, the same day, 09:00–11:00)

Confirm both mappings. Run the analysis. Trim the waiting time in editing.

**Say, while entering the jobs:** "Now I'm planning next week's work: a welding repair, and a diesel transfer in the same area that morning. On their own, both are routine."

**Say, when the findings appear:** "Together, they're not. Hazwise flags welding sparks near a fuel transfer, in the same place at the same time, and rates it high risk."

Open the top finding. Point at **Why it was flagged**, then the past incident in the evidence.

**Say:** "It shows exactly why: same area, overlapping hours. And it shows a past incident at our own sites where this happened before. It suggests controls, but they're proposals, not decisions."

**Caption:** *Same place, same time: flagged before work starts.*

### 2:05–2:20 A person always signs off

Submit for review. Switch to the reviewer window, open the assessment, accept the findings and sign off. Show the audit trail briefly.

**Say:** "A second person reviews it and signs off, and every step is recorded. Hazwise supports the decision; people make it."

**Caption:** *AI flags it. People decide.*

### 2:20–2:30 Close

**Show:** the signed-off assessment.

**Say:** "Hazwise: the lessons from past incidents, in front of the people planning the next job. It never says a job is safe; it makes sure the right questions get asked."

**Caption:** *Hazwise. Lessons learned, before the next job.*

## Words to avoid in the narration

Use the plain version on the right. The technical terms are fine in the README and in interviews, not in the video.

| Avoid | Say instead |
|---|---|
| hybrid retrieval, vector search, embeddings | "it searches your documents" |
| citations are checked by code | "every point links to its source" |
| deterministic rule engine | "fixed safety rules, not the AI, decide what gets flagged" |
| LLM, the model | "the AI" |
| extraction, schema, confidence score | "it reads each report and pulls out the key facts, with the quote they came from" |
| 5×5 risk matrix | "rates how serious it is" |
| recall, faithfulness, Recall@10 | "in testing, it never made up a fact" |
| synthetic corpus | "practice data", or leave it to the caption |

## After recording

- Trim every wait while answers stream or the analysis runs.
- Add the captions above; many viewers watch muted.
- Keep it under 3 minutes. If it runs long, cut the sign-off section to one sentence first.
- Upload the video (YouTube unlisted works well) and put its link in the README's first section.
- Turn **Show technical details** back on for the demo accounts, and set `LLM_PROVIDER=mock` again in `.env` if you don't want later local use to cost money.
