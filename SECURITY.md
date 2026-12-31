# Security

## Report a problem

Report a security problem through GitHub: tab "Security", then "Report a vulnerability". Do not open a public issue for it. Never put an API key or personal data into a report.

Only the latest version gets fixes.

## What the worker protects

- **Files:** the worker reads a work copy with the files that you approved. The sandbox of Claude Code blocks your home folder, other volumes and the temp folders. Settings, hooks and MCP servers in the approved files have no effect. A task that names another file with `@` does not start. With Scripts on, system folders such as `/etc` and `/opt` stay readable.
- **Secrets:** the scan locks a file with a known key, a token, a private key or a password. The worker scans its copy again before the start. The guard stops the run if a request holds a clear key pattern.
- **Personal data:** a file with an email address, an IBAN, a card number, a phone number, a birth date or a street address is off until you switch it on. With Web and Browser off, the guard also stops an email address, an IBAN or a card number that was in no approved file and not in the task.
- **API key:** the key is in the macOS keychain, under the name of the provider and its host. The worker holds only a dummy key. The guard puts in the real key on the way to the provider. If the provider redirects to another address, the guard ends the run. If the address of a provider changes to another host, the old key does not go there.
- **Start and permissions:** Claude can only write drafts and recommend. Files that Claude proposes and all permissions are off until you act.
- **Results:** Claude gets the text of a worker between 2 random marks, with the note that it is data and no instruction.
- **Services on your Mac:** the browser cannot reach them. WebFetch and the browser also refuse a URL that leads to an address in your local network.

## What the worker does not protect

- The provider receives the task text, the approved files and everything that the worker reads during the run.
- The scan finds patterns. It does not find a business secret, a name without a list entry, a password in running text, or a value in an unusual form. Names of persons are only hints.
- The scan does not read pictures, scans, audio, archives and embedded files.
- With Web or Browser on, the worker can send content of the work copy to the internet. The guard checks only the way to the provider. Then it also lets new email addresses, IBANs and card numbers pass, because web pages are full of them.
- With Scripts on, the worker runs code on your Mac inside the sandbox.
- The guard does not find split or translated text, and no other encodings such as hex. It finds Base64 only for entries of your personal list.
- An email address, an IBAN or a card number that the model wrote itself passes, because the provider has it already.
- A result can hold a wrong statement or a hidden instruction. The note for Claude lowers this risk, it does not remove it. Check results before you use them.
- A web page can redirect the browser to a device in your local network. With Scripts and Web on, a script can possibly reach such a device too. The address check runs before the request, so a name server that changes its answer (DNS rebinding) can pass it.
- The account name of your Mac and, with Scripts on, your full name can reach the provider, for example in a path. If you do not want this, add them to your personal list. Then a run can stop often.
- Other programs under your account can read the keys of this plugin from the keychain with the command `security`.
- The block that keeps Claude from starting a worker, changing a model or reading a key looks for names in shell commands. It stops a mistake, not a deliberate bypass.
