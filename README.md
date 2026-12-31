<p align="center">
  <img src="docs/sentry.svg" alt="The sentry of the SecEff Worker, a blue figure with a shield and a bolt, walks to and fro" width="100%">
</p>

# SecEff Worker

SecEff stands for "Secure and efficient". This plugin for Claude Code gives tasks to workers that run on other models, for example Kimi, GLM, DeepSeek or a model on your Mac. You can use 1 worker, or several workers beside the subagents of Claude.

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/terminal.png" alt="Claude Code in the terminal: the chat on the left, the pane SecEff Worker on the right with the task, the recommendation of Claude, the files with their findings, 4 permission switches, the model and the button Start worker"><br>
      <em>Figure 1: The SecEff Worker in the terminal. Claude wrote the draft on the left. In the pane on the right you check the task, the files and the permissions, and press "Start worker".</em>
    </td>
    <td width="50%" valign="top">
      <img src="docs/models.png" alt="The section Models of the pane SecEff Worker: Kimi and DeepSeek are added, each with its models, its host, the state of its key and the buttons Replace key, Test connection, Add, Change and Remove. Below are the buttons to add another provider"><br>
      <em>Figure 2: The section "Models" with Kimi and DeepSeek. "Add" shows more models of a provider. The buttons at the bottom add another provider.</em>
    </td>
  </tr>
</table>

- **Files are scanned before they leave your Mac.** A file with a secret, for example an API key, is locked. A file with personal data stays off until you switch it on.
- **Each worker runs apart.** It gets a copy of the files that you approve, in the sandbox of Claude Code. It never holds your API key.
- **A guard checks each request** on its way to the provider and stops the run if it finds a secret.
- **You start each worker.** Claude writes the drafts and recommends a model and permissions. All permissions start at off, and you can change each task before the start.
- **You add models in the pane.** Each provider with an Anthropic interface (Messages API) works. No file to edit, no restart.

## Requirements

