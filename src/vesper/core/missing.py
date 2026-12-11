"""What a request is missing, said by rule: never a model's "I cannot do that yet" (2026-10-10).

A capability with ``intent.needs`` is offered only when the words name what it needs (an email
address, a repository's owner/name, a paper, an event). When they do not, it is held back, and
the interpreter's model, shown only what is offered, answered "I cannot send emails yet" about
a capability vesper has (found live 2026-10-10, three times in a row, spoken).

The resolver now ranks what it held back for a missing name only (``held_back_matches``; never
what mood or a rule held back). When the model's reply **denies** something, and names the
subject of a capability held back that way ("emails", "your calendar", "reminders"), vesper
replaces the denial with what that capability does and what to add, from its spec and from one
sentence per needs source below. Rules only: no model, no store, well under a millisecond.

Why after the model and not before it (measured 2026-10-10 on the golden set's 134 entries the
rules do not dispatch): a score alone would have answered 14 of them for the wrong capability,
questions among them ("how do I recall a sent email in gmail" scores 0.83 for gmail.read). The
model reads the meaning; the rule only corrects a denial of what vesper has.
"""

import re
from typing import Any

# What each needs source reads, as the person would supply it. Every source in
# capabilities/spec.NEEDS_SOURCES has a line (tests/test_missing.py holds them together).
HINTS: dict[str, str] = {
    "experiment_in_request": "an explicit experiment command with ids or a quoted manifest path",
    "repo_id_in_request": "its exact owner and name, like pallets/flask",
    "file_to_phone_in_request": 'the file and your phone: "send report.pdf to my phone"',
    "url_in_request": "the full web address, starting with https://",
    "paper_in_request": "the paper's arXiv number (like 1706.03762) or its PDF's address",
    "format_in_request": "that you want it as a Word document (.docx)",
    "total_column_in_request": 'the column to total: "total the amount column of <file>.xlsx"',
    "ui_target_in_request": "the name of the button, tab or menu item as it shows on screen",
    "typed_text_in_request": "the words to type, in quotes",
    "office_app_in_request": "which app: Excel, Word or PowerPoint",
    "app_name_in_request": "the application's name as it is installed",
    "app_object_in_request": "the application's name as it is installed",
    "fact_in_request": 'the fact itself, starting with "remember that ..."',
    "reminder_in_request": "what to remind you of, and when if you like",
    "reminder_ref_in_request": "which reminder: its number from the list, or some of its words",
    "web_query_in_request": 'that it is a web search: "search the web for ..."',
    "reference_in_request": 'the source to look it up in: "what does wikipedia say about ..."',
    "result_query_in_request": 'what to search for: "search X and open the first result"',
    "routine_in_request": 'the routine by its name: "run my usb hub search routine"',
    "browser_task_in_request": (
        'the site and the steps: "go to amazon, search for a usb hub and open the cheapest one"'
    ),
    "page_step_in_request": (
        'the step, said to be on the web page: "open the second result", "click sign in on '
        'this page", "switch to the gmail tab"'
    ),
    "settings_page_in_request": 'which settings page: "open bluetooth settings"',
    "app_search_in_request": 'the app and the words: "search spotify for lofi"',
    "system_control_in_request": 'the setting and what to do: "turn on bluetooth"',
    "event_title_in_request": "what the event is and when",
    "event_to_move_in_request": "which event, and the new day or time",
    "event_to_cancel_in_request": "which event, by its name or its day",
    "mail_query_in_request": "what to look for in your mail: a sender, a subject, words in it",
    "mail_read_in_request": "which email: from whom, or about what",
    "draft_to_in_request": (
        'who it goes to, as an email address, an exact local contact name/alias or "to myself", '
        'and the words after "saying"'
    ),
    "send_to_in_request": (
        'who it goes to, as an email address, an exact local contact name/alias or "to myself", '
        'and the words after "saying"'
    ),
    "brief_in_request": (
        'a topic and what the brief is for: "write a source-backed brief on speculative '
        'decoding", "find recent work on X, compare it with my approach and suggest one '
        'experiment"'
    ),
    "build_in_request": (
        'the build in so many words: "start a build of a csv library", or "approve build 3"'
    ),
    "humanize_in_request": (
        'the file to edit, in so many words: "humanize D:/drafts/essay.md" or "check essay.md '
        'for AI tells"'
    ),
    "knowledge_in_request": (
        'that you mean the library: "include D:\\books\\linear_algebra.pdf in my knowledge base", '
        '"what is in my library"'
    ),
    "learning_in_request": (
        'what to learn or practise: "I want to learn linear algebra", "quiz me on python", '
        '"answer: 3/4", "how am I doing in telugu"'
    ),
    "figures_in_request": (
        'the numbers or the file: "what is 17.5% of 2,400", "the total of amount in '
        'sales.xlsx by region", "compare v1.docx and v2.docx", "check the totals in report.docx"'
    ),
    "commitment_in_request": (
        'the commitment and its day: "the report is due friday, 2 hours"; "commitment 3 is '
        'done"; "plan my week"; "book the suggested blocks"'
    ),
    "communication_in_request": (
        "the exact contact name/alias, message ID or draft number for that operation; "
        "for an attachment, also its quoted absolute path and purpose"
    ),
    "draft_ref_in_request": 'which draft: its number, like draft 2, or "the draft"',
    "email_brief_in_request": (
        'that it is an email, and what about: "write an email to the team about friday"'
    ),
    # voice-and-awareness (2026-10-11): trigger control and the views in words.
    "trigger_in_request": (
        'which trigger, by its name, and the word "trigger": "the downloads trigger"'
    ),
    "trigger_words_in_request": 'the word "trigger": "pause my triggers"',
    "own_models_in_request": 'that it is about my own models: "which models can you use"',
    "briefing_in_request": (
        'that you want your briefing: "give me my briefing" or "what did I miss"'
    ),
    "wishes_in_request": 'that you mean the wish list: "what\'s on my wish list"',
    "factory_in_request": 'that you mean the tools I could write: "what tools could you write '
    'for me"',
    "reminder_words_in_request": 'that you mean your reminders: "what are my reminders"',
    # browser.* (2026-10-16)
    "site_in_request": "the address, written out, like youtube.com or https://example.org",
    "browser_query_in_request": (
        'that it is a search in your browser: "search for X in my browser" or "search youtube '
        'for X"'
    ),
    "page_in_request": 'that you mean the page open in your browser: "read the page in my browser"',
    "page_summary_in_request": (
        'that you mean the page open in your browser: "summarize the page in my browser"'
    ),
    # kaggle.* (2026-10-16)
    "kaggle_run_in_request": (
        'the notebook and that it runs on Kaggle: "train D:\\work\\finetune.ipynb on kaggle"'
    ),
    "kaggle_status_in_request": 'that it is your run: "how\'s my training run doing"',
    "kaggle_quota_in_request": 'that it is your Kaggle quota: "how much GPU time is left"',
    # code.* hand-overs (2026-10-16)
    "coding_task_in_request": (
        'the agent, the work and the repository: "have claude code fix the tests in D:\\code\\app"'
    ),
    "agent_result_in_request": 'that you mean the agent\'s work: "what did claude code change"',
    "agent_apply_in_request": "that you mean the agent's work: \"apply claude's changes\"",
    # research.* (2026-10-17)
    "research_asked_in_request": (
        'that you mean the topics you follow: "what\'s new on my research topics"'
    ),
    "research_topics_in_request": 'that you mean the radar: "what research topics do I follow"',
    "follow_in_request": (
        'what to follow and that it is papers or releases: "follow papers on speculative '
        'decoding" or "watch releases of huggingface/transformers"'
    ),
    "unfollow_in_request": (
        'what to stop following: "stop following papers on speculative decoding"'
    ),
    # gh.* and repo.secrets_scan (2026-10-17)
    "ci_in_request": 'that it is CI and which repository: "is CI passing on pallets/flask"',
    "ci_watch_in_request": 'the run to watch: "tell me when CI finishes on pallets/flask"',
    "prs_in_request": 'that you want them listed: "open pull requests on pallets/flask"',
    "notes_in_request": 'the repository: "release notes for vllm-project/vllm"',
    "scan_in_request": 'the folder and what to look for: "scan D:\\code\\app for leaked keys"',
    # git and GitHub (2026-11-27, core/gitwords.py): `vesper github help` lists every phrasing
    "github_in_request": (
        'what to do in git words, with the pull request or issue by number: "commit my changes '
        'as \'fix typo\'", "push my branch", "open a pull request", "merge pr 12", "comment on '
        'issue 7: thanks" (`vesper github help` lists them all)'
    ),
    # mcp.call (2026-10-17)
    "mcp_server_in_request": (
        'the tool, the server and the word mcp: "call the search tool on my notion mcp server: '
        '<the words>"'
    ),
    # project.* (2026-10-17)
    "project_name_in_request": (
        'the project and the word project: "switch to the atlas project", or to start one, '
        '"start a project called atlas in D:\\code\\atlas"'
    ),
    "decision_in_request": 'the decision after "log a decision:", like "log a decision: we use '
    'bge-small"',
    "inbox_capture_in_request": 'what to keep, like "keep this idea: cache the embeddings"',
    "inbox_asked_in_request": 'that you mean what you kept: "show my saved ideas"',
    "project_decisions_in_request": "that you mean the decisions logged: \"list the project's "
    'decisions"',
    "standup_in_request": 'that you want a standup: "give me a standup for the atlas project"',
    "project_current_in_request": 'that you mean vesper\'s projects: "which project am I on"',
    # evals.results (2026-10-17)
    "evals_asked_in_request": 'that you mean your eval runs: "how did my last eval run go"',
    # the dataset and model toolbox (2026-10-17)
    "dataset_question_in_request": (
        'the dataset file, written out with its extension: "inspect D:\\data\\train.jsonl"'
    ),
    "split_in_request": 'the dataset file and the shares: "split D:\\data\\train.jsonl 90/10"',
    "data_format_in_request": (
        'the file and the format: "convert D:\\data\\train.csv to jsonl" (csv, tsv, jsonl, json '
        "or parquet)"
    ),
    "memory_question_in_request": (
        'the model\'s size and the card: "will an 8b model fit for qlora on a t4"'
    ),
    "hf_dataset_in_request": (
        'the word dataset and its owner/name: "dataset info for tatsu-lab/alpaca"'
    ),
    "free_time_in_request": 'when you are free, with a day: "when am I free tomorrow afternoon"',
    "analysis_in_request": 'a data file and what to compute from it: "plot monthly totals in '
    'sales.csv"',
    "meeting_in_request": 'the meeting by its name and day: "prepare me for the atlas review '
    'tomorrow"',
    "focus_in_request": 'focus time or deep work, blocked: "block 2 hours of focus time tomorrow"',
    "triage_in_request": 'your inbox to sort: "sort my inbox" or "summarize my newsletters"',
    "from_mail_in_request": (
        'reminders and the action items together: "make reminders from the action items"'
    ),
    "tasks_sync_in_request": (
        'your reminders and Google Tasks: "sync my reminders with google tasks"'
    ),
    "tabs_tidy_in_request": 'your tabs and what to do: "close my duplicate tabs"',
    "tabs_save_in_request": 'a name for the open tabs: "save my tabs as atlas research"',
    "tabs_open_in_request": 'a saved set of tabs: "open my atlas research tabs"',
    "watch_in_request": 'the page\'s address: "watch https://example.com/pricing for changes"',
    "unwatch_in_request": 'which watch: "stop watching 2"',
    "watches_in_request": '"what pages am I watching"',
    "browsing_recall_in_request": 'a page you read: "the article I read about LoRA last week"',
    "order_in_request": 'when and what: "every weekday at 8am, is CI passing on eswaroy/vesper"',
    "orders_in_request": '"what are my standing orders"',
    "order_stop_in_request": 'which order: "stop standing order 2"',
    "mode_in_request": 'which mode: "switch to work mode", "turn off personal mode"',
    "mode_question_in_request": '"what mode am I in"',
}

