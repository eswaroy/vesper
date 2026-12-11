"""The CapabilitySpec: one contract for everything executable (plan section 1).

Classes differ only in their handler. Adding a capability means adding a file; it
never means editing the router. That only holds if the contract is validated hard
at load time, so this module refuses a malformed spec instead of letting it fail
later inside the executor.

**Every check here is structural.** Nothing in this module imports a handler,
touches the filesystem, or runs a capability — that is the loader's job
(``loader.resolve_entrypoint``, ``loader.check_fixtures``). Keeping parsing pure
means specs can be validated in CI on a machine that has none of the tools
installed.

Validation reports *every* problem in a spec at once. Fixing one field at a time
across a dozen load failures is the kind of friction that stops people writing
specs, and the whole design depends on specs being cheap to add.
"""

import functools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Self

from vesper.core.enums import Sensitivity, SideEffectLevel
from vesper.core.gitwords import GATES as _GITHUB_GATES


class CapabilityClass(StrEnum):
    """How the capability executes. The only thing that changes the handler shape."""

    TOOL = "TOOL"  # deterministic code
    ACTION = "ACTION"  # OS and application operations, Windows-native
    MODEL = "MODEL"  # a generative tier
    COMPOSITE = "COMPOSITE"  # a plan over other capabilities; has steps, not a handler


class Status(StrEnum):
    """Lifecycle. Only ACTIVE capabilities are resolvable (plan section 15)."""

    ACTIVE = "ACTIVE"
    DEGRADED = "DEGRADED"  # smoke test failed or preconditions failed repeatedly
    DEPRECATED = "DEPRECATED"  # loadable for existing plans, excluded from new matches
    QUARANTINED = "QUARANTINED"  # factory output pending review; never resolvable


class Confirmation(StrEnum):
    """Whether the safety gate asks before executing (plan section 22)."""

    AUTO = "AUTO"
    CONFIRM = "CONFIRM"
    ALWAYS_CONFIRM = "ALWAYS_CONFIRM"  # and never remembered, for irreversible work


RESOLVABLE_STATUSES = frozenset({Status.ACTIVE})

# A precondition is one mapping of name -> argument. Unknown names are refused at load
# rather than ignored at runtime, because an ignored precondition is a silent hazard.
PRECONDITION_TYPES: Mapping[str, type | tuple[type, ...]] = {
    "file_exists": str,
    "dir_exists": str,
    "binary_available": str,
    "disk_free_mb": int,
    "network_available": bool,
    "secret_available": str,
    # A long-running local service the capability needs (core/services.py). Checking it
    # starts it when it is not running: that is the whole point of the precondition.
    "service_available": str,
}

SCHEMA_TYPES = frozenset({"string", "integer", "number", "boolean", "array", "object", "file"})

