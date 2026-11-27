// vesper in VS Code (2026-11-27, documents/github-expert.md section 5).
//
// The extension starts vesper as its own child process (`python -m vesper.cli.main vscode
// serve`: vesper's own Python, fixed arguments, no shell) and talks to it over stdin and stdout,
// one JSON message a line. Everything is done by vesper on its own request path, with its gate,
// its undo journal and its trace; this extension only sends the owner's words with the workspace
// folder, and shows what vesper says. A question the gate asks is shown as a modal dialog with
// the exact change; what cannot be taken back (a push, a merge, a comment) also needs a typed
// "yes". The extension reaches nothing over the network and never runs git itself.
"use strict";

const vscode = require("vscode");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

let child = null;
let buffer = "";
let output = null;
let statusItem = null;
let statusTimer = null;
let phrases = [];
let nextId = 1;
const pending = new Map(); // request id -> { resolve, words }

// ------------------------------------------------------------------ the child process
function launcher() {
  const configured = vscode.workspace.getConfiguration("vesper").get("python");
  if (configured) return { python: configured, cwd: undefined };
  const file = path.join(__dirname, "launcher.json");
  if (fs.existsSync(file)) {
    try {
      return JSON.parse(fs.readFileSync(file, "utf8"));
    } catch (error) {
      return null;
    }
  }
  return null;
}

function start() {
  if (child) return true;
  const where = launcher();
  if (!where || !where.python || !fs.existsSync(where.python)) {
    vscode.window.showErrorMessage(
      "vesper is not set up for VS Code: run `vesper vscode setup` in a terminal and install the " +
        "extension it makes, or set vesper.python to vesper's .venv\\Scripts\\python.exe."
    );
    return false;
  }
  child = spawn(where.python, ["-m", "vesper.cli.main", "vscode", "serve"], {
    cwd: where.cwd || undefined,
    stdio: ["pipe", "pipe", "pipe"],
    windowsHide: true,
    shell: false,
  });
  buffer = "";
  child.stdout.on("data", (chunk) => {
    buffer += chunk.toString("utf8");
    let end;
    while ((end = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, end).trim();
      buffer = buffer.slice(end + 1);
      if (!line) continue;
      let message;
      try {
        message = JSON.parse(line);
      } catch (error) {
        output.appendLine("(a line from vesper that is not JSON was ignored)");
        continue;
      }
      receive(message);
    }
  });
  child.stderr.on("data", (chunk) => output.append(chunk.toString("utf8")));
  child.on("exit", () => {
    child = null;
    for (const [, waiting] of pending) waiting.resolve({ type: "error", message: "vesper stopped" });
    pending.clear();
  });
  send({ type: "hello" });
  return true;
}

function send(message) {
  if (!child) return false;
  child.stdin.write(JSON.stringify(message) + "\n");
  return true;
}

function stop() {
  if (!child) return;
  send({ type: "bye" });
  const going = child;
  setTimeout(() => going && going.kill(), 2000);
  child = null;
}

// ------------------------------------------------------------------ vesper's messages
async function receive(message) {
  switch (message.type) {
    case "ready":
      phrases = message.phrases || [];
      return;
    case "text":
      output.append(message.piece || "");
      return;
    case "progress":
      output.appendLine("  " + (message.line || ""));
      return;
    case "question": {
      const value = message.kind === "choose" ? await choose(message) : await confirm(message);
      send({ type: "answer", qid: message.qid, value });
      return;
    }
    case "status":
      showStatus(message);
      return;
    case "result":
    case "error": {
      const waiting = pending.get(message.id);
      if (waiting) {
        pending.delete(message.id);
        waiting.resolve(message);
      } else if (message.type === "error") {
        output.appendLine("vesper: " + (message.message || "an error"));
      }
      return;
    }
    default:
      return;
  }
}

async function confirm(question) {
  const rows = (question.rows || []).map((row) => `${row[0]}: ${row[1]}`);
  const why = (question.reasons || []).length ? ["", "Why it asks: " + question.reasons.join("; ")] : [];
  const yes = question.yes || "Go ahead";
  const picked = await vscode.window.showWarningMessage(
    question.title || "vesper asks before it goes ahead",
    { modal: true, detail: rows.concat(why).join("\n") },
    yes
  );
  if (picked !== yes) return false;
  if (question.always) {
    const typed = await vscode.window.showInputBox({
      prompt: "This cannot be taken back. Type yes to go ahead.",
      placeHolder: "yes",
      ignoreFocusOut: true,
    });
    return (typed || "").trim().toLowerCase() === "yes";
  }
  return true;
}