# The subject a capability family is about, as a denial would name it ("I cannot send emails
# yet"). Keyed by the id's domain; a denial must name one of these to be replaced.
SUBJECTS: dict[str, re.Pattern[str]] = {
    domain: re.compile(pattern, re.IGNORECASE)
    for domain, pattern in {
        "gmail": r"\b(?:e-?mails?|mails?|gmail|inbox)\b",
        "mail": r"\b(?:e-?mails?|mails?|drafts?|letters?)\b",
        "telegram": r"\b(?:telegram|my\s+phone)\b",
        "contacts": r"\b(?:contacts?|address\s+books?)\b",
        "gcal": r"\b(?:calendars?|events?|meetings?|appointments?)\b",
        # meeting.prepare (D3): a model's denial of preparing for a meeting
        "meeting": r"\b(?:meetings?|reviews?|calls?|syncs?|stand-?ups?|agendas?|briefs?)\b",
        "reminders": r"\b(?:remind\w*|tasks?|to-?dos?|todos?)\b",
        # W07 commitments: the word itself, a deadline, or planning the owner's own time
        "commitments": r"\b(?:commitments?|deadlines?|deliverables?|plan\s+my\s+(?:day|week)|"
        r"work\s+blocks?)\b",
        # Google Tasks kept in step with the reminders (2026-10-17): the service named
        "tasks": r"\bgoogle\s+tasks?\b",
        "gh": r"\b(?:github|repos?|repositor(?:y|ies)|clon\w*|pull\s+requests?|prs?|issues?|"
        r"workflows?|ci|releases?|gists?|forks?)\b",
        "git": r"\b(?:git|commits?|branch(?:es)?|push(?:ed)?|pull|stash|diff|revert)\b",
        "hf": r"\b(?:hugging\s*face|huggingface)\b",
        "paper": r"\b(?:papers?|arxiv)\b",
        "notes": r"\b(?:study\s+notes|notes\s+(?:on|from)\s+(?:a|the|this)\s+paper)\b",
        "web": r"\b(?:web|internet|online|browse|browsing)\b",
        # the trusted sources (2026-10-24): a source named, or a reference as such
        "reference": r"\b(?:wikipedia|wiktionary|pubchem|nist|codata|encyclop(?:a)?edias?"
        r"|dictionar(?:y|ies)|medline\s?plus|world\s?bank|reference\s+sources?)\b",  # fmt: skip
        "browser": r"\b(?:browsers?|chrome|firefox|web\s*pages?|websites?|youtube)\b",
        "kaggle": r"\b(?:kaggle|training\s+runs?|gpu\s+(?:quota|time|hours))\b",
        "experiments": r"\bexperiments?\b",  # W11: ask for the explicit id or manifest
        "code": r"\b(?:coding\s+agents?|claude\s+code|codex)\b",
        "mcp": r"\bmcp\b",  # an MCP server's tool (2026-10-17): the word itself, nothing looser
        # the owner's evals (2026-10-17): the field's word, never "evaluation" alone
        "evals": r"\b(?:evals?|eval\s+(?:runs?|results?|sets?))\b",
        # the dataset and model toolbox (2026-10-17): a dataset file or GPU memory, said as such
        "data": r"\b(?:datasets?|(?:csv|tsv|jsonl|json|parquet)\s+files?|train(?:ing)?\s+data)\b",
        "ml": (
            r"\b(?:vram|gpu\s+memory|fit\s+(?:on|in)\s+(?:a|my|the)\s+(?:gpu|card|t4|\d+\s*gb))\b"
        ),
        # the owner's projects (2026-10-17): the words they would use, nothing looser ("your
        # decisions" is a life's, "status" an order's)
        "inbox": r"\b(?:ideas?|captures?|notes?\s+for\s+later)\b",
        "knowledge": r"\b(?:knowledge\s+base|knowledge\s+library|my\s+library)\b",
        "humanize": r"\b(?:humani[sz]e|ai\s+tells|signs\s+of\s+ai)\b",
        "build": r"\bbuild\s+(?:\d|of\b|for\b|to\b)",
        "learn": r"\b(?:learn\w*|stud(?:y|ies|ying)|practi[cs]\w*|quiz\w*|exercises?)\b",
        "project": r"\b(?:(?:current|active|switch(?:ing)?\s+)projects?|stand-?ups?|(?:logged|"
        r"project)\s+decisions|decision\s+log|log(?:ging)?\s+(?:a\s+)?decisions?)\b",  # fmt: skip
        "repo": r"\b(?:(?:leaked|committed|hard-?coded)\s+(?:keys|secrets|passwords|tokens)"
        r"|secrets?\s+scan\w*)\b",  # fmt: skip
        "research": r"\b(?:research\s+(?:topics?|radar|digest|updates?)|(?:follow|track)\w*\s+"
        r"(?:new\s+)?(?:papers?|research)|new\s+releases?)\b",  # fmt: skip
        "app": r"\b(?:apps?|applications?)\b",
        # routines (2026-10-25): the word itself, as the owner names a kept one
        "routine": r"\broutines?\b",
        # Windows itself (2026-10-24): its settings pages and its switches, named as such
        "settings": r"\b(?:settings?\s+(?:page|app)|windows\s+settings|(?:bluetooth|wi-?fi|"
        r"display|sound|notification|privacy|update)\s+settings)\b",
        "system": r"\b(?:bluetooth|wi-?fi|volume|brightness|dark\s+mode|light\s+mode|media\s+"
        r"keys?)\b",  # fmt: skip
        "office": r"\b(?:excel|powerpoint|workbooks?|spreadsheets?|presentations?)\b",
        # a column's total (W04, xlsx.add_total): the file or the total, said as such
        "xlsx": r"\b(?:excel|workbooks?|spreadsheets?|xlsx|column\s+totals?)\b",
        # W09: arithmetic, conversions and rounding, said as such
        "calc": r"\b(?:calculat\w*|arithmetic|maths?|unit\s+conversions?|convert\s+units)\b",
        "ui": r"\b(?:click\w*|press\w*|type|typing)\b",
        "memory": r"\b(?:remember\w*|facts?|preferences?)\b",
        "doc": r"\b(?:word\s+documents?|docx)\b",
        # voice-and-awareness (2026-10-11). Narrow on purpose: "migraine triggers", "train a
        # model" or "software updates" in a denial must never bring back vesper's own views.
        # A miss is better than a wrong answer: "your triggers" can be a migraine's, "your
        # models" the person's own, "updates" a program's.
        "triggers": r"\b(?:ambient|vesper'?s)\s+triggers?\b",
        "models": r"\b(?:(?:which|what)\s+(?:ai\s+)?models\s+(?:i|you)\s+(?:can\s+)?"
        r"(?:use|have|run)|my\s+(?:own\s+)?(?:ai\s+)?models)\b",  # fmt: skip
        "briefing": r"\b(?:briefings?|brief\s+(?:me|you))\b",
        "gaps": r"\bwish\s*-?\s*list\b",
        # the capability factory (2026-10-18): its own words, never "tools" alone
        "factory": r"\b(?:(?:capability\s+)?factory|proposed\s+(?:tools?|capabilit(?:y|ies)))\b",
        # standing orders (2026-11-22): their own words, never "every day" alone
        "orders": r"\b(?:standing\s+orders?|scheduled\s+(?:checks?|questions?)|on\s+a\s+schedule)"
        r"\b",
        # modes (2026-11-22): a mode named, never "mode" alone (dark mode, the mode of a list)
        "mode": r"\b(?:work|personal)\s+mode\b|\bvesper'?s\s+modes?\b",
    }.items()
}