# Format hints drive the rules layer of parameter extraction: a literal path or URL in
# the request is extracted by regex before any model runs (plan section 16).
SCHEMA_FORMATS = frozenset({"file-path", "dir-path", "glob", "url", "date", "duration"})
# Where a parameter's value comes from when a person types a bare request. Absent, the
# extractor infers a rule from `format` and `enum`; naming one is for the cases no
# inference can reach — the whole request text, or the directory the person is in.
# `folder_in_request` also accepts a Windows known folder named in words ("my downloads");
# `choice_in_request` reads an enum value written as a phrase ("by type and date").
# `term_in_request` is what to look for: a quoted phrase, or the words after "mentions",
# "named", "for" and the like. `url_in_request` is one web address written out (inferred
# from `format: url`); two are a question. `paper_in_request` names one paper: an arXiv id or
# address, a DOI, or a PDF's address. `app_name_in_request` is an installed application named
# anywhere in the words, matched like a choice but against the live catalog (app.open),
# never a closed enum — a name nothing installs is refused later, by the plan.
SCHEMA_SOURCES = frozenset(
    {
        "request_text",
        "communication_in_request",
        "commitment_in_request",  # W07: core/commitmentwords.parse, one capability and its values
        "figures_in_request",  # W09: core/docwords.parse, one capability and its values
        "learning_in_request",  # W16: core/learnwords.parse, one capability and its value
        "humanize_in_request",  # P8: core/humanizewords.parse, one capability
        "build_in_request",  # P10: core/buildwords.parse, one capability and its values
        "knowledge_in_request",  # P2: core/knowledgewords.parse, one capability and its valuess
        "brief_in_request",  # W10: core/briefwords.asked, a research brief's topic and window
        "experiment_in_request",  # W11: explicit ids and owner paths
        "working_directory",
        "path_in_request",
        "format_in_request",
        "folder_in_request",
        "choice_in_request",
        "term_in_request",
        "topic_in_request",  # what a composed document is about: quoted, or after "about"/"on"
        "query_in_request",  # what to search for: quoted, or after "for"/"about"/"on"
        "repo_id_in_request",  # an owner/name, written or read from a github/huggingface address
        "url_in_request",
        "paper_in_request",
        "existing_path_in_request",  # a file or folder that is there: written, or "my downloads"
        "file_to_phone_in_request",  # telegram.send_file: "send me report.pdf" (core/sendwords)
        "new_path_in_request",  # a folder or file to be created: written out, or name + folder
        "content_in_request",  # the text to write: quoted, or after "saying" / "containing"
        "post_in_request",  # a public post's words: pasted after a blank line, quoted, or after ":"
        "ui_target_in_request",  # the control to press: "click the Blank workbook"
        "ui_app_in_request",  # the app named ("in excel"); "" means the app in front
        "typed_text_in_request",  # what to type: quoted, or after "type" up to "in <app>"
        "office_app_in_request",  # workbook/excel, document/word, presentation/powerpoint
        "appended_text_in_request",  # text to add to a document: quoted, or before "to <file>.docx"
        "replace_find_in_request",  # the text to look for in "replace X with Y in <file>.docx"
        "replace_with_in_request",  # the text that takes its place
        "cell_in_request",  # one cell such as B3 (not a sheet called Q1, not a formula's own)
        "range_in_request",  # a range such as A1:C10, or one cell
        "sheet_in_request",  # "on sheet Budget", "in the Sales tab"
        "total_column_in_request",  # xlsx.add_total: a total asked for, the column it names
        "value_in_request",  # what to put in a cell: quoted, a formula, or after "to"
        "app_name_in_request",  # an installed application, named anywhere: curated or live
        "app_object_in_request",  # the whole object of "forget X" / "add X back": one application
        "fact_in_request",  # what to remember: everything after an explicit "remember that"
        "reminder_in_request",  # a reminder's words: after "remind me to", "add a task:" (rules)
        "due_in_request",  # its due time, only as the words state it (memory/reminders.py)
        "place_in_request",  # or, instead, a place: "when I get home" (memory/reminders.py)
        "reminder_ref_in_request",  # which reminder: "reminder 3", or the words naming it
        "web_query_in_request",  # web.search: the words after "search the web for", "google"
        "reference_in_request",  # reference.lookup: a trusted source named, or "the word X"
        "reference_source_in_request",  # which wired source the words name, else ""
        "event_title_in_request",  # gcal.create_event: the event's name (core/eventwords.py)
        "event_start_in_request",  # its start, only as the words state it
        "event_minutes_in_request",  # its length: "for 30 minutes", "from 1pm to 2:30pm"
        "attendees_in_request",  # email addresses written in the request, never a name
        "event_to_move_in_request",  # gcal.move_event: the words naming the event
        "new_time_in_request",  # its new time, as written after the last "to"
        "event_to_cancel_in_request",  # gcal.cancel_event: the words naming the event
        "mail_query_in_request",  # gmail.search: a Gmail query from the words (core/mailwords)
        "mail_read_in_request",  # gmail.read: the query whose newest message is read
        "draft_to_in_request",  # gmail.draft: written addresses only, draft words only
        "draft_subject_in_request",
        "draft_body_in_request",
        "send_draft_in_request",  # gmail.send: "send draft 3", "send it to ..."
        "send_to_in_request",  # gmail.send: written addresses only, send words only
        "send_subject_in_request",
        "send_body_in_request",
        "compose_to_in_request",  # mail.compose: who it is for, if the words say (2026-10-10)
        "draft_ref_in_request",  # mail.show_draft/.revise: "draft 2", "the draft", "it" after one
        "email_brief_in_request",  # mail.compose: an email asked for, none of its words given
        "trigger_in_request",  # triggers.*: which trigger the words name, by its id's own words
        "own_models_in_request",  # models.list: words about vesper's own models
        "briefing_in_request",  # briefing.give: words asking what happened while away
        "wishes_in_request",  # gaps.list: words about the wish list or what vesper could not do
        "factory_in_request",  # factory.proposals: what the capability factory holds
        "trigger_words_in_request",  # triggers.list: the words say trigger or automation
        "reminder_words_in_request",  # reminders.list: the words say reminder, task or to-do
        # browser.* (2026-10-16, core/browserwords.py)
        "site_in_request",  # browser.open_url: an address written out, or a site by name
        "result_query_in_request",  # browser.open_result: words whose first result opens
        "settings_page_in_request",  # settings.open: a Windows settings page by name
        "app_search_in_request",  # app.search: Spotify's or the Store's own search
        "app_search_query_in_request",  # its words
        "app_search_play_in_request",  # "play X on spotify": play is the next step
        "system_control_in_request",  # system.control: Bluetooth, Wi-Fi, volume, ...
        "system_action_in_request",  # on, off, up, down, set, mute, play_pause, ...
        "system_level_in_request",  # a level 0-100, else -1
        # browser.act (2026-10-24, core/pagewords.py): one step on the page in front
        "page_step_in_request",  # result, click, type, tab, back, forward or scroll
        "page_target_in_request",  # the element's or the tab's name
        "page_place_in_request",  # a result's place; -1 for the last
        "page_text_in_request",  # what to type, as said
        "page_submit_in_request",  # "... and press enter"
        "page_direction_in_request",  # up, down, top or bottom
        "page_site_in_request",  # "on amazon"
        "page_browser_in_request",  # "in chrome"
        "page_new_tab_in_request",  # "in a new tab"
        "browser_task_in_request",  # browser.task: several steps in the browser (webtaskwords)
        "routine_in_request",  # routine.run: a routine by name (core/routinewords.py)
        "browser_query_in_request",  # browser.search: words asked for in the browser or YouTube
        "search_engine_in_request",  # google unless the words say bing, duckduckgo or youtube
        "browser_in_request",  # "in chrome", "in edge"; else the owner's default browser
        "page_in_request",  # browser.read_page: the words ask for the page open in the browser
        "page_summary_in_request",  # browser.summarize: a summary of the page open in the browser
        # kaggle.* (2026-10-16, core/kagglewords.py)
        "kaggle_run_in_request",  # kaggle.run: a verb that starts work, Kaggle, and a notebook
        "kaggle_status_in_request",  # kaggle.status: how my (kaggle/training) run is doing
        "kaggle_quota_in_request",  # kaggle.quota: the GPU time left on Kaggle
        "accelerator_in_request",  # "on a T4", "P100", "on the CPU"; else Kaggle's default GPU
        "kaggle_run_name_in_request",  # "my finetune run" -> finetune; "" is the latest
        # code.* hand-overs to a coding agent (2026-10-16, core/agentwords.py)
        "coding_task_in_request",  # code.delegate: the work, when the words name the agent
        "agent_result_in_request",  # code.agent_result: what the agent did
        "agent_apply_in_request",  # code.apply_agent_changes: take the agent's work
        # research.* and arxiv.search 1.2.0 (2026-10-17, core/researchwords.py)
        "research_asked_in_request",  # research.digest: what is new on what is followed
        "research_topics_in_request",  # research.topics: what is followed
        "follow_in_request",  # research.follow: a topic's words, or owner/name for releases
        "unfollow_in_request",  # research.unfollow: what to stop following
        "newest_in_request",  # arxiv.search: "newest" when the words ask for recent work
        # gh.* and repo.secrets_scan (2026-10-17, core/ghwords.py)
        "ci_in_request",  # gh.ci_status: how a repository's CI is doing
        "ci_watch_in_request",  # gh.ci_watch: be told when the run going now ends
        "prs_in_request",  # gh.pull_requests: open pull requests, or mine to review
        "notes_in_request",  # gh.release_notes: a release's notes
        "scan_in_request",  # repo.secrets_scan: keys committed in a local repository
        "branch_in_request",  # "branch main", "the dev branch"; else every branch
        "tag_in_request",  # a release's version ("v0.12.0"); else the latest
        "pr_scope_in_request",  # review (waiting for my review), mine, or a repository's
        # mcp.call (2026-10-17, core/mcpwords.py)
        "mcp_server_in_request",  # the MCP server named, with its tool and the word "mcp"
        "mcp_tool_in_request",  # the tool named
        "mcp_text_in_request",  # the words for the tool's one text parameter
        # project.* (2026-10-17, core/projectwords.py)
        "project_name_in_request",  # project.switch: the project named with the word "project"
        "decision_in_request",  # project.log_decision: only "log a decision: ...", "decision: ..."
        "decision_project_in_request",  # "record a decision for atlas: ..."; else the active one
        "inbox_capture_in_request",  # inbox.add: "keep this idea: ...", never "add a task"
        "inbox_asked_in_request",  # inbox.list: says ideas or captures; "my inbox" is Gmail's
        "project_decisions_in_request",  # project.decisions: the decisions kept asked for
        "standup_in_request",  # project.standup: a standup asked for
        "project_current_in_request",  # project.current: which project, the projects kept
        "project_ref_in_request",  # "for the atlas project", "project atlas"; else the active one
        "decisions_about_in_request",  # "decisions about embeddings"; else every decision
        "search_folder_in_request",  # fs.search 1.1.0: folder_in_request, or "in my project"
        # evals.results (2026-10-17, core/evalwords.py)
        "evals_asked_in_request",  # how an eval run of the owner's went, asked for
        "eval_name_in_request",  # "the support-bot evals"; else the latest run
        # the dataset and model toolbox (2026-10-17, core/datawords.py)
        "dataset_question_in_request",  # data.inspect: a dataset file named and asked about
        "split_in_request",  # data.split: "split" and a dataset file named
        "split_ratios_in_request",  # "90/10", "80/10/10", "20% test"; else 90/10
        "data_format_in_request",  # data.convert: a dataset format other than the file's own
        "tokenizer_in_request",  # "for qwen", "with gemma's tokenizer"; else an estimate
        "memory_question_in_request",  # ml.memory_estimate: will it fit, how much memory
        "model_size_in_request",  # "qwen3 8b", "70b", "mixtral 8x7b"
        "train_method_in_request",  # inference, full, lora, qlora, or train (all three)
        "precision_in_request",  # "4-bit", "int8", "fp16", "bf16", "fp32"
        "gpu_in_request",  # "t4", "rtx 4090", "24gb", "on kaggle", "my gpu"
        "context_tokens_in_request",  # "8k context", "seq 2048"
        "batch_in_request",  # "batch 4"
        "hf_dataset_in_request",  # hf.dataset_info: owner/name with the word dataset
        # free time and focus time in Google Calendar (2026-10-17, core/slotwords.py)
        "free_time_in_request",  # gcal.free_slots: when the owner is free, with a time
        "meeting_in_request",  # meeting.prepare: a meeting on the calendar to prepare for (D3)
        "analysis_in_request",  # data.analyze: a computed answer from a named data file (D2)
        "focus_in_request",  # gcal.block_focus: focus time or deep work, blocked
        "time_window_in_request",  # "tomorrow morning", "next week", "between 2pm and 5pm"
        "slot_minutes_in_request",  # "a free hour", "30 minutes"; else 30
        "focus_minutes_in_request",  # "2 hours of focus time"; else an hour
        "free_at_in_request",  # "am I free at 3pm tomorrow": one moment
        "focus_start_in_request",  # "block focus time tomorrow at 9am": that time
        "focus_title_in_request",  # "Deep work" when said, else "Focus time"
        # sorting the inbox (2026-10-17, core/triagewords.py)
        "triage_in_request",  # gmail.triage: sort, triage or summarise the inbox or its mail
        "from_mail_in_request",  # reminders.from_mail: reminders and the action items together
        "triage_items_in_request",  # "action items 1 and 3"; else all of them
        "tasks_sync_in_request",  # tasks.sync_google: the reminders and Google Tasks in step
        "google_tasks_named_in_request",  # reminders.create 1.5.0: the words name Google Tasks
        # the browser extension at its fullest (2026-11-21, documents/browser-extension.md)
        "tabs_tidy_in_request",  # browser.tabs_tidy: duplicates or a site's tabs closed, grouped
        "tabs_save_in_request",  # browser.tabs_save: the open tabs kept under a name
        "tabs_open_in_request",  # browser.tabs_open: a saved set of tabs opened again
        "watch_in_request",  # web.watch: a written address watched for a change or a price
        "unwatch_in_request",  # web.unwatch: a watch stopped by its number or its address
        "watches_in_request",  # web.watches: the pages watched
        "browsing_recall_in_request",  # browser.recall: a page read before, from browsing memory
        "order_in_request",  # orders.propose: a schedule and a request said as asked now
        "orders_in_request",  # orders.list: the standing orders kept
        "mode_in_request",  # mode.switch: a mode that exists, or off (core/modes.py)
        "mode_question_in_request",  # mode.current: which mode vesper is in
        "order_stop_in_request",  # orders.stop: one stopped by its number
        # git and GitHub (2026-11-27, core/gitwords.py): one capability and its values
        "github_in_request",
    }
)
# How an output field reads when a person is shown the result. A capability whose
# answer is prose, facts and suggested commands should not be printed as a dict dump.
# `changes` and `skipped` are an ACTION's applied and skipped changes (Phase 2); `hidden`
# is bookkeeping a person need not read, such as where the undo journal lives.
SCHEMA_DISPLAYS = frozenset(
    {
        "results",  # search listings: title, link, one line of detail (Phase 3)
        "canvas",  # one picture of core/canvas.KINDS, checked there, drawn by the page
        "paragraph",
        "statements",
        "sources",  # the passages of a file an answer rests on, numbered as cited (file.ask)
        "commands",  # shown, never run: what would fix a problem (env.diagnose_error)
        "asks",  # what the person can say next: buttons that ask it, through the gate (2026-11-27)
        "changes",
        "skipped",
        "hidden",
        "files",  # a list of paths (fs.search)
        "lines",  # a list of {path, line, text} (fs.search)
        "sections",  # a list of {title, level, page, words} (paper.fetch)
        "opened",  # a list of {target, via} that were opened (app.open)
        "grid",  # a list of rows, each a list of cell values (xlsx.read)
        "posted",  # a list of {url, text} published (social.post_bluesky): cannot be taken back
        "acted",  # a list of {action, target, where, how} done in an application (ui.*)
        "events",  # a list of {day, when, title, location} from a calendar (calendar.agenda)
        "reminders",  # a list of {id, text, due, status, overdue} (reminders.*, 2026-10-09)
        "commitments",  # a list of {id, text, due, status, overdue, detail} (commitments.*, W07)
    }
)