- A Mac. The worker does not run on Linux, on Windows or in cloud sessions.
- Claude Code with support for panes (tested with 2.1.358).
- The command `claude` in the terminal. The desktop app alone is not enough: [setup](https://code.claude.com/docs/en/setup).
- `python3` 3.9 or newer. On a new Mac, `xcode-select --install` installs it.
- An API key of a provider, or a model on your Mac with [Ollama](https://ollama.com). The provider bills your use.
- Only for the browser: Python 3.10 or newer, or [uv](https://docs.astral.sh/uv/).

## Install

1. In Claude Code, add the marketplace and install the plugin:

   ```
   /plugin marketplace add nilsba33/seceff-worker
   /plugin install seceff-worker@seceff-worker
   ```

   Claude Code warns that a hook "may approve or rewrite every tool call", because it cannot check the hook itself. The hook approves and rewrites nothing. It only stops shell commands that start a worker or change its models and keys, so that Claude cannot do this without you. See [hooks/register.tsx](hooks/register.tsx).

2. Start a new session and enter `/seceff`. The pane "SecEff Worker" opens.
3. Press "Models" and choose a provider, for example "Kimi". Check the entries and press "Save".
4. Press "Enter key". A window of macOS asks for the API key and puts it into your keychain.
5. Press "Test connection". This sends up to 3 small paid requests.

## Models

The pane has presets for Kimi, abliteration, DeepSeek, GLM (Z.AI), OpenRouter and Ollama. "Custom" adds each other provider:

| Field | Content |
|---|---|
| Name | your name for the provider |
| Address | the Anthropic interface of the provider, for example `https://api.example.com/anthropic` |
| Models | 1 or more model names, with a comma between them |
| Context in tokens | how much text the model can read at once |
| Effort levels | some of `low, medium, high, max`. Leave it empty if the model has no levels. |

- An address must start with `https://`. Only a model on your Mac can use `http://127.0.0.1`.
- A key belongs to the host for which you entered it. If the address changes to another host, the plugin asks for a new key.
- The names in the presets are from the documentation of the providers in December 2026.
- "Add" reads the list of models of the provider (free of charge) and shows those that you do not have, the newest first. Choose one. The plugin tests it with up to 3 small paid requests and adds it if it works.
- If a provider has no such list, add the name of the model with "Change".
- A provider that offers only an OpenAI interface does not work.

## Use

1. Tell Claude what you want, for example: "Give this comparison to a worker on Kimi" or "Split this review: 1 worker on GLM, 1 worker on DeepSeek, and 1 subagent. Then put the results together."
2. A draft for each worker appears in the pane. Change the text if necessary.
3. Press "Apply recommendation", or choose the model and the permissions yourself.
4. Check the files. Add files or a folder if something is missing.
5. Press "Start worker" for each worker. If all files are off, the button says "Start without files" and needs a second click. At most 3 run at the same time, the others wait (setting `max_runs`). "Stop" ends a worker. The sentry at the foot of the pane walks while a worker runs, and stands at the left if none runs.
6. Claude gets the results as soon as the started workers have ended. If 1 worker fails, the others go on and Claude gets the reason.

Each run gets its own folder `seceff/<date>_<time>_<title>-<id>/` (time in UTC) in your project:

| Path | Content |
|---|---|
| `task.md` | the task as you started it |
| `out/results/` | files that the worker made or changed |
| `out/report.json` | status, model, permissions, tokens, last text of the worker |
| `out/guard.jsonl` | log of the guard, without content |
| `out/worker_protocol.jsonl` | full log of the worker |

Results can hold private data. Add `seceff/` to the `.gitignore` of your project.

## Scan

The scan runs on your Mac and sends nothing. It reads text files, source code, PDF with text, DOCX, XLSX and PPTX.

| Level | What it finds | What happens |
|---|---|---|
| Locked | API keys and tokens (Anthropic, OpenAI, OpenRouter, GitHub, GitLab, AWS, Slack, Google, Stripe, Hugging Face, JWT), private keys, passwords in the usual forms, for example `DB_PASSWORD=…` or `password: "…"`, entries of your personal list | The file cannot go to a worker. |
| To check | email addresses, IBANs and card numbers (with a check of the checksum), phone numbers, birth dates, street addresses, files that the scan cannot read | The file is off until you switch it on. |
| Hint | possible names of persons, IP addresses | The pane only shows it. |

- A file that you add is on if it has no finding. A file that Claude proposes is off until you take it over.
- A task cannot name a file outside of the approved files with `@`. Claude Code would put its content into the request without a check.
- If a new file appears in a folder before the start, the task goes back to you.
- A single file reaches the worker without its folder. A folder keeps its structure. Links, `.git`, `node_modules`, virtual environments and `seceff/` (tasks and results of other workers) are left out. A folder can hold at most 500 files.
- Pictures, scans and other binary files are "not checkable". You can still switch them on.
- For PDF, DOCX, XLSX and PPTX, the worker also gets the text as `<name>.txt`.

During the run, the guard checks each request again. It always stops private keys, your personal list, and keys and tokens in a known form. It does not stop passwords and JWT. If web and browser are off, it also stops email addresses, IBANs and card numbers that were not in the approved files or in the task.

The scan finds patterns. It does not understand your text, so read what you approve. See [SECURITY.md](SECURITY.md) for the limits.

### Personal list (optional)

You define this list yourself. It holds words that must never go to a provider, for example your surname, the name of a client or a project name.

Create the plain text file `~/.config/seceff-worker/personal.txt` with 1 entry for each line:

```
# Lines with # are comments
Example
jane.example@example.org
Example Client Ltd
+49 170 0000000
```

- An entry is plain text with at least 4 characters. The list does not support code, patterns or Markdown.
- The search ignores upper and lower case. It also finds umlauts in other spellings, `name (at) domain` and URL encoding. During the run, the guard also finds Base64.
- An entry also matches inside a longer word. The entry `Mark` also matches `markdown`.
- Do not use common words. Each request also holds the instructions of Claude Code, so a common word can stop each run at once.
- Numbers match only in the same spelling.

## Permissions

| Switch | What it permits |
|---|---|
| Run scripts | Bash inside the sandbox |
| Install packages | access to PyPI for pip and uv. It has an effect only together with "Run scripts". |
| Read the web | WebFetch and WebSearch. Together with "Run scripts", the scripts also get internet access. |
| Browser | Chromium with JavaScript, clicks and forms, in its own cage |

Some providers do not support WebSearch. In that case, give the URLs in the task or use the browser.

### Browser

The browser is not part of the plugin. If you switch "Browser" on for the first time, the pane shows the button "Install browser". It installs [Scrapling](https://github.com/D4Vinci/Scrapling) and Chromium. Both need about 900 MB on the disk. The installation takes about 1 to 5 minutes.

- Location: `~/.local/share/seceff-worker` and the Playwright cache `~/Library/Caches/ms-playwright`.
- To remove it, delete `~/.local/share/seceff-worker`. Chromium stays in the Playwright cache. Delete that folder only if no other project uses Playwright.
- For PDF pages from the web, also install `poppler`. For DOCX, install `pandoc`.

The browser hides signs of automation and can pass some bot checks. Follow the terms of the web pages that you open.

## Limits

Read [SECURITY.md](SECURITY.md) before you use private data. The most important limit: the provider receives the task, the approved files and everything that the worker reads.

A run ends after 30 turns or 45 minutes. Change this in the plugin configuration (`/plugin configure seceff-worker@seceff-worker`: `max_turns`, `max_minutes`, `max_runs`).

If you close the session, a started worker runs to its end and its folder holds the result. The pane of a new session does not show it, and Claude gets no message.

A worker cannot wait for the result of another worker. For work in steps, ask Claude to start the next worker with the result of the first.

## If something fails

| Message in the pane | What to do |
|---|---|
| `The API key … is missing` | Press "Enter key". |
| `The provider refused the key (HTTP 401)` | The key is wrong or expired. Press "Replace key" in the section Models. |
| `Address or model not found (HTTP 404)` | Compare the address and the model name with the documentation of the provider. |
| `the answer has not the form of the Anthropic Messages API` | The address leads to another interface. Look for "Anthropic" or "Claude Code" in the documentation of the provider. |
| `The command claude is missing` | Install Claude Code for the terminal. |
| `The check failed` or `The worker did not start` | Run `python3 --version` in the terminal. If it fails, run `xcode-select --install`. |
| `secret in the content` | A request held a key or a token, for example from a file that a script made. Look at `out/worker_protocol.jsonl`. |
| `personal data in the content` | A request held an entry of your personal list, or an email address, IBAN or card number that you did not approve. Change the task, the files or the list. |
| `Limit of 30 turns reached` | Split the task, or change `max_turns`. |
| `provider filter` | The provider refused the content. |
| `Browser installation failed` | Read the log `~/.local/share/seceff-worker/web_setup.log`. |

## Remove

1. In the pane, press "Models", then "Remove" for each provider. This also deletes its key from the keychain.
2. Run `/plugin uninstall seceff-worker@seceff-worker`.
3. Delete `~/.config/seceff-worker` and `~/.local/share/seceff-worker`.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE). This project is not connected to Anthropic or to a provider of the presets.
