# Contributing

1. Open an issue before a large change.
2. Keep a change small, with 1 topic for each pull request.
3. Write code, comments and texts in English.
4. Add a test for each fix.
5. Run the checks:

```bash
python3 -m unittest discover -s tests -v
claude plugin test .
claude plugin validate .
```

The Python tests use a fake model on `127.0.0.1`. They need no API key and cost nothing. Tests that start a worker are skipped if the command `claude` is missing, for example on GitHub. The browser tests are skipped if the browser is not installed.

If the plugin is active in your session, it also stops harmless shell commands that name the start script, for example `cat`. Use the Read tool, or switch the plugin off.

## Files

| Path | Content |
|---|---|
| `hooks/register.tsx` | events and the 2 tools `delegate` and `status` |
| `hooks/runs.ts` | drafts, queue, start, results |
| `hooks/models.ts`, `tools/providers.py` | providers, keys, connection test |
| `hooks/pane.tsx` | the pane |
| `hooks/figure.tsx` | the sentry at the foot of the pane |
| `tools/scan.py`, `tools/textmatch.py` | the scan and the personal list |
| `tools/seceff_worker.py` | 1 run: work copy, sandbox, results |
| `tools/guard.py` | the local proxy between a worker and its provider |

## Add a preset

A user can add each provider in the pane. A preset only fills in the form. The provider must offer the Anthropic Messages API.

1. Add an entry to `tools/presets.json`. Take each value from the documentation of the provider and name the page in the pull request.
2. Add the provider in the pane and press "Test connection". This sends up to 3 small paid requests. Name the result in the pull request.