# Which requests a capability is offered for (see Intent.mood).
INTENT_MOODS = frozenset({"any", "instruction", "not_question"})
# Readers of the words that may gate a trigger (``when``, 2026-10-25): the regex is the request's
# shape, the reader whether it names something this machine has ("open camera" is app.open's
# only when an application by that name is installed here). The collision check reads them
# with no installed application at all, so whether the registry loads never depends on the
# machine.
TRIGGER_GATES = frozenset(
    {
        "file_to_phone_in_request",  # telegram.send_file: one file, to the owner (core/sendwords)
        "app_opened_in_request",
        "mode_in_request",  # mode.switch: only a mode that exists (core/modes.py, 2026-11-22)
        "experiment_register_in_request",
        "experiment_start_in_request",
        "experiment_observe_in_request",
        "experiment_compare_in_request",
        "experiment_recipe_in_request",
        "experiment_validate_agent_changes_in_request",
        # W07: each fires only when core/commitmentwords.parse names that very capability
        "commitment_create_in_request",
        "commitment_update_in_request",
        "commitment_list_in_request",
        "commitment_plan_in_request",
        "commitment_book_in_request",
        "commitment_capture_in_request",
        "commitment_decide_in_request",
        "reminder_snooze_in_request",
        # W09: each fires only when core/docwords.parse names that very capability
        "calc_asked_in_request",
        "analysis_asked_in_request",
        "reconcile_asked_in_request",
        "doc_compare_asked_in_request",
        "report_check_asked_in_request",
        "data_analysis_asked_in_request",  # D2: core/analysiswords reads a computed answer
        # W16: each fires only when core/learnwords.parse names that very capability
        "learn_goal_in_request",
        "learn_practice_in_request",
        "learn_answer_in_request",
        "learn_progress_in_request",
        "learn_history_in_request",
        "learn_correct_in_request",
        "learn_adjust_in_request",
        "learn_plan_in_request",
        "learn_schedule_in_request",
        "learn_explain_in_request",
        "learn_material_in_request",
        "learn_paper_in_request",
        # P2: each fires only when core/knowledgewords.parse names that very capability
        "knowledge_add_in_request",
        "knowledge_paper_in_request",
        "knowledge_status_in_request",
        "knowledge_list_in_request",
        "knowledge_remove_in_request",
        "knowledge_search_in_request",
        # P10: each fires only when core/buildwords.parse names that very capability
        "build_start_in_request",
        "build_approve_in_request",
        "build_status_in_request",
        "build_show_in_request",
        "build_answer_in_request",
        "build_stop_in_request",
        "build_apply_in_request",
        "learn_library_in_request",  # P12: core/learnwords.parse names this very capability
        "humanize_lint_in_request",  # P8: core/humanizewords.parse names this very capability
        "humanize_apply_in_request",
        # W10: research.brief fires only when core/briefwords reads a brief
        "brief_asked_in_request",
    }
    # git and GitHub (2026-11-27): each fires only when core/gitwords.parse names that capability
    | frozenset(_GITHUB_GATES)
)
# Sources `intent.needs` may use: they read the request's words alone (no disk, no session),
# so the resolver can ask them within its budget.
NEEDS_SOURCES = frozenset(
    {
        "experiment_in_request",
        "communication_in_request",
        "file_to_phone_in_request",  # telegram.send_file: never "email me" or a summary of a file
        "commitment_in_request",  # W07: only the narrow commitment forms
        "figures_in_request",  # W09: a calculation, or a file's figures asked about by rule
        "learning_in_request",  # W16: only the learning forms, never "machine learning"
        "knowledge_in_request",  # P2: the library named in so many words
        "humanize_in_request",  # P8: only the humanizer's own forms, with a file to work on
        "build_in_request",  # P10: a build named in so many words, by number
        "brief_in_request",  # W10: research.brief: never "find papers on X" alone
        "repo_id_in_request",
        "url_in_request",
        "paper_in_request",
        "format_in_request",
        "total_column_in_request",  # xlsx.add_total: only words that ask to total a column
        # 2026-10-03, ui.click / ui.type_text / office.new_document: offered only when the words
        # press, type or name an Office app (the history showed look-alikes reaching ui.click).
        "ui_target_in_request",
        "typed_text_in_request",
        "office_app_in_request",
        "app_name_in_request",
        "app_object_in_request",  # app.forget, app.allow: the command's whole object
        "fact_in_request",  # memory.remember: only an explicit "remember that ..."
        "reminder_in_request",  # reminders.create: only an explicit "remind me to ..." (2026-10-09)
        "reminder_ref_in_request",  # reminders.complete/.cancel: named by number or by words
        "web_query_in_request",  # web.search: only words that ask to search the web
        "reference_in_request",  # reference.lookup: only words that ask a reference
        "event_title_in_request",  # gcal.*: only words that ask for a calendar change
        "event_to_move_in_request",
        "event_to_cancel_in_request",
        "mail_query_in_request",  # gmail.*: only words that ask for the owner's mail
        "mail_read_in_request",
        "draft_to_in_request",
        "send_to_in_request",
        "draft_ref_in_request",  # mail.show_draft/.revise: a kept draft named, or in focus
        "email_brief_in_request",  # mail.compose: the words say email and give none to send
        "trigger_in_request",  # triggers.enable/.disable/.promote/.demote: one trigger named
        "own_models_in_request",  # models.list: never "which model is best for X"
        "briefing_in_request",  # briefing.give: never a one-word question
        "wishes_in_request",  # gaps.list: never the person's own lists
        "factory_in_request",  # factory.proposals: never advice on tools or a request for code
        "trigger_words_in_request",  # triggers.list: never a list that is not of triggers
        "reminder_words_in_request",  # reminders.list: never "list the steps" (2026-10-16)
        "site_in_request",  # browser.open_url: an address written, or a reviewed site name
        "result_query_in_request",  # browser.open_result: "... and open the first result"
        "settings_page_in_request",  # settings.open: only a settings page named
        "app_search_in_request",  # app.search: only an app's own search
        "system_control_in_request",  # system.control: a switch and what to do
        "page_step_in_request",  # browser.act: never "click X" without the page or browser said
        "browser_task_in_request",  # browser.task: a site or the browser, and two steps or more
        "routine_in_request",  # routine.run: "run my X routine" as the whole request
        "browser_query_in_request",  # browser.search: never "search the web for" (web.search)
        "page_in_request",  # browser.read_page: never "read page 3" or an address to fetch
        "page_summary_in_request",  # browser.summarize: never a file, an address or pasted text
        "kaggle_run_in_request",  # kaggle.run: never "run the tests" or a Kaggle question
        "kaggle_status_in_request",  # kaggle.status: never "how's my job interview going"
        "kaggle_quota_in_request",  # kaggle.quota: never the battery or the month's spend
        "coding_task_in_request",  # code.delegate: never "fix issue 12" without the agent named
        "agent_result_in_request",  # code.agent_result: never "what changed in my repo"
        "agent_apply_in_request",  # code.apply_agent_changes: never "apply this patch"
        "research_asked_in_request",  # research.digest: never "what's new" or a named topic
        "research_topics_in_request",  # research.topics: never "what are my reminders"
        "follow_in_request",  # research.follow: never "follow the instructions"
        "unfollow_in_request",  # research.unfollow: never "stop following me"
        "ci_in_request",  # gh.ci_status: never "is the build of the deck done"
        "ci_watch_in_request",  # gh.ci_watch: never "tell me when dinner is ready"
        "prs_in_request",  # gh.pull_requests: never "how do I open a pull request"
        "notes_in_request",  # gh.release_notes: never "write release notes"
        "scan_in_request",  # repo.secrets_scan: never "search for the word password"
        "mcp_server_in_request",  # mcp.call: never "call mom on whatsapp"
        "project_name_in_request",  # project.switch: never "switch to excel"
        "decision_in_request",  # project.log_decision: never "we decided to take the day off"
        "inbox_capture_in_request",  # inbox.add: never "what is a good idea for dinner"
        "inbox_asked_in_request",  # inbox.list: never "show my inbox", which is Gmail's
        "project_decisions_in_request",  # project.decisions: never "what decisions should I make"
        "standup_in_request",  # project.standup: never "what is a standup meeting"
        "project_current_in_request",  # project.current: never "my github projects"
        "evals_asked_in_request",  # evals.results: never "evaluate 12 times 7" or "what is an eval"
        "dataset_question_in_request",  # data.inspect: never "what is a jsonl file"
        "split_in_request",  # data.split: never "split the bill 50/50"
        "data_format_in_request",  # data.convert: never "convert report.docx to pdf"
        "memory_question_in_request",  # ml.memory_estimate: never "how much ram do I have"
        "hf_dataset_in_request",  # hf.dataset_info: never a model's id
        "free_time_in_request",  # gcal.free_slots: never "my free time" or "free up space"
        "meeting_in_request",  # meeting.prepare: never advice, a deck or a research brief
        "analysis_in_request",  # data.analyze: never a file's shape, a conversion or no file
        "focus_in_request",  # gcal.block_focus: never "block this number"
        "triage_in_request",  # gmail.triage: never "sort my downloads" or a mail search
        "from_mail_in_request",  # reminders.from_mail: never "remind me to call sam"
        "tasks_sync_in_request",  # tasks.sync_google: never "add buy milk to google tasks"
        "tabs_tidy_in_request",  # browser.tabs_tidy: duplicates or a site's tabs closed, grouped
        "tabs_save_in_request",  # browser.tabs_save: the open tabs kept under a name
        "tabs_open_in_request",  # browser.tabs_open: a saved set of tabs opened again
        "watch_in_request",  # web.watch: a written address watched for a change or a price
        "unwatch_in_request",  # web.unwatch: a watch stopped by its number or its address
        "watches_in_request",  # web.watches: the pages watched
        "browsing_recall_in_request",  # browser.recall: a page read before, from browsing memory
        "order_in_request",  # orders.propose: a schedule and a request said as asked now
        "orders_in_request",  # orders.list: the standing orders kept
        "mode_in_request",  # mode.switch: a mode that exists, or off (core/modes.py)
        "mode_question_in_request",  # mode.current: which mode vesper is in
        "order_stop_in_request",  # orders.stop: one stopped by its number
        "github_in_request",  # git.*, gh.*: never "commit to the plan" or "merge two pdfs"
    }
)

