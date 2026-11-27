# vesper for VS Code

Your vesper assistant inside VS Code. Ask in your own words (Ctrl+Alt+V), or use the commands:

- **Commit my changes**: your message, or one vesper drafts from your diff and shows you first. On
  the default branch the commit goes on a new branch (it changes only through pull requests).
- **Commit and push**, **Commit, push and open a pull request**, **Push my branch**, **Pull the
  latest changes**, **Open a pull request**.
- **Check CI**, **Why did CI fail** (the failing job's error lines), **My open pull requests**,
  **What waits for my review**, **Summarize a pull request**, **Merge a pull request**, **My
  issues**, **What's happening on GitHub**.
- **Everything I can say**: every phrasing vesper reads, to pick and send.

The status bar shows your branch, how it stands against GitHub and how much is changed.

**Everything is done by vesper**, on its own request path: its rules decide what you asked, its
confirmation shows the exact change before anything happens, its undo journal can take back a
commit, a switch, a stash, a pull, a pull request it opened or a label it put on, and every request
is in its trace. What cannot be taken back (a push, a merge, a comment, an issue) also asks you to
type yes. This extension only sends your words with the workspace folder, and shows what vesper
says. It reaches nothing over the network and never runs git itself.

Set up with `vesper vscode setup` (it makes this extension for your vesper); changes on GitHub need
the write token, `vesper github setup`.