async function choose(question) {
  const items = (question.options || []).map((option, index) => ({
    label: option.label,
    description: option.id,
    index,
  }));
  const picked = await vscode.window.showQuickPick(items, {
    placeHolder: question.title || "Which one did you mean?",
  });
  return picked ? picked.index : null;
}

// ------------------------------------------------------------------ asking vesper
function folder() {
  const editor = vscode.window.activeTextEditor;
  if (editor) {
    const owner = vscode.workspace.getWorkspaceFolder(editor.document.uri);
    if (owner) return owner.uri.fsPath;
  }
  const folders = vscode.workspace.workspaceFolders || [];
  return folders.length ? folders[0].uri.fsPath : "";
}

function ask(words) {
  if (!start()) return Promise.resolve(null);
  const id = `r${nextId++}`;
  output.appendLine("");
  output.appendLine(`> ${words}`);
  return vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: `vesper: ${words}`, cancellable: false },
    () =>
      new Promise((resolve) => {
        pending.set(id, { resolve, words });
        send({ type: "ask", id, text: words, folder: folder() });
      })
  ).then((answer) => {
    show(answer);
    refreshStatus();
    return answer;
  });
}

function show(answer) {
  if (!answer) return;
  if (answer.type === "error") {
    output.appendLine("vesper: " + answer.message);
    vscode.window.showErrorMessage("vesper: " + answer.message);
    return;
  }
  const view = answer.view || {};
  const said = answer.said || view.headline || answer.status;
  output.appendLine(said);
  for (const field of view.fields || []) {
    const value = field.value;
    if (Array.isArray(value)) {
      for (const item of value) output.appendLine("  " + (typeof item === "string" ? item : formatRow(item)));
    } else if (value && typeof value === "string" && value !== said) {
      output.appendLine(value);
    }
  }
  if (view.footer) output.appendLine(`-- ${view.footer} | trace ${String(answer.trace || "").slice(0, 8)}`);
  const link = (view.fields || []).find((field) => field.name === "link" || field.name === "url");
  const good = ["executed", "answered", "recovered"].includes(answer.status);
  const tell = good ? vscode.window.showInformationMessage : vscode.window.showWarningMessage;
  const buttons = link && link.value ? ["Open on GitHub", "Show details"] : ["Show details"];
  tell("vesper: " + said, ...buttons).then((picked) => {
    if (picked === "Open on GitHub") vscode.env.openExternal(vscode.Uri.parse(link.value));
    if (picked === "Show details") output.show(true);
  });
}

function formatRow(item) {
  if (!item || typeof item !== "object") return String(item);
  const parts = [item.title, item.detail, item.url].filter(Boolean);
  return parts.join("  ") || JSON.stringify(item);
}

function quoted(words) {
  const text = words.trim();
  if (!text) return "";
  if (!text.includes('"')) return `"${text}"`;
  if (!text.includes("'")) return `'${text}'`;
  return `"${text.replace(/"/g, "")}"`;
}

async function askWith(prompt, build, placeHolder) {
  const value = await vscode.window.showInputBox({ prompt, placeHolder, ignoreFocusOut: true });
  if (value === undefined) return null;
  return ask(build(value.trim()));
}