DENIAL = re.compile(
    r"\b(?:can(?:no|['’])t|can\s+not|unable\s+to|not\s+able\s+to|(?:do|does)\s*(?:n['’]t|\s+not)"
    r"\s+(?:have|support|know\s+how)|isn['’]t\s+(?:possible|supported)|not\s+(?:yet\s+)?"
    r"(?:supported|available|possible)|no\s+way\s+to)\b",
    re.IGNORECASE,
)


def _source(spec: Any, name: str) -> str:
    from vesper.core.parameters import _infer_source

    prop = spec.input_schema.get("properties", {}).get(name, {})
    return str(prop.get("source") or _infer_source(prop) or "")


def what_is_missing(spec: Any) -> str:
    hints = [HINTS.get(_source(spec, name), "") for name in spec.intent.needs]
    return "; ".join(dict.fromkeys(h for h in hints if h)) or "a little more detail"


def reply(spec: Any, registry: Any = None) -> str:
    """One answer, in vesper's voice: what it can do, what it needs, how to say it. With the
    registry, what this machine still lacks is said too, from the self-model (P1)."""
    can = spec.intent.description[0].lower() + spec.intent.description[1:]
    example = spec.intent.examples[0] if spec.intent.examples else ""
    text = f"I can {can.rstrip('.')}. I need {what_is_missing(spec)}."
    if example:
        text += f' Say it like: "{example}".'
    if str(getattr(spec.confirmation, "value", spec.confirmation)) == "ALWAYS_CONFIRM":
        text += " It always asks first, and only a typed request can confirm it."
    if registry is not None:
        text += _not_ready_here(spec, registry)
    return text


def _not_ready_here(spec: Any, registry: Any) -> str:
    """The setup still needed on this machine, or nothing (never a guess: an error says nothing)."""
    try:
        from vesper.core import selfmodel

        found = selfmodel.state_of(spec.id, selfmodel.read_machine(), registry)
    except Exception:  # noqa: BLE001 - the capability's own failure says the rest when it runs
        return ""
    return "" if found.state == selfmodel.READY else f" First: {found.why}. {found.command}."


def denies(text: str) -> bool:
    return bool(text) and bool(DENIAL.search(text))


def denial_replaced(reply_text: str, request: str, resolution: Any) -> Any:
    """The held-back capability a model's denial was about, or None.

    Only a denial, only a capability held back for a missing name, and only one whose subject
    the denial names (else the request itself); the best-scoring such one."""
    if not denies(reply_text):
        return None
    held = getattr(resolution, "held_back_matches", ())
    for words in (reply_text, request):  # what the denial was about comes first
        for match in held:
            subject = SUBJECTS.get(match.spec.id.split(".")[0])
            if subject is not None and subject.search(words):
                return match.spec
    return None
