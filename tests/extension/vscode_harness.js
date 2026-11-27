// Runs src/vesper/api/vscode_extension/extension.js under Node with a stand-in `vscode` module
// and a stand-in vesper process (tests/test_vscode.py runs it when Node is on this machine).
// Prints one JSON line of what happened; the Python test reads it.
"use strict";

const Module = require("module");
const path = require("path");
const { EventEmitter } = require("events");

const sent = [];
const shown = { info: [], warning: [], error: [] };
const answers = { warning: [], input: [], quickPick: [] };
const registered = {};
let child = null;

function fakeChild() {
  const proc = new EventEmitter();
  proc.stdout = new EventEmitter();
  proc.stderr = new EventEmitter();
  proc.stdin = { write: (line) => sent.push(JSON.parse(line)) };
  proc.kill = () => {};
  child = proc;
  return proc;
}

const vscode = {
  workspace: {
    getConfiguration: () => ({ get: (key) => (key === "python" ? process.execPath : false) }),
    getWorkspaceFolder: () => null,
    workspaceFolders: [{ uri: { fsPath: "D:\\code\\app" } }],
    onDidSaveTextDocument: () => ({ dispose() {} }),
  },
  window: {
    activeTextEditor: null,
    createOutputChannel: () => ({ append() {}, appendLine() {}, show() {}, dispose() {} }),
    createStatusBarItem: () => ({ show() {}, hide() {}, dispose() {} }),
    showWarningMessage: async (title, options, ...buttons) => {
      shown.warning.push({ title, modal: !!(options && options.modal), buttons });
      return answers.warning.shift();
    },
    showInformationMessage: async (text) => {
      shown.info.push(text);
      return undefined;
    },
    showErrorMessage: async (text) => {
      shown.error.push(text);
      return undefined;
    },
    showInputBox: async () => answers.input.shift(),
    showQuickPick: async (items) => {
      const index = answers.quickPick.shift();
      return index === undefined ? undefined : items[index];
    },
    withProgress: (options, task) => task(),
    onDidChangeWindowState: () => ({ dispose() {} }),
  },
  commands: {
    registerCommand: (name, run) => {
      registered[name] = run;
      return { dispose() {} };
    },
    executeCommand: (name) => registered[name](),
  },
  env: { openExternal() {} },
  Uri: { parse: (text) => text },
  ProgressLocation: { Notification: 15 },
  StatusBarAlignment: { Left: 1 },
};

const load = Module._load;
Module._load = function (request, parent, isMain) {
  if (request === "vscode") return vscode;
  if (request === "child_process") return { spawn: () => fakeChild() };
  return load.call(this, request, parent, isMain);
};

const extension = require(path.resolve(__dirname, "../../src/vesper/api/vscode_extension/extension.js"));

function reply(message) {
  child.stdout.emit("data", Buffer.from(JSON.stringify(message) + "\n"));
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 10));

(async () => {
  const context = { subscriptions: [] };
  extension.activate(context);
  await tick();
  const result = { commands: Object.keys(registered).sort() };

  // 1. a push: the words sent, the folder in front, the modal and a typed yes for what always asks
  const pushing = vscode.commands.executeCommand("vesper.push");
  await tick();
  const ask = sent.find((m) => m.type === "ask");
  result.ask = ask;
  answers.warning.push("Push the branch");
  answers.input.push("yes");
  reply({ type: "question", id: ask.id, qid: "q1", kind: "confirm", title: "Push 1 commit?",
          yes: "Push the branch", rows: [["Operation", "git.push"]], always: true, reasons: [] });
  await tick();
  result.pushAnswer = sent.find((m) => m.type === "answer" && m.qid === "q1");
  reply({ type: "result", id: ask.id, status: "executed", said: "Pushed 1 commit.", view: {} });
  await pushing;
  result.info = shown.info.slice();

  // 2. what always asks, the modal said yes but the typed word was not yes: declined
  answers.warning.push("Merge");
  answers.input.push("ok");
  reply({ type: "question", id: "r9", qid: "q2", kind: "confirm", title: "Merge?", yes: "Merge",
          rows: [], always: true, reasons: [] });
  await tick();
  result.typedNo = sent.find((m) => m.type === "answer" && m.qid === "q2");

  // 3. the modal closed (Escape): declined, and nothing typed is asked for
  answers.warning.push(undefined);
  reply({ type: "question", id: "r9", qid: "q3", kind: "confirm", title: "Commit?", yes: "Commit",
          rows: [], always: false, reasons: [] });
  await tick();
  result.escaped = sent.find((m) => m.type === "answer" && m.qid === "q3");

  // 4. a close call: the person picks the second
  answers.quickPick.push(1);
  reply({ type: "question", id: "r9", qid: "q4", kind: "choose", title: "Which?",
          options: [{ label: "a", id: "x.a" }, { label: "b", id: "x.b" }] });
  await tick();
  result.chose = sent.find((m) => m.type === "answer" && m.qid === "q4");

  // 5. a commit with a message: the words vesper is sent
  answers.input.push('fix the "parser"');
  const committing = vscode.commands.executeCommand("vesper.commit");
  await tick();
  const commit = sent.filter((m) => m.type === "ask").pop();
  result.commitWords = commit.text;
  reply({ type: "result", id: commit.id, status: "declined", said: "Nothing was run.", view: {} });
  await committing;
  result.warnings = shown.warning.map((w) => ({ title: w.title, modal: w.modal }));

  process.stdout.write(JSON.stringify(result) + "\n");
  extension.deactivate();
  process.exit(0);
})().catch((error) => {
  process.stdout.write(JSON.stringify({ crashed: String(error && error.stack) }) + "\n");
  process.exit(1);
});