MIN_INTENT_EXAMPLES = 3  # the skill asks for 5-10; below three, matching is a coin flip

_ID = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")
_SEMVER = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
_ENTRYPOINT = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*")
_SECRET_NAME = re.compile(r"[a-z][a-z0-9_]*")
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_STEP_ID = re.compile(r"[a-z][a-z0-9_]*")

# Handlers must live where the sandbox allowlist can reach them (safety/sandbox).
SANDBOXABLE_PREFIX = "vesper.capabilities."


class SpecError(ValueError):
    """A spec is malformed. Carries every problem found, not just the first."""

    def __init__(self, source: str, problems: Sequence[str]) -> None:
        self.source = source
        self.problems = tuple(problems)
        listed = "\n".join(f"  - {problem}" for problem in self.problems)
        super().__init__(f"{source}: {len(self.problems)} problem(s)\n{listed}")


class _Problems:
    """Collects validation failures so one load reports all of them."""

    def __init__(self) -> None:
        self.items: list[str] = []

    def add(self, message: str) -> None:
        self.items.append(message)


@functools.cache
def _compiled(regex: str) -> re.Pattern[str]:
    """A trigger's pattern, compiled once (G2, 2026-11-28): vesper has more trigger patterns than
    ``re``'s 512-entry cache, so every request recompiled thousands of them. The same match as
    ``re.search(regex, text, re.IGNORECASE)``."""
    return re.compile(regex, re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Trigger:
    """An exact rule, checked before any embedding (resolution stage 1, <1 ms).

    High precision, low recall by design: a trigger that fires on an ambiguous
    request is worse than no trigger, because it skips the threshold logic.
    """

    regex: str
    # A reader of the words that must also find what it reads (``TRIGGER_GATES``); None: the
    # regex alone decides, as for every trigger before 2026-10-25.
    when: str | None = None

    def __post_init__(self) -> None:
        re.compile(self.regex)  # fail at load, never at match time

    def matches(self, text: str) -> bool:
        if _compiled(self.regex).search(text) is None:
            return False
        if self.when is None:
            return True
        from vesper.core.parameters import found_by

        return found_by(self.when, text)


@dataclass(frozen=True, slots=True)
class Intent:
    """What the capability is for, in the words a person actually uses."""

    description: str
    examples: tuple[str, ...]
    anti_examples: tuple[str, ...] = ()
    triggers: tuple[Trigger, ...] = ()
    # "instruction": a question or a report about this is not a request for it, so the
    # resolver offers the capability only when the request contains an instruction
    # (the side-effect module's mood reader). "not_question": offered unless every clause
    # is a question; a request for text still reaches it ("make a docx out of the notes
    # above" reads as text, "how do I add a table of contents in word" as a question).
    # "any": the default, every request.
    mood: str = "any"
    # True: reachable only as a step of a COMPOSITE, never offered to a request on its own
    # (Phase 3). A MODEL step that writes a deck's markdown must not take "write me a plan".
    step_only: bool = False
    # Parameters the request itself must name before the capability is offered (Phase 3):
    # a lookup of one named thing ("psf/requests") is not offered for "clone the flask repo",
    # which names none. Each must have a text-only rule source (NEEDS_SOURCES).
    needs: tuple[str, ...] = ()
    # Exact rules that keep the capability out of reach (Phase 4): a request matching one is
    # not offered it at all, by trigger or by meaning. For a difference the embedding cannot
    # see ("rename report.pdf to final.pdf" is not a rename by title), stated as a rule.
    anti_triggers: tuple[Trigger, ...] = ()

    @property
    def positive_texts(self) -> tuple[str, ...]:
        """Texts the registry embeds and matches against."""
        return (self.description, *self.examples)


@dataclass(frozen=True, slots=True)
class CostModel:
    """Puts tools, actions and models on one comparable scale (plan section 1)."""

    money_usd: float = 0.0
    latency_ms_p50: int = 0
    latency_ms_p95: int = 0
    runs_local: bool = True


@dataclass(frozen=True, slots=True)
class Handler:
    """The only field that differs by class. COMPOSITE has steps instead."""

    entrypoint: str  # "module.path:function"
    type: str = "python"
    sandbox: bool = False
    timeout_s: float = 120.0

    @property
    def module(self) -> str:
        return self.entrypoint.split(":", 1)[0]

    @property
    def function(self) -> str:
        return self.entrypoint.split(":", 1)[1]


@dataclass(frozen=True, slots=True)
class Step:
    """One node of a COMPOSITE plan. Full orchestration semantics arrive in Phase 3."""

    id: str
    capability: str
    params: Mapping[str, Any] = field(default_factory=dict)
    produces: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SmokeTest:
    """Weekly health check (plan section 25, ``capabilities/smoke.py``): rot caught before you do.

    Either the call and what it must give, or ``skip``: why it cannot be run offline.
    ``params`` may name ``{fixture}`` (the committed fixture), ``{fixture_text}`` (its text),
    ``{scratch}`` (a scratch copy of it) and ``{scratch_dir}`` (an empty scratch folder).
    ``expect``: ``name: value`` is equality on the result; ``name_at_least: n`` a floor on a
    number or a list's length; for ``plan_only``, ``planned: n`` counts the planned changes.
    """

    fixture: str = ""  # repo-relative path to a committed fixture
    expect: Mapping[str, Any] = field(default_factory=dict)
    params: Mapping[str, Any] = field(default_factory=dict)
    http: str = ""  # networked: every HTTP request is answered with this fixture; nothing leaves
    plan_only: bool = False  # an ACTION: plan only, never applied
    skip: str = ""  # why this capability cannot be smoke-tested offline


@dataclass(frozen=True, slots=True)
class CapabilitySpec:
    """One executable capability. Built only through :meth:`from_mapping`."""

    id: str
    version: str
    capability_class: CapabilityClass
    status: Status
    intent: Intent
    input_schema: Mapping[str, Any]
    output_schema: Mapping[str, Any]
    verifier: tuple[str, ...]
    side_effects: SideEffectLevel
    reversible: bool
    confirmation: Confirmation
    cost_model: CostModel
    max_sensitivity: Sensitivity
    requires_network: bool = False
    # "module:function" returning what leaves the machine and where, from the parameters
    # (Phase 2 step 6). Required for every networked capability that has a handler.
    egress: str | None = None
    requires_secrets: tuple[str, ...] = ()
    preconditions: tuple[Mapping[str, Any], ...] = ()
    handler: Handler | None = None
    steps: tuple[Step, ...] = ()
    smoke_test: SmokeTest | None = None
    # Queue it instead of running in the foreground when its measured p95 exceeds this
    # (plan section 24; jobs/queue.py). None: the queue's default threshold.
    async_threshold_ms: int | None = None
    # How to take it back, for a TOOL that keeps something in vesper's own store (a reminder):
    # shown by the gate instead of "it changes nothing" (2026-10-09).
    undo_note: str | None = None
    # Words that name what this capability itself does ("send", telegram.send_file): its declared
    # level stands for them instead of their rule's. Only where the gate asks every time.
    own_signals: tuple[str, ...] = ()
    # What says whether the request this served was met, beyond the output's own checks
    # (W01, verify/goal.py): a total that covers its column, a draft's attachment. Optional.
    goal_checks: tuple[str, ...] = ()
    source: str = "<memory>"  # where it was loaded from, for error messages

    # ------------------------------------------------------------------ views
    @property
    def resolvable(self) -> bool:
        """Can a request reach it? Never a step-only capability, whatever its status."""
        return self.status in RESOLVABLE_STATUSES and not self.intent.step_only

    @property
    def required_params(self) -> tuple[str, ...]:
        return tuple(self.input_schema.get("required", ()))

    @property
    def param_names(self) -> tuple[str, ...]:
        return tuple(self.input_schema.get("properties", {}))

    @property
    def defaults(self) -> dict[str, Any]:
        return {
            name: prop["default"]
            for name, prop in self.input_schema.get("properties", {}).items()
            if "default" in prop
        }

    def allows(self, sensitivity: Sensitivity) -> bool:
        """Whether content at this sensitivity may be given to this capability."""
        order = (Sensitivity.NORMAL, Sensitivity.HIGH, Sensitivity.CRITICAL)
        return order.index(sensitivity) <= order.index(self.max_sensitivity)

    # ------------------------------------------------------------------ parsing
    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], source: str = "<memory>") -> Self:
        """Validate ``data`` and build a spec, or raise SpecError listing every problem."""
        problems = _Problems()
        if not isinstance(data, Mapping):
            raise SpecError(source, ["spec must be a mapping"])

        unknown = set(data) - _SPEC_KEYS
        if unknown:
            problems.add(f"unknown field(s): {', '.join(sorted(unknown))}")

        spec_id = _string(data.get("id"), "id", problems)
        if spec_id and not _ID.fullmatch(spec_id):
            problems.add(f"id {spec_id!r} must look like '<domain>.<verb_object>', lowercase")
        version = _string(data.get("version"), "version", problems)
        if version and not _SEMVER.fullmatch(version):
            problems.add(f"version {version!r} must be semver, e.g. '1.0.0'")

        capability_class = _enum(data.get("class"), CapabilityClass, "class", problems)
        status = _enum(data.get("status", "ACTIVE"), Status, "status", problems)
        side_effects = _enum(data.get("side_effects"), SideEffectLevel, "side_effects", problems)
        # reversible and confirmation have no defaults, for every class: a forgotten
        # field used to mean "reversible, never ask", the least safe reading of silence.
        confirmation = _enum(
            _stated(data, "confirmation", problems), Confirmation, "confirmation", problems
        )

        intent = _intent(data.get("intent"), problems)
        input_schema = _schema(
            data.get("input_schema"), "input_schema", problems, needs_defaults=True
        )
        output_schema = _schema(data.get("output_schema"), "output_schema", problems)
        preconditions = _preconditions(data.get("preconditions", ()), input_schema, problems)
        cost_model = _cost_model(data.get("cost_model", {}), problems)
        verifier = _str_tuple(data.get("verifier", ()), "verifier", problems)
        if not verifier:
            problems.add("verifier must list at least one check (invariant 2)")
        goal_checks = _str_tuple(data.get("goal_checks", ()), "goal_checks", problems)
        if any(not name.strip() for name in goal_checks) or len(set(goal_checks)) != len(
            goal_checks
        ):
            problems.add("goal_checks must name each goal check once, by a non-empty name")

        requires_network = _bool(data.get("requires_network", False), "requires_network", problems)
        reversible = _bool(_stated(data, "reversible", problems), "reversible", problems)
        secrets = _str_tuple(data.get("requires_secrets", ()), "requires_secrets", problems)
        for name in secrets:
            if not _SECRET_NAME.fullmatch(name):
                problems.add(f"requires_secrets: {name!r} must be a lowercase secret name")

        # Default ceiling: anything that leaves the machine is NORMAL-only until the
        # author says otherwise, and a purely local capability may see anything.
        fallback = Sensitivity.NORMAL if requires_network else Sensitivity.CRITICAL
        max_sensitivity = _enum(
            data.get("max_sensitivity", fallback.value), Sensitivity, "max_sensitivity", problems
        )

        properties = input_schema.get("properties", {}) if isinstance(input_schema, Mapping) else {}
        for name in intent.needs:
            source = (properties.get(name) or {}).get("source") or (
                "url_in_request" if (properties.get(name) or {}).get("format") == "url" else None
            )
            if source not in NEEDS_SOURCES:
                problems.add(
                    f"intent.needs: {name!r} must be a parameter read from the words alone "
                    f"({', '.join(sorted(NEEDS_SOURCES))})"
                )

        handler, steps = _executable(data, capability_class, problems)
        egress = _egress(data.get("egress"), requires_network, handler, problems)
        smoke_test = _smoke_test(data.get("smoke_test"), problems)
        async_threshold = data.get("async_threshold_ms")
        if async_threshold is not None and (
            isinstance(async_threshold, bool)
            or not isinstance(async_threshold, int)
            or async_threshold < 0
        ):
            problems.add("async_threshold_ms must be a whole number of milliseconds, >= 0")
            async_threshold = None
        undo_note = _undo_note(data.get("undo_note"), capability_class, side_effects, problems)
        own_signals = _own_signals(data.get("own_signals"), confirmation, problems)

        _cross_field_rules(
            side_effects=side_effects,
            reversible=reversible,
            confirmation=confirmation,
            capability_class=capability_class,
            handler=handler,
            requires_network=requires_network,
            max_sensitivity=max_sensitivity,
            problems=problems,
        )
        if capability_class is not None and side_effects is not None:
            _smoke_rules(
                smoke_test, capability_class=capability_class, side_effects=side_effects,
                requires_network=requires_network, input_schema=input_schema, problems=problems,
            )  # fmt: skip

        if problems.items:
            raise SpecError(source, problems.items)

        return cls(
            id=spec_id,
            version=version,
            capability_class=capability_class,
            status=status,
            intent=intent,
            input_schema=input_schema,
            output_schema=output_schema,
            verifier=verifier,
            side_effects=side_effects,
            reversible=reversible,
            confirmation=confirmation,
            cost_model=cost_model,
            max_sensitivity=max_sensitivity,
            requires_network=requires_network,
            egress=egress,
            requires_secrets=secrets,
            preconditions=preconditions,
            handler=handler,
            steps=steps,
            smoke_test=smoke_test,
            async_threshold_ms=async_threshold,
            undo_note=undo_note,
            own_signals=own_signals,
            goal_checks=goal_checks,
            source=source,
        )


