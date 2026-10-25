"""Checks for ACTIONs that change the person's files (action-safety §8).

An ACTION verifies by postcondition: every claim in its result is re-derived from the
disk and the undo journal, never trusted. The result shape is the one every file
ACTION returns (``capabilities.actions.filesystem.result_of``): ``applied`` changes with
their journal ids, ``skipped`` changes with reasons, and where the journal lives.

- ``changes_are_journalled`` — every applied change has its own journal row, marked
  done. **A missing row is a failure, not a warning**: a change nobody can undo.
- ``changes_took_effect`` — each change's postcondition holds on the disk now.
- ``every_planned_change_applied`` — nothing the person confirmed was left out. A
  partial run is reported as such, never passed.

None of these is repairable: running a file action again is not a repair.
"""

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check
from vesper.verify.goal import Finding, GoalContext, goal_check


@check("changes_are_journalled")
def changes_are_journalled(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every applied change is in the undo journal, done: `vesper undo` can reverse it."""
    from vesper.safety.undo import UndoJournal

    applied = result.get("applied")
    directory = result.get("journal")
    if not isinstance(applied, list) or not isinstance(directory, str):
        return CheckResult.failed(
            "the result does not say what was applied or where it was journalled"
        )
    if not applied:
        return CheckResult.ok("nothing was changed, so nothing needed journalling")
    missing = []
    with UndoJournal(Path(directory)) as journal:
        for change in applied:
            entry_id = change.get("undo_id")
            entry = journal.entry(entry_id) if isinstance(entry_id, int) else None
            if (
                entry is None
                or entry.status != "done"
                or str(entry.target_path) != change.get("target")
            ):
                missing.append(change.get("target", "?"))
    if missing:
        return CheckResult.failed(
            f"{len(missing)} change(s) have no matching journal row and cannot be undone: "
            + ", ".join(missing[:3])
        )
    return CheckResult.ok(f"all {len(applied)} change(s) are in the undo journal")


@check("changes_took_effect")
def changes_took_effect(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Each applied change's postcondition holds on the disk as it is now."""
    applied = result.get("applied")
    if not isinstance(applied, list):
        return CheckResult.failed("the result does not say what was applied")
    # Each path is judged by the LAST change that touched it: "move a -> c" then
    # "move b -> a" leaves a there, and that is correct.
    wrong: list[str] = []
    settled: set[str] = set()
    for change in reversed(applied):
        touched = {str(change.get("target")), str(change.get("source"))} - {"None"}
        problem = _postcondition(change, ignore=settled)
        if problem:
            wrong.append(problem)
        settled |= touched
    if wrong:
        return CheckResult.failed(
            f"{len(wrong)} change(s) did not take effect: " + "; ".join(wrong[:3])
        )
    return CheckResult.ok(f"all {len(applied)} change(s) hold on disk")


@check("every_planned_change_applied")
def every_planned_change_applied(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Nothing the person confirmed was left out."""
    planned, skipped = result.get("planned"), result.get("skipped")
    if not isinstance(planned, int) or not isinstance(skipped, list):
        return CheckResult.failed("the result does not say what was planned and what was skipped")
    if skipped:
        first = skipped[0]
        return CheckResult.failed(
            f"{len(skipped)} of {planned} planned change(s) were not made "
            f"(first: {first.get('target')}: {first.get('reason')}); "
            "the rest were, and vesper undo reverses them"
        )
    return CheckResult.ok(f"all {planned} planned change(s) were made")


@check("organised_by_rule")
def organised_by_rule(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """fs.organise: every moved file sits where its rule says, and came from the top level.

    The destination is re-derived from the moved file itself (its extension and its
    modification month, which a move keeps), never read back from the plan.
    """
    from vesper.capabilities.actions.organise import (
        IN_PROGRESS,
        destination_folder,
    )

    root, by = Path(str(params.get("folder"))), params.get("by", "type")
    moves = [c for c in result.get("applied", []) if c.get("operation") == "move"]
    wrong = []
    for change in moves:
        target, source = Path(str(change.get("target"))), Path(str(change.get("source")))
        if source.parent != root:
            wrong.append(f"{source} was not at the top of {root}")
        elif source.suffix.lower() in IN_PROGRESS or source.name.startswith("~$"):
            wrong.append(f"{source.name} should have been left alone")
        elif target.exists() and target.parent != destination_folder(root, target, by):
            wrong.append(f"{target.name} is in {target.parent.name}, not where '{by}' puts it")
    if wrong:
        return CheckResult.failed(f"{len(wrong)} move(s) break the rule: " + "; ".join(wrong[:3]))
    return CheckResult.ok(f"all {len(moves)} move(s) follow the '{by}' rule")


@check("opened_what_was_asked")
def opened_what_was_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """app.open: what was opened is what was asked for, and it is still something allowed.

    Opening cannot be observed from here (the application is another program), so this
    checks what can be: the one thing reported opened is the file, folder or application
    that was asked for, it is still on the disk, and the rules that allowed it still hold.
    """
    from vesper.capabilities.actions.apps import (
        PlanError,
        is_start_address,
        listed_in_start,
        plan_open,
    )

    opened = result.get("opened")
    if not isinstance(opened, list) or len(opened) != 1:
        return CheckResult.failed(f"expected one thing to be opened, {opened!r} was reported")
    target = Path(str(opened[0].get("target")))
    asked = str(params.get("path") or "")
    if asked and target != Path(asked):
        return CheckResult.failed(f"opened {target}, but {asked} was asked for")
    if is_start_address(target):  # an app Start lists (2026-10-25): no file to look at
        if not listed_in_start(target):
            return CheckResult.failed(f"{opened[0].get('via') or target} is no longer in Start")
    elif not target.exists():
        return CheckResult.failed(f"{target} is not there")
    try:
        plan_open(asked, str(params.get("application") or "none"))
    except PlanError as error:
        return CheckResult.failed(f"what was opened is no longer allowed: {error}")
    return CheckResult.ok(f"{target.name} was the one thing opened, and it is still allowed")


@check("forget_took_effect")
def forget_took_effect(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """app.forget / app.allow: the "forget about an application" list, read back from its
    own file, now agrees with what the result claims happened — never trusted from memory.
    """
    from vesper.capabilities.actions.apps import forgotten_apps

    application = result.get("application")
    restored = result.get("restored")
    if not isinstance(application, str) or not application or not isinstance(restored, bool):
        return CheckResult.failed(f"the result does not say what changed: {result!r}")
    forgotten_now = application in forgotten_apps()
    if restored and forgotten_now:
        return CheckResult.failed(f"{application} is still on the forgotten list")
    if not restored and not forgotten_now:
        return CheckResult.failed(f"{application} is not on the forgotten list")
    return CheckResult.ok(
        f"{application} is {'not ' if restored else ''}on the forgotten list, as reported"
    )


@check("folder_created_where_asked")
def folder_created_where_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """fs.make_folder: exactly the folder that was asked for exists, and holds nothing."""
    asked = Path(str(params.get("path")))
    made = [c for c in result.get("applied", []) if c.get("operation") == "mkdir"]
    if len(made) != 1:
        return CheckResult.failed(f"expected one folder to be made, {len(made)} were")
    if Path(str(made[0].get("target"))) != asked:
        return CheckResult.failed(f"made {made[0].get('target')}, but {asked} was asked for")
    if not asked.is_dir():
        return CheckResult.failed(f"folder {asked} is not there")
    if any(asked.iterdir()):
        return CheckResult.failed(f"folder {asked} was made empty but is not empty now")
    return CheckResult.ok(f"{asked} exists and is empty")


@check("text_file_matches_request")
def text_file_matches_request(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """fs.write_text: the file at the asked path holds exactly the text that was asked for.

    Compared with the request's own parameters, not with the plan's record of them: the
    file is read back from the disk and must equal the text the person typed.
    """
    from vesper.capabilities.actions.create import TEXT_ENCODING

    asked = Path(str(params.get("path")))
    content = params.get("content")
    made = [c for c in result.get("applied", []) if c.get("operation") == "create"]
    if len(made) != 1:
        return CheckResult.failed(f"expected one file to be created, {len(made)} were")
    if Path(str(made[0].get("target"))) != asked:
        return CheckResult.failed(f"created {made[0].get('target')}, but {asked} was asked for")
    if not asked.is_file():
        return CheckResult.failed(f"file {asked} is not there")
    if not isinstance(content, str):
        return CheckResult.failed("the request's text is missing, so the file cannot be checked")
    if asked.read_bytes() != content.encode(TEXT_ENCODING):
        return CheckResult.failed(f"{asked.name} does not hold the text that was asked for")
    return CheckResult.ok(f"{asked.name} holds exactly the {len(content)} character(s) asked for")


def _postcondition(change: Mapping[str, Any], *, ignore: set[str]) -> str | None:
    """What does not hold for ``change``, skipping paths a later change decided."""
    operation = change.get("operation")
    target = Path(str(change.get("target")))
    source = change.get("source")
    if operation not in {"mkdir", "move", "trash", "create", "edit"}:
        return f"unknown operation {operation!r}"
    if str(target) not in ignore:
        if operation == "mkdir" and not target.is_dir():
            return f"folder {target} is not there"
        if operation == "edit":
            if not target.is_file():
                return f"file {target} is not there"
            expected = change.get("sha256")
            if expected and hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                return f"{target.name} does not hold the edit that was planned"
        if operation == "create":
            if not target.is_file():
                return f"file {target} is not there"
            expected = change.get("sha256")
            if expected and hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                return f"{target.name} does not hold what was planned"
        if operation == "move" and not target.exists():
            return f"{target} is not there"
        if operation == "trash" and target.exists():
            return f"{target} is still there"
    if operation == "move" and source and source not in ignore and Path(source).exists():
        return f"{source} is still there"
    return None


@check("written_files_match_request")
def written_files_match_request(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """fs.write_files: each new file holds exactly its text; every file is written or kept."""
    wanted = params.get("files") or {}
    folder = Path(str(params.get("folder", "")))
    written = {Path(a["target"]).name: Path(a["target"]) for a in result.get("applied", [])
               if a.get("operation") == "create"}  # fmt: skip
    kept = {Path(k["target"]).name for k in result.get("left_alone", [])}
    problems = []
    for name, text in wanted.items():
        if name in written:
            path = written[name]
            if path.parent != folder:
                problems.append(f"{name} was written outside {folder}")
            elif not path.is_file() or path.read_bytes() != str(text).encode("utf-8"):
                problems.append(f"{name} does not hold the text it was given")
        elif name not in kept:
            problems.append(f"{name} was neither written nor left alone with a reason")
    unexpected = sorted(set(written) - set(wanted))
    if unexpected:
        problems.append(f"files nobody asked for: {', '.join(unexpected)}")
    if problems:
        return CheckResult.failed("; ".join(problems), repairable=False)
    return CheckResult.ok(f"{len(written)} written exactly, {len(kept)} already there and kept")


@check("pdf_renamed_intact")
def pdf_renamed_intact(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """pdf.index_and_rename: the catalogue was read, and a renamed PDF is the same file.

    The file at the new name must hash to the catalogued content (a rename never changes a
    byte), the old name must be free, and the new name must be the title's. A PDF with no
    clear title is not renamed, and says why.
    """
    catalogue = result.get("catalogue")
    if not isinstance(catalogue, Mapping) or not catalogue.get("sha256"):
        return CheckResult.failed("the result carries no catalogue of the PDF")
    source = Path(str(params.get("source_path")))
    moved = [c for c in result.get("applied", []) if c.get("operation") == "move"]
    if not catalogue.get("renamed"):
        if moved:
            return CheckResult.failed("the catalogue says not renamed, but a file was moved")
        if not source.is_file():
            return CheckResult.failed(f"{source.name} was not to be renamed but is gone")
        return CheckResult.ok(f"catalogued, not renamed: {catalogue.get('why_not', '-')}")
    if len(moved) != 1:
        return CheckResult.failed(f"expected one rename, {len(moved)} happened")
    target = Path(str(moved[0].get("target")))
    if target.name != catalogue.get("new_name"):
        return CheckResult.failed(f"renamed to {target.name}, planned {catalogue.get('new_name')}")
    if source.exists():
        return CheckResult.failed(f"{source.name} is still there after the rename")
    if not target.is_file():
        return CheckResult.failed(f"{target.name} is not there")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    if digest != catalogue["sha256"]:
        return CheckResult.failed(f"{target.name} is not the file that was catalogued")
    return CheckResult.ok(f"{source.name} -> {target.name}, same content (sha256 matches)")


@check("clone_is_the_repo_asked")
def clone_is_the_repo_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """gh.clone: the folder placed is a git repository of exactly the repository asked for,
    at the commit reported, read back from the disk with git itself."""
    import subprocess

    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    repo = str(params.get("repo") or "")
    target = Path(str(result.get("path") or ""))
    if not (target / ".git").is_dir():
        return CheckResult.failed(f"{target} is not a git repository")
    try:
        git = resolve_binary("git")
    except BinaryUnavailableError as error:
        return CheckResult.failed(str(error))

    def read(*args: str) -> str:
        done = subprocess.run(  # noqa: S603 - a fixed program and argument list
            [str(git), "-C", str(target), *args], capture_output=True, text=True, check=False,
            env={"GIT_CONFIG_NOSYSTEM": "1"}, timeout=60,
        )  # fmt: skip
        return done.stdout.strip()

    origin = read("config", "--get", "remote.origin.url")
    if origin.lower() != f"https://github.com/{repo}.git".lower():
        return CheckResult.failed(f"its origin is {origin or 'missing'}, not github.com/{repo}")
    head = read("rev-parse", "HEAD")
    if head != result.get("commit"):
        return CheckResult.failed(f"it is at {head[:12] or 'no commit'}, not the reported commit")
    return CheckResult.ok(f"{target.name} is github.com/{repo} at {head[:12]}")


@check("post_is_what_was_confirmed")
def post_is_what_was_confirmed(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """social.post_bluesky: exactly one post exists, and what Bluesky holds (read back after
    posting) is exactly the text the person confirmed. Never repairable: posting again would
    post twice."""
    posted = result.get("posted")
    if not isinstance(posted, list) or len(posted) != 1:
        return CheckResult.failed("the result does not report exactly one post")
    post = posted[0]
    url, uri = str(post.get("url") or ""), str(post.get("uri") or "")
    if not url.startswith("https://bsky.app/profile/") or not uri.startswith("at://"):
        return CheckResult.failed("the post's address is missing; look on your Bluesky profile")
    confirmed = post.get("confirmed_text")
    if confirmed is None:
        return CheckResult.failed(f"posted at {url}, but {post.get('check') or 'not read back'}")
    asked = str(params.get("text") or "").strip()
    if confirmed != asked:
        return CheckResult.failed(
            f"Bluesky holds different text from what was confirmed ({len(confirmed)} characters "
            f"against {len(asked)}); see {url}"
        )
    return CheckResult.ok(f"posted and read back word for word: {url}")


@check("app_action_done")
def app_action_done(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """ui.click, ui.type_text, office.new_document: the planned action was carried out in the
    application, and the application said so (its control pattern ran, or COM returned)."""
    done, skipped = result.get("done"), result.get("skipped")
    if not isinstance(done, list) or not isinstance(skipped, list):
        return CheckResult.failed("the result does not say what was done in the application")
    if skipped:
        first = skipped[0]
        return CheckResult.failed(f"not done: {first.get('target')}: {first.get('reason')}")
    if not done:
        return CheckResult.failed("nothing was done in the application")
    first = done[0]
    return CheckResult.ok(f"{first.get('action')} '{first.get('target')}' in {first.get('where')}")


@check("paper_download_is_the_paper_asked")
def paper_download_is_the_paper_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """paper.download: exactly one file was created, it is at the confirmed path, and its
    bytes on disk hash to what ``apply`` actually fetched — never trusted from the result
    alone."""
    created = [c for c in result.get("applied", []) if c.get("operation") == "create"]
    if len(created) != 1:
        return CheckResult.failed(f"expected one file created, {len(created)} were")
    path = Path(str(result.get("path") or ""))
    if str(created[0].get("target")) != str(path):
        return CheckResult.failed(f"created {created[0].get('target')}, but {path} was planned")
    if not path.is_file():
        return CheckResult.failed(f"{path} is not there")
    sha256 = str(result.get("sha256") or "")
    if not sha256:
        return CheckResult.failed("the result carries no hash to check the file against")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != sha256:
        return CheckResult.failed(f"{path.name} does not match what apply fetched")
    if content[:4] != b"%PDF":
        return CheckResult.failed(f"{path.name} does not look like a PDF")
    return CheckResult.ok(f"{path.name} is the PDF that was fetched, byte for byte")


@check("browser_opened_as_asked")
def browser_opened_as_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """browser.open_url, browser.search: the one address opened is the one asked for (the
    address itself, or the engine's results page for the words asked), and it is still one a
    browser may be given. Opening cannot be observed from here (the browser is another
    program), so this checks what can be."""
    from vesper.core import browserwords

    opened = result.get("opened")
    if not isinstance(opened, list) or len(opened) != 1:
        return CheckResult.failed(f"expected one address to be opened, {opened!r} was reported")
    address = str(opened[0].get("address") or "")
    if params.get("query"):
        asked = browserwords.Search(str(params["query"]), str(params.get("engine") or "google"))
        wanted = asked.address()
    else:
        wanted = str(params.get("url") or "")
    if address != wanted:
        return CheckResult.failed(f"opened {address}, but {wanted} was asked for")
    why = browserwords.valid(address)
    if why is not None:
        return CheckResult.failed(f"what was opened is not an address to open: {why}")
    return CheckResult.ok(f"opened {address}")


@check("app_link_opened_as_asked")
def app_link_opened_as_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """settings.open, app.search (2026-10-24): the one link opened is the page or the search the
    words asked for, built again here from the parameters."""
    from vesper.core import systemwords

    opened = result.get("opened")
    if not isinstance(opened, list) or len(opened) != 1:
        return CheckResult.failed(f"expected one link to be opened, {opened!r} was reported")
    link = str(opened[0].get("link") or "")
    if params.get("uri") is not None and "app" not in params:
        wanted = str(params["uri"])
        if wanted not in systemwords.SETTINGS.values():
            return CheckResult.failed(f"{wanted} is not a settings page vesper opens")
    else:
        wanted = systemwords.AppSearch(str(params.get("app")), str(params.get("query")),
                                       bool(params.get("play"))).link()  # fmt: skip
    if link != wanted:
        return CheckResult.failed(f"opened {link}, but {wanted} was asked for")
    return CheckResult.ok(f"opened {link}")


@check("setting_took_effect")
def setting_took_effect(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """system.control (2026-10-24): the switch reads, after the change, what it was set to (the
    handler read it back; a media key cannot be read back, and says so)."""
    changed = result.get("changed")
    if not isinstance(changed, list) or len(changed) != 1:
        return CheckResult.failed(f"expected one setting to be changed, {changed!r} was reported")
    item = changed[0]
    if item.get("expected") is None:
        return CheckResult.ok("a media key was pressed (what plays cannot be read back)")
    if item.get("after") != item.get("expected"):
        return CheckResult.failed(f"it reads {item.get('after')}, not {item.get('expected')}")
    return CheckResult.ok(f"it reads {item.get('after')} now")


@check("first_result_opened")
def first_result_opened(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """browser.open_result (2026-10-24): one address opened, still one a browser may be given,
    and a result itself, never a search engine's own page (that would be browser.search's)."""
    from urllib.parse import urlsplit

    from vesper.core import browserwords

    opened = result.get("opened")
    if not isinstance(opened, list) or len(opened) != 1:
        return CheckResult.failed(f"expected one address to be opened, {opened!r} was reported")
    address = str(opened[0].get("address") or "")
    why = browserwords.valid(address)
    if why is not None:
        return CheckResult.failed(f"what was opened is not an address to open: {why}")
    engines = {urlsplit(e).hostname for e in browserwords.ENGINES.values()}
    parts = urlsplit(address)
    if parts.hostname in engines and parts.path.rstrip("/") in ("/search", "/results", ""):
        return CheckResult.failed(f"{address} is a search page, not a result")
    return CheckResult.ok(f"opened {address}, the first result")


@check("page_step_took_effect")
def page_step_took_effect(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """browser.act (2026-10-24): the one step was done, on the page as confirmed, and the tab
    shows it: a result's site, the tab switched to, a page left behind. Never repairable: a
    click is not taken again."""
    from urllib.parse import urlsplit

    done, skipped = result.get("done"), result.get("skipped") or []
    if not isinstance(done, list) or len(done) != 1 or skipped:
        reasons = "; ".join(str(s.get("reason", "")) for s in skipped if isinstance(s, Mapping))
        return CheckResult.failed(f"the step was not done{': ' + reasons if reasons else ''}")
    step = done[0]
    expect, now = step.get("expect") or {}, step.get("now") or {}
    kind = step.get("step") or params.get("step")
    at = (urlsplit(str(now.get("url") or "")).hostname or "").lower().removeprefix("www.")
    if kind == "result":
        want = str(expect.get("host") or "")
        if not at or not (at == want or at.endswith("." + want) or want.endswith("." + at)):
            return CheckResult.failed(f"{want} was to open; the tab shows {at or 'nothing'}")
        return CheckResult.ok(f"the result opened: {at}")
    if kind == "tab" and now.get("tab") != expect.get("tab"):
        return CheckResult.failed("a different tab is in front than the one confirmed")
    if kind in ("back", "forward") and (not now.get("url") or now["url"] == expect.get("from")):
        return CheckResult.failed(f"the tab did not go {kind}")
    return CheckResult.ok(f"{kind} done on {at or 'the page'}")


@check("task_ran_as_reported")
def task_ran_as_reported(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """browser.task (2026-10-24): every step taken is reported in words, and the task either
    finished or says why it stopped (a question, a step handed over, a budget). Never
    repairable: a step is not taken again."""
    steps = result.get("steps")
    if not isinstance(steps, list) or any(
        not isinstance(s, Mapping) or not s.get("kind") or not s.get("did") for s in steps
    ):
        return CheckResult.failed("the steps taken are not all reported")
    if result.get("finished"):
        return CheckResult.ok(f"done in {len(steps)} step(s)")
    if not (result.get("stopped") or result.get("question")):
        return CheckResult.failed("the task stopped without saying why")
    return CheckResult.ok(f"stopped after {len(steps)} step(s), and said why")


@goal_check("task_reached_its_end")
def task_reached_its_end(
    result: Mapping[str, Any], params: Mapping[str, Any], context: GoalContext
) -> list[Finding]:
    """browser.task, routine.run (W01): whether the task reached the end the person asked for.

    ``task_ran_as_reported`` passes an honest report of either ending, and both used to read
    "Done". A task that stopped (a question, a human check, a step that is the person's, a
    limit) leaves the rest to the person: over to them, with why. A task that finished rests
    on the planner's own "done", a report and never evidence: nothing here can read the page's
    end against the request, so it cannot be confirmed."""
    if "finished" not in result or "stopped" not in result:
        return []
    label = "the task's end"
    if result.get("finished"):
        said = str(result.get("said") or "").strip()
        told = f" ({said!r})" if said else ""
        return [Finding("task_reached_its_end", label, None,
                        f"the planner said it is done{told}; nothing independent checked the "
                        "page")]  # fmt: skip
    question = str(result.get("question") or "").strip()
    why = f"it asks you: {question}" if question else f"it stopped: {result.get('stopped')}"
    return [Finding("task_reached_its_end", label, None, why, over_to_you=True)]
