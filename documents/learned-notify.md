# Learned notification timing: built, in shadow (top-tier F1, 2026-12-06)

**The question.** W08's notification policy decides by rules when a notice is said: pause, quiet
hours, focus, caps, the digest. Inside what the rules allow, some notices are still unwelcome at
the moment they come (a routine notice during focused work). F1 learns, from what the owner did
with past notices, which routine notice to hold for the digest instead of saying it now.

**What was built** (`core/notifylearn.py`, `core/attention.py`, `memory/attention.py`,
`vesper attention learn [status|train|on|off]`):

- **Asked only after the rules said "now"**, and never for an urgent kind (the owner's typed
  urgency list): the model can only hold a notice back, never say one the rules held, never bypass
  pause, quiet hours, focus or a cap.
- **Features** (numbers only, never a notice's words): the kind (one-hot over `attention.KINDS`),
  the hour (sine and cosine), weekend, notices delivered in the last hour, minutes since the last
  notice of the same kind.
- **Decision**: a logistic regression's probability that the notice will be acted on; below
  `HOLD_BELOW` (0.2) it would hold. **Exploration and propensity** (the `ml-training` rule for
  anything trained on its own outcomes): with probability `EPSILON` (0.05) the opposite is done,
  and the propensity of what was done is logged at decision time.
- **Decided once per notice**, logged in the notice's `learned_json` (p, would_hold, hold,
  propensity, explored, mode, the features). A held notice waits until `created + digest_minutes`
  and then goes out with the digest: the hold delays, never drops.
- **Labels by rule**: the owner's explicit feedback first (`useful`, `too-frequent`), else whether
  a following capability of that kind (`FOLLOW_UPS`) ran within 30 minutes of the notice, read from
  the trace store (content-free columns).
- **Training** (`vesper attention learn train`): Newton's method with L2, each example weighted
  1/propensity (IPS); a time-ordered 70/30 split; saved as JSON (`data/attention/learned.json`,
  never a pickle) with its feature names, refused if they differ.
- **The gate** before it may act: at least 200 labelled notices, precision of a hold >= 0.9,
  notices wanted but held <= 0.1 on the later 30%, ECE reported. `learn on` refuses until the
  gate passed.
- **Mode `shadow` by default** (`learned` in the attention policy): every decision is logged as
  if it acted, nothing is held. `on` is typed only, after the gate.

**Measured.** 18 tests (features, IPS weighting, the gate both ways, shadow holds nothing, an
urgent kind never asked, a held notice released at the digest time, labels from feedback and from
traces). On the owner's store: 43 notices in 21 days and no explicit feedback, so the gate's 200
labels are months away at today's rate; it stays in shadow and logs propensities from today, which
is what makes a later fit unbiased.

**Not built.** Any notice held on a model's word before the gate passes; a learned reason shown
to the owner (the digest says "held for your digest", never why).