_SPEC_KEYS = frozenset({
    "id", "version", "class", "status", "intent", "input_schema", "output_schema",
    "preconditions", "side_effects", "reversible", "confirmation", "requires_network",
    "egress", "requires_secrets", "max_sensitivity", "cost_model", "verifier", "smoke_test",
    "handler", "steps", "async_threshold_ms", "undo_note", "goal_checks", "own_signals",
})  # fmt: skip


def _own_signals(value: Any, confirmation: Any, problems: _Problems) -> tuple[str, ...]:
    """Reviewed here, not in a spec: only sending to the owner's own phone, asked every time."""
    if value is None:
        return ()
    if value != ["send"]:
        problems.add("own_signals can only be [send]")
        return ()
    if confirmation is Confirmation.AUTO:
        problems.add("own_signals is only for a capability the gate asks about every time")
        return ()
    return ("send",)


def _undo_note(
    value: Any,
    capability_class: CapabilityClass | None,
    side_effects: SideEffectLevel | None,
    problems: _Problems,
) -> str | None:
    """Only where the gate would otherwise say "it changes nothing": a TOOL below a file write.

    An ACTION's or a file-writing tool's undo line is the gate's own (the journal, the run
    folder), and a note there could promise what vesper undo does not do.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        problems.add("undo_note must be a sentence of at most 200 characters")
        return None
    if capability_class is not CapabilityClass.TOOL or (
        side_effects is not None
        and side_effects not in (SideEffectLevel.NONE, SideEffectLevel.FILESYSTEM_READ)
    ):
        problems.add("undo_note is only for a TOOL whose side_effects are NONE or FILESYSTEM_READ")
        return None
    return value.strip()


# ---------------------------------------------------------------- field parsers
def _string(value: Any, name: str, problems: _Problems) -> str:
    if isinstance(value, str) and value.strip():
        return value
    problems.add(f"{name} is required and must be a non-empty string")
    return ""


_UNSTATED = object()


def _stated(data: Mapping[str, Any], name: str, problems: _Problems) -> Any:
    """The value of a field that must be written out; reports it once if it is not."""
    if name not in data:
        problems.add(f"{name} must be stated explicitly; it has no default")
        return _UNSTATED
    return data[name]


def _bool(value: Any, name: str, problems: _Problems) -> bool:
    if value is _UNSTATED:
        return False  # already reported by _stated
    if isinstance(value, bool):
        return value
    problems.add(f"{name} must be true or false, got {value!r}")
    return False


def _enum[E: StrEnum](value: Any, enum: type[E], name: str, problems: _Problems) -> E:
    if value is _UNSTATED:
        return next(iter(enum))  # already reported by _stated; the spec will not load
    try:
        return enum(value)
    except ValueError:
        allowed = ", ".join(member.value for member in enum)
        problems.add(f"{name} must be one of {allowed}, got {value!r}")
        return next(iter(enum))


def _str_tuple(value: Any, name: str, problems: _Problems) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, Sequence):
        problems.add(f"{name} must be a list of strings")
        return ()
    items = tuple(str(item) for item in value)
    if any(not isinstance(item, str) for item in value):
        problems.add(f"{name} must contain only strings")
    return items


def _intent(value: Any, problems: _Problems) -> Intent:
    if not isinstance(value, Mapping):
        problems.add("intent is required and must be a mapping")
        return Intent("", ())

    unknown = set(value) - {
        "description", "examples", "anti_examples", "triggers", "mood", "step_only", "needs",
        "anti_triggers",
    }  # fmt: skip
    if unknown:
        problems.add(f"intent: unknown field(s): {', '.join(sorted(unknown))}")

    description = _string(value.get("description"), "intent.description", problems)
    examples = _str_tuple(value.get("examples", ()), "intent.examples", problems)
    anti = _str_tuple(value.get("anti_examples", ()), "intent.anti_examples", problems)
    if len(examples) < MIN_INTENT_EXAMPLES:
        problems.add(
            f"intent.examples: {len(examples)} given, at least {MIN_INTENT_EXAMPLES} needed "
            "(5-10 recommended) — selection is a retrieval problem, and it needs material"
        )
    if len(set(examples)) != len(examples):
        problems.add("intent.examples contains duplicates")
    overlap = set(examples) & set(anti)
    if overlap:
        problems.add(f"intent: {sorted(overlap)} appear in both examples and anti_examples")

    triggers: list[Trigger] = []
    raw_triggers = value.get("triggers", ())
    if isinstance(raw_triggers, str) or not isinstance(raw_triggers, Sequence):
        problems.add("intent.triggers must be a list of {regex: ...} mappings")
    else:
        for position, item in enumerate(raw_triggers):
            if not isinstance(item, Mapping) or "regex" not in item or not set(item) <= {
                "regex", "when"
            }:  # fmt: skip
                problems.add(f"intent.triggers[{position}] must be exactly {{regex: ...}}, "
                             "or {regex: ..., when: <a reader of the words>}")  # fmt: skip
                continue
            when = item.get("when")
            if when is not None and when not in TRIGGER_GATES:
                problems.add(f"intent.triggers[{position}].when must be one of "
                             f"{', '.join(sorted(TRIGGER_GATES))}, not {when!r}")  # fmt: skip
                continue
            try:
                triggers.append(Trigger(str(item["regex"]), when=when))
            except re.error as error:
                problems.add(f"intent.triggers[{position}]: invalid regex ({error})")

    mood = value.get("mood", "any")
    if mood not in INTENT_MOODS:
        problems.add(f"intent.mood must be one of {', '.join(sorted(INTENT_MOODS))}, not {mood!r}")
        mood = "any"
    step_only = value.get("step_only", False)
    if not isinstance(step_only, bool):
        problems.add("intent.step_only must be true or false")
        step_only = False
    if step_only and triggers:
        problems.add("intent: a step_only capability cannot have triggers (nothing requests it)")
    needs = _str_tuple(value.get("needs", ()), "intent.needs", problems)
    anti_triggers: list[Trigger] = []
    raw_anti = value.get("anti_triggers", ())
    if isinstance(raw_anti, str) or not isinstance(raw_anti, Sequence):
        problems.add("intent.anti_triggers must be a list of {regex: ...} mappings")
    else:
        for position, item in enumerate(raw_anti):
            if not isinstance(item, Mapping) or set(item) != {"regex"}:
                problems.add(f"intent.anti_triggers[{position}] must be exactly {{regex: ...}}")
                continue
            try:
                anti_triggers.append(Trigger(str(item["regex"])))
            except re.error as error:
                problems.add(f"intent.anti_triggers[{position}]: invalid regex ({error})")
    for position, example in enumerate(examples):
        if any(rule.matches(example) for rule in anti_triggers):
            problems.add(f"intent.examples[{position}] is refused by its own anti_triggers")
    return Intent(
        description, examples, anti, tuple(triggers), mood, step_only, needs, tuple(anti_triggers)
    )


def _schema(
    value: Any, name: str, problems: _Problems, *, needs_defaults: bool = False
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        problems.add(f"{name} is required and must be a mapping")
        return {}
    if value.get("type") != "object":
        problems.add(f"{name}.type must be 'object'")

    properties = value.get("properties", {})
    if not isinstance(properties, Mapping) or not properties:
        problems.add(f"{name}.properties must be a non-empty mapping")
        return dict(value)

    required = value.get("required", [])
    if isinstance(required, str) or not isinstance(required, Sequence):
        problems.add(f"{name}.required must be a list of property names")
        required = []
    for field_name in required:
        if field_name not in properties:
            problems.add(f"{name}.required names {field_name!r}, which is not a property")

    for prop_name, prop in properties.items():
        where = f"{name}.properties.{prop_name}"
        if not isinstance(prop, Mapping):
            problems.add(f"{where} must be a mapping")
            continue
        if prop.get("type") not in SCHEMA_TYPES:
            problems.add(f"{where}.type must be one of {', '.join(sorted(SCHEMA_TYPES))}")
        prop_format = prop.get("format")
        if prop_format is not None and prop_format not in SCHEMA_FORMATS:
            problems.add(
                f"{where}.format {prop_format!r} is not a known hint "
                f"({', '.join(sorted(SCHEMA_FORMATS))}) — a typo here silently disables "
                "rule-based extraction"
            )
        prop_display = prop.get("display")
        if prop_display is not None and prop_display not in SCHEMA_DISPLAYS:
            problems.add(
                f"{where}.display {prop_display!r} is not a known form "
                f"({', '.join(sorted(SCHEMA_DISPLAYS))})"
            )
        prop_source = prop.get("source")
        if prop_source is not None and prop_source not in SCHEMA_SOURCES:
            problems.add(
                f"{where}.source {prop_source!r} is not a known source "
                f"({', '.join(sorted(SCHEMA_SOURCES))}) — a typo here silently disables "
                "rule-based extraction"
            )
        prop_extract = prop.get("extract")
        if prop_extract is not None:
            from vesper.core.extractor import EXTRACT_MODEL, model_extractable

            if prop_extract != EXTRACT_MODEL:
                problems.add(f"{where}.extract must be {EXTRACT_MODEL!r}, not {prop_extract!r}")
            elif not model_extractable(prop):
                problems.add(
                    f"{where}.extract: a model may never read a path, a folder or an address, "
                    "and only text or numbers"
                )
        if prop.get("must_exist") and prop_format not in {"file-path", "dir-path"}:
            problems.add(f"{where}.must_exist needs format file-path or dir-path")
        if "enum" in prop:
            choices = prop["enum"]
            if isinstance(choices, str) or not isinstance(choices, Sequence) or not choices:
                problems.add(f"{where}.enum must be a non-empty list")
            elif "default" in prop and prop["default"] not in choices:
                problems.add(f"{where}.default {prop['default']!r} is not one of its enum values")
        # An optional field without a default forces the extractor to invent a value.
        if needs_defaults and prop_name not in required and "default" not in prop:
            problems.add(f"{where} is optional and has no default")

    return dict(value)


def _preconditions(
    value: Any, input_schema: Mapping[str, Any], problems: _Problems
) -> tuple[Mapping[str, Any], ...]:
    if isinstance(value, str) or not isinstance(value, Sequence):
        problems.add("preconditions must be a list")
        return ()

    parsed: list[Mapping[str, Any]] = []
    known_params = set(input_schema.get("properties", {}))
    for position, item in enumerate(value):
        where = f"preconditions[{position}]"
        if not isinstance(item, Mapping) or len(item) != 1:
            problems.add(f"{where} must be a single-entry mapping, e.g. {{file_exists: '{{p}}'}}")
            continue
        ((check, argument),) = item.items()
        expected = PRECONDITION_TYPES.get(check)
        if expected is None:
            problems.add(
                f"{where}: unknown precondition {check!r} "
                f"(known: {', '.join(sorted(PRECONDITION_TYPES))})"
            )
            continue
        wrong_type = not isinstance(argument, expected) or (
            expected is not bool and isinstance(argument, bool)
        )
        if wrong_type:
            problems.add(f"{where}: {check} needs {expected.__name__}, got {argument!r}")
            continue
        if isinstance(argument, str):
            for placeholder in _PLACEHOLDER.findall(argument):
                if placeholder not in known_params:
                    problems.add(f"{where}: {{{placeholder}}} is not an input_schema property")
        parsed.append(dict(item))
    return tuple(parsed)


def _cost_model(value: Any, problems: _Problems) -> CostModel:
    if not isinstance(value, Mapping):
        problems.add("cost_model must be a mapping")
        return CostModel()
    unknown = set(value) - {"money_usd", "latency_ms_p50", "latency_ms_p95", "runs_local"}
    if unknown:
        problems.add(f"cost_model: unknown field(s): {', '.join(sorted(unknown))}")

    money = value.get("money_usd", 0.0)
    p50 = value.get("latency_ms_p50", 0)
    p95 = value.get("latency_ms_p95", 0)
    runs_local = value.get("runs_local", True)
    if not isinstance(money, int | float) or isinstance(money, bool) or money < 0:
        problems.add("cost_model.money_usd must be a number >= 0")
        money = 0.0
    for name, latency in (("latency_ms_p50", p50), ("latency_ms_p95", p95)):
        if not isinstance(latency, int) or isinstance(latency, bool) or latency < 0:
            problems.add(f"cost_model.{name} must be an integer >= 0 (milliseconds)")
    if isinstance(p50, int) and isinstance(p95, int) and 0 <= p95 < p50:
        problems.add("cost_model.latency_ms_p95 must be >= latency_ms_p50")
    if not isinstance(runs_local, bool):
        problems.add("cost_model.runs_local must be true or false")
        runs_local = True
    return CostModel(float(money), int(p50 or 0), int(p95 or 0), runs_local)


def _egress(value: Any, requires_network: bool, handler: Any, problems: _Problems) -> str | None:
    """What a networked capability sends, and where: a function the gate can show.

    Required whenever ``requires_network`` is true and there is a handler, so nothing
    reaches the confirmation gate unable to say what leaves the machine. A COMPOSITE has
    no handler; its steps each say their own.
    """
    if value is None:
        if requires_network and handler is not None:
            problems.add(
                "egress is required when requires_network is true: name a "
                "'module:function' that returns what leaves the machine and where"
            )
        return None
    if not isinstance(value, str) or not _ENTRYPOINT.fullmatch(value):
        problems.add(f"egress {value!r} must look like 'module.path:function'")
        return None
    if not requires_network:
        problems.add("egress is declared but requires_network is false")
    return value


def _executable(
    data: Mapping[str, Any], capability_class: CapabilityClass, problems: _Problems
) -> tuple[Handler | None, tuple[Step, ...]]:
    """A capability has a handler or steps, never both, decided by its class."""
    raw_handler, raw_steps = data.get("handler"), data.get("steps")

    if capability_class is CapabilityClass.COMPOSITE:
        if raw_handler is not None:
            problems.add("a COMPOSITE has steps, not a handler")
        return None, _steps(raw_steps, problems)

    if raw_steps is not None:
        problems.add(f"steps are only valid on a COMPOSITE, not on a {capability_class}")
    return _handler(raw_handler, capability_class, problems), ()


def _handler(value: Any, capability_class: CapabilityClass, problems: _Problems) -> Handler | None:
    if not isinstance(value, Mapping):
        problems.add("handler is required and must be a mapping")
        return None
    unknown = set(value) - {"type", "entrypoint", "sandbox", "timeout_s"}
    if unknown:
        problems.add(f"handler: unknown field(s): {', '.join(sorted(unknown))}")

    handler_type = value.get("type", "python")
    if handler_type != "python":
        problems.add(f"handler.type must be 'python', got {handler_type!r}")
    entrypoint = _string(value.get("entrypoint"), "handler.entrypoint", problems)
    if entrypoint and not _ENTRYPOINT.fullmatch(entrypoint):
        problems.add(f"handler.entrypoint {entrypoint!r} must look like 'module.path:function'")

    sandbox = value.get("sandbox", False)
    if not isinstance(sandbox, bool):
        problems.add("handler.sandbox must be true or false")
        sandbox = False
    timeout = value.get("timeout_s", 120.0)
    if not isinstance(timeout, int | float) or isinstance(timeout, bool) or timeout <= 0:
        problems.add("handler.timeout_s must be a positive number of seconds")
        timeout = 120.0

    module = entrypoint.split(":", 1)[0] if ":" in entrypoint else ""
    if sandbox and module and not module.startswith(SANDBOXABLE_PREFIX):
        problems.add(
            f"handler.sandbox is true but {module!r} is outside {SANDBOXABLE_PREFIX!r}; "
            "the sandbox allowlist would refuse it at run time"
        )
    if sandbox and capability_class is CapabilityClass.ACTION:
        problems.add(
            "an ACTION cannot be sandboxed: it needs COM, app launching and the real "
            "filesystem. Review it instead (action-safety)"
        )
    return Handler(entrypoint, str(handler_type), sandbox, float(timeout))


def _steps(value: Any, problems: _Problems) -> tuple[Step, ...]:
    if isinstance(value, str) or not isinstance(value, Sequence) or not value:
        problems.add("a COMPOSITE needs a non-empty steps list")
        return ()

    steps: list[Step] = []
    seen: set[str] = set()
    for position, item in enumerate(value):
        where = f"steps[{position}]"
        if not isinstance(item, Mapping):
            problems.add(f"{where} must be a mapping")
            continue
        unknown = set(item) - {"id", "capability", "params", "produces"}
        if unknown:
            problems.add(f"{where}: unknown field(s): {', '.join(sorted(unknown))}")
        step_id = _string(item.get("id"), f"{where}.id", problems)
        if step_id and not _STEP_ID.fullmatch(step_id):
            problems.add(f"{where}.id {step_id!r} must be a lowercase identifier")
        if step_id in seen:
            problems.add(f"{where}.id {step_id!r} is used twice")
        seen.add(step_id)
        capability = _string(item.get("capability"), f"{where}.capability", problems)
        if capability and not _ID.fullmatch(capability):
            problems.add(f"{where}.capability {capability!r} is not a capability id")
        params = item.get("params", {})
        if not isinstance(params, Mapping):
            problems.add(f"{where}.params must be a mapping")
            params = {}
        produces = _str_tuple(item.get("produces", ()), f"{where}.produces", problems)
        steps.append(Step(step_id, capability, dict(params), produces))
    return tuple(steps)


_SMOKE_FIELDS = frozenset({"fixture", "expect", "params", "http", "plan_only", "skip"})
_SMOKE_FIXTURE_PLACEHOLDERS = ("{fixture}", "{fixture_text}", "{scratch}")


def _smoke_test(value: Any, problems: _Problems) -> SmokeTest | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        problems.add("smoke_test must be a mapping")
        return None
    unknown = set(value) - _SMOKE_FIELDS
    if unknown:
        problems.add(f"smoke_test: unknown field(s): {', '.join(sorted(unknown))}")
    skip = value.get("skip")
    if skip is not None:
        if not isinstance(skip, str) or not skip.strip():
            problems.add("smoke_test.skip must say why the capability cannot be smoke-tested")
        if set(value) - {"skip"}:
            problems.add("smoke_test.skip stands alone: a skipped smoke test declares nothing else")
        return SmokeTest(skip=str(skip or "").strip())
    params = value.get("params")
    if not isinstance(params, Mapping):
        problems.add("smoke_test.params must be a mapping: the call the smoke test makes")
        params = {}
    expect = value.get("expect", {})
    if not isinstance(expect, Mapping):
        problems.add("smoke_test.expect must be a mapping of assertions")
        expect = {}
    fixture = value.get("fixture", "")
    if not isinstance(fixture, str):
        problems.add("smoke_test.fixture must be a repo-relative path")
        fixture = ""
    uses_fixture = any(
        isinstance(v, str) and any(p in v for p in _SMOKE_FIXTURE_PLACEHOLDERS)
        for v in params.values()
    )
    if uses_fixture and not fixture:
        problems.add("smoke_test.params use the fixture, but smoke_test.fixture names none")
    http = value.get("http", "")
    if not isinstance(http, str):
        problems.add("smoke_test.http must be a repo-relative path to a recorded answer")
        http = ""
    plan_only = value.get("plan_only", False)
    if not isinstance(plan_only, bool):
        problems.add("smoke_test.plan_only must be true or false")
        plan_only = False
    return SmokeTest(fixture, dict(expect), dict(params), http, plan_only)


def _smoke_rules(
    smoke: SmokeTest | None,
    *,
    capability_class: CapabilityClass,
    side_effects: SideEffectLevel,
    requires_network: bool,
    input_schema: Mapping[str, Any],
    problems: _Problems,
) -> None:
    """Rules between the smoke test and the rest of the spec. The last ones are the safety
    boundary: a smoke test that applies an ACTION touches scratch copies only, and never one
    that opens an app, publishes, or sends anything."""
    if smoke is None or smoke.skip:
        return
    if capability_class in {CapabilityClass.MODEL, CapabilityClass.COMPOSITE}:
        problems.add(
            f"a {capability_class} smoke test can only be skip (a model's answer needs a model; "
            "a composite follows its steps)"
        )
        return
    properties = input_schema.get("properties", {}) if isinstance(input_schema, Mapping) else {}
    unknown = sorted(set(smoke.params) - set(properties))
    if unknown:
        problems.add(f"smoke_test.params {unknown} are not in the input schema")
    required = input_schema.get("required", []) if isinstance(input_schema, Mapping) else []
    missing = sorted(set(required) - set(smoke.params))
    if missing:
        problems.add(f"smoke_test.params lack required parameter(s) {missing}")
    if smoke.plan_only and capability_class is not CapabilityClass.ACTION:
        problems.add("smoke_test.plan_only is for an ACTION (only an ACTION plans)")
    if smoke.http and not requires_network:
        problems.add("smoke_test.http is a recorded answer for a networked capability only")
    if capability_class is not CapabilityClass.ACTION or smoke.plan_only:
        return
    if (
        side_effects in {SideEffectLevel.APP_STATE, SideEffectLevel.IRREVERSIBLE}
        or requires_network
    ):
        problems.add(
            "this ACTION's smoke test must be plan_only: applying it would open an app, change "
            "what cannot be undone, or send something"
        )
    values = [v for v in smoke.params.values() if isinstance(v, str)]
    if any("{fixture}" in v for v in values) or not any("{scratch" in v for v in values):
        problems.add(
            "an applied smoke test works on scratch copies only: use {scratch} or {scratch_dir}, "
            "never {fixture}, or make it plan_only"
        )
    for name, prop in properties.items():
        value = smoke.params.get(name)
        if (
            isinstance(prop, Mapping)
            and prop.get("format") in {"file-path", "dir-path"}
            and isinstance(value, str)
            and value
            and not value.startswith("{scratch")
        ):
            problems.add(f"smoke_test.params.{name} must be a scratch path ({{scratch...}})")


def _cross_field_rules(
    *,
    side_effects: SideEffectLevel,
    reversible: bool,
    confirmation: Confirmation,
    capability_class: CapabilityClass,
    handler: Handler | None,
    requires_network: bool,
    max_sensitivity: Sensitivity,
    problems: _Problems,
) -> None:
    """Rules between fields. These are the safety boundary, so they are hard errors."""
    if side_effects is SideEffectLevel.IRREVERSIBLE:
        if reversible:
            problems.add("side_effects is IRREVERSIBLE but reversible is true")
        if confirmation is not Confirmation.ALWAYS_CONFIRM:
            problems.add(
                "side_effects is IRREVERSIBLE, so confirmation must be ALWAYS_CONFIRM "
                "(invariant 6: never a remembered choice for irreversible work)"
            )
    if side_effects is SideEffectLevel.APP_STATE and confirmation is Confirmation.AUTO:
        problems.add(
            "side_effects is APP_STATE, so confirmation may not be AUTO: changing a "
            "running application's state always asks (plan section 22)"
        )
    if side_effects is SideEffectLevel.NETWORK and not requires_network:
        problems.add("side_effects is NETWORK but requires_network is false")
    if requires_network and max_sensitivity is Sensitivity.CRITICAL:
        problems.add(
            "max_sensitivity CRITICAL on a networked capability sends anything anywhere; "
            "state NORMAL or HIGH explicitly (privacy-egress)"
        )
    if capability_class is CapabilityClass.TOOL and side_effects in {
        SideEffectLevel.APP_STATE,
        SideEffectLevel.IRREVERSIBLE,
    }:
        problems.add(f"a TOOL may not declare side_effects {side_effects}; that is ACTION work")
    if capability_class is CapabilityClass.MODEL and handler is not None and handler.sandbox:
        problems.add("a MODEL handler calls a provider; it is not sandboxed code")
