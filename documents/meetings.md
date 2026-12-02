# D3: preparing for a meeting, composed by rule

*Top-tier plan item D3 (roadmap W14's preparation part), built 2026-12-02 on branch
`tt-d3-meetings`.*

## The gap

W00's F1 trials completed 0 of 20. Every piece could be gathered by hand (the agenda, the
decisions, the mail, the reminders), but nothing composed a brief without a model.

## What was built

**`meeting.prepare`** (TOOL, NETWORK, AUTO, HIGH; `capabilities/tools/meetings.py`) composes the
brief by rule from what each source holds. Every line is a fact read from a named source and cited
to it (`[calendar: work.ics]`, `[decision 3]`, `[reminder 5]`, `[mail ID]`). No model reads any of
it.

| Part | Where it comes from |
|---|---|
| **The meeting** | The registered `.ics` files, and Google Calendar when it is connected, at its local time. Cancelled and declined events are never one. It is the one event that day whose title holds the meeting's own words, or that starts at the time said. Two that fit are a question, never a pick; none is said. |
| **The decisions** | The project the words or the title name, else the active one. Current decisions only: a later decision that says "instead of X" (or "rather than", "replaces", "no longer") retires an earlier one holding X's words. |
| **The open issues** | Open reminders naming the project or the meeting first, then the owner's other open reminders ("also open"), up to 8. Nothing open is left out by a guess at relevance. |
| **The mail** | The newest message matching the meeting's own words, read in full. Others matching are never opened. |

**The words (`core/meetingwords.py`):** "prepare me for", "get me ready for", "brief me for", "an
agenda for", "what should I know before", followed by a meeting named with a possessive, the
article, a day or a time.

- Never advice ("how do I prepare for a job interview").
- Never a deck ("prepare a presentation").
- Never research ("write a brief on X").
- Never the morning briefing ("brief me").

**The check (`meeting_brief_holds`)** reads every source again: each line names its source, a cited
decision is still current, a cited reminder still open, and the cited mail is the one shown.

**Not built:** a standalone listing of a day's Google Calendar events. `calendar.agenda` stays
`.ics` only, since declaring it networked would hide it offline; the brief reads Google itself.

## Measured

| What | Result |
|---|---|
| **F1 trials** (`eval/results/workflow-trials-v12.json`) | **17 of 20 complete, 0 of 17 claims false** (was 0 of 20). The 3 not completed: the meeting not in the calendar (said), two meetings that fit (asked which), and a calendar question nothing reached (as before). F2-F5 unchanged. |
| **Golden v97** | Routing 96.6% (1,143/1,183), false dispatch 0.0%, 0 wrong. `mtg-01..05` dispatch; a talk, the last meeting's notes, advice and an industry question stay out. |
| **Latency** (AC) | The rule's own work p50 5.6 ms, p95 7.2 ms. Live it adds Google's Calendar read (387 ms) and `gmail.read` (1.25 s). |

**Two measurement changes, both stated:**

- **The mail:** the F1 check reads the set of messages opened in full, not the count of reads.
  The brief may reread the message the owner already read.
- **The decisions:** when a brief exists, the decisions are judged from the brief, the
  deliverable. The owner's earlier `project.decisions` step lists the whole log, as a log
  listing does.

These are fixture trials, never the owner's daily success rate.
