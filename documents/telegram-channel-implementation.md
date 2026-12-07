# The Telegram channel: running handover

The plan is `documents/telegram-channel-plan.md` (decisions TG1-TG20, phases T0-T9, the owner's yes
of 2026-12-06 with the design delegated). Read it first, then this. One branch and one pull request
per phase, stacked until the one before merges.

**Off until the owner types it.** The bot token, `vesper telegram setup`, `bind` and `on` are the
owner's steps; no session does any of them.

| Phase | Branch | State |
|---|---|---|
| T0 One chat adapter | `tg-t0-adapter` | built (2026-12-07) |
| T1 Words in, words out | | next |
| T2-T9 | | not started |

## T0. One chat adapter (2026-12-07)

`core/chatchannel.py` holds what every chat channel shares, moved out of `core/signalchannel.py`:

- `handle(session, Inbound, channel) -> Reply`: one message through `run_in_session` at the
  channel's entry point. It never pre-approves and never names a surface (`safety/confirm.SURFACES`
  decides by entry point).
- `share(row, reply, gate)`: why a reply stays on the laptop, or "".
- `Confirm(ask)` and `Choose(ask)`: the gate's question and a close call as a `Question`: its words,
  its `choices` (a button's label and the words a press stands for), and `typed`, the same question
  with how to answer by typing. Anything but a yes is a no; what always asks is never asked.
- `reply_text(outcome, max_chars)`.

Signal is now `signalchannel.Notes` on top of it, always asking with `question.typed`. Admission,
the switch, the rate limit, signal-cli and the echo guard stay Signal's own.

**Evidence.** Signal's tests pass unchanged. The old and new code were run side by side over 514
real gate decisions (every capability, as the rules' choice and as a model's, with one and nine
things sent): 0 questions or answers differ. No routing code changed; golden v100: 1,170 of 1,210 routed right, 0 wrong,
false dispatch 0.0%, as recorded before it.

**Smaller than the plan's sketch, on purpose.** `Features`, `SharePolicy`, a heard entry point and
`Reply`'s buttons and files are added by the phase that first reads them (T1, T2, T5, T6), so
nothing is in the adapter that no channel uses.

**For T1 to decide.** When a request's row cannot be read back, `share` judges the reply's words
alone (Signal's behaviour, kept). Signal is end-to-end encrypted and Telegram is not, so T1 should
refuse there instead, except for a queued job, which has no row yet and whose reply is vesper's own
sentence.