async function askNumber(what, build) {
  const value = await vscode.window.showInputBox({
    prompt: `Which ${what}? Its number`,
    placeHolder: "12",
    validateInput: (text) => (/^#?\d{1,7}$/.test(text.trim()) ? null : "a number, like 12"),
  });
  if (value === undefined) return null;
  return ask(build(value.trim().replace(/^#/, "")));
}

// ------------------------------------------------------------------ the status bar
function showStatus(state) {
  if (!statusItem) return;
  if (!state.repository) {
    statusItem.hide();
    return;
  }
  const parts = [`$(git-branch) ${state.branch || "(no branch)"}`];
  if (state.ahead) parts.push(`$(arrow-up)${state.ahead}`);
  if (state.behind) parts.push(`$(arrow-down)${state.behind}`);
  if (state.changed) parts.push(`$(circle-filled)${state.changed}`);
  statusItem.text = parts.join(" ") + "  vesper";
  statusItem.tooltip = (state.said || "") + "\nClick for what vesper can do here.";
  statusItem.show();
}

function refreshStatus() {
  if (!statusItem || !vscode.workspace.getConfiguration("vesper").get("statusBar")) return;
  const where = folder();
  if (!where || !start()) return;
  send({ type: "status", id: `s${nextId++}`, folder: where });
}

async function menu() {
  const picks = [
    ["Commit my changes", "vesper.commit"], ["Commit and push", "vesper.commitAndPush"],
    ["Commit, push and open a pull request", "vesper.ship"], ["Push my branch", "vesper.push"],
    ["Pull the latest changes", "vesper.pull"], ["Open a pull request", "vesper.openPr"],
    ["Check CI", "vesper.ci"], ["Why did CI fail", "vesper.ciLogs"],
    ["My open pull requests", "vesper.myPrs"], ["What waits for my review", "vesper.reviews"],
    ["Ask in my own words", "vesper.ask"], ["Everything I can say", "vesper.help"],
  ].map(([label, command]) => ({ label, command }));
  const picked = await vscode.window.showQuickPick(picks, { placeHolder: "vesper" });
  if (picked) vscode.commands.executeCommand(picked.command);
}

async function help() {
  if (!start()) return;
  const items = [];
  for (const [group, words] of phrases) {
    for (const phrase of words) items.push({ label: phrase, description: group });
  }
  const picked = await vscode.window.showQuickPick(items, {
    placeHolder: "Pick one to send as it is, or press Escape (you can type your own with vesper: Ask)",
    matchOnDescription: true,
  });
  if (picked) ask(picked.label);
}

// ------------------------------------------------------------------ the commands
function activate(context) {
  output = vscode.window.createOutputChannel("vesper");
  statusItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 100);
  statusItem.command = "vesper.menu";
  const commands = {
    "vesper.ask": () => askWith("What should vesper do?", (text) => text, "push my branch"),
    "vesper.commit": () =>
      askWith(
        "Commit message (empty: vesper drafts one from your diff and shows it first)",
        (text) => (text ? `commit my changes as ${quoted(text)}` : "commit my changes")
      ),
    "vesper.commitAndPush": () =>
      askWith(
        "Commit message (empty: vesper drafts one and shows it first)",
        (text) => (text ? `commit and push my changes with message ${quoted(text)}` : "commit and push my changes")
      ),
    "vesper.ship": async () => {
      const message = await vscode.window.showInputBox({
        prompt: "Commit message (empty: vesper drafts one and shows it first)",
        ignoreFocusOut: true,
      });
      if (message === undefined) return null;
      const title = await vscode.window.showInputBox({
        prompt: "Pull request title (empty: vesper drafts one from the commits)",
        ignoreFocusOut: true,
      });
      if (title === undefined) return null;
      const commit = message.trim() ? `commit my changes as ${quoted(message)} and push` : "commit and push";
      const pr = title.trim() ? ` and open a pull request titled ${quoted(title)}` : " and open a pull request";
      return ask(commit + pr);
    },
    "vesper.push": () => ask("push my branch"),
    "vesper.pull": () => ask("pull the latest changes"),
    "vesper.openPr": () =>
      askWith(
        "Pull request title (empty: vesper drafts one from the commits)",
        (text) => (text ? `open a pull request titled ${quoted(text)}` : "open a pull request")
      ),
    "vesper.myPrs": () => ask("show my open prs"),
    "vesper.reviews": () => ask("what's waiting for my review"),
    "vesper.summarizePr": () => askNumber("pull request", (n) => `summarize pr ${n}`),
    "vesper.mergePr": async () => {
      const how = await vscode.window.showQuickPick(
        [
          { label: "Merge", words: "merge" },
          { label: "Squash and merge", words: "squash and merge" },
          { label: "Rebase and merge", words: "rebase and merge" },
        ],
        { placeHolder: "How should it be merged?" }
      );
      if (!how) return null;
      return askNumber("pull request", (n) => `${how.words} pr ${n}`);
    },
    "vesper.ci": () => ask("check ci"),
    "vesper.ciLogs": () => ask("show the ci logs"),
    "vesper.issues": () => ask("my issues"),
    "vesper.inbox": () => ask("what's happening on github"),
    "vesper.status": () => ask("git status"),
    "vesper.help": () => help(),
    "vesper.menu": () => menu(),
    "vesper.restart": () => {
      stop();
      return start();
    },
  };
  for (const [name, run] of Object.entries(commands)) {
    context.subscriptions.push(vscode.commands.registerCommand(name, run));
  }
  context.subscriptions.push(output, statusItem);
  context.subscriptions.push(vscode.workspace.onDidSaveTextDocument(() => refreshStatus()));
  context.subscriptions.push(vscode.window.onDidChangeWindowState((state) => state.focused && refreshStatus()));
  statusTimer = setInterval(refreshStatus, 30000);
  refreshStatus();
}

function deactivate() {
  if (statusTimer) clearInterval(statusTimer);
  stop();
}

module.exports = { activate, deactivate };
