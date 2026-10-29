# OpenAI pin matching

In **Settings → OpenAI Pin Matching**, enter an OpenAI API key and select a
model, reasoning effort and minimum confidence. The key is kept in the operating
system credential store, outside settings JSON and library repositories. Windows
uses Credential Manager, macOS uses Keychain, and Linux needs an unlocked
Secret Service or KWallet session. Plaintext keyring backends are rejected.

The key is masked. **Show** requires confirmation every time and hides it again
after 30 seconds or when Settings closes. Editing the key and saving Settings
does not contact OpenAI. **Test connection** explicitly sends a small API request
to check the selected configuration. API usage is billed to the API account.

**AI auto match pin modes for new parts** is off by default. When enabled, Add,
Add & Edit and manual GUI imports research every pin using online sources,
preferably the original manufacturer's datasheet. Component metadata and pin
data are sent to OpenAI. Models and 3D geometry are not uploaded.

The defaults are `gpt-5.4-mini`, `medium` reasoning and a 95% minimum confidence.
Automatic acceptance requires **strictly greater** confidence: 95% requires 96–100%,
and a 100% minimum always requires review. Confidence is the model's estimate
for the entire assignment, not a statistically calibrated guarantee.

The app independently checks all pin occurrence IDs, allowed KiCad modes and
research source references. Missing, duplicate or unknown pins, `unspecified`,
unresolved inheritance, missing sources and invalid responses prevent automatic
acceptance. If the library changed during research, stale suggestions are
discarded. The part remains imported even if AI matching fails.

When review is needed, the Pin Mode Matching editor shows confidence, specific
failure reasons and clickable sources. Valid AI proposals are prefilled and the
local matcher prepares remaining pins. If another component has unsaved edits
or a different library is selected, review waits until it can open safely.

**Ask ChatGPT** in the pin editor runs the same research on demand. It preserves
manual selections, including changes made while a request is running, and always
requires **Save** or **Apply**. In the pad/pin mapping editor, Apply changes only
the in-memory mapping until that editor is saved.

Requests run in the background, have a 120-second deadline and no automatic
retries. Errors open manual review; retry explicitly with Ask ChatGPT. Git sync
waits for matching/review of the affected library, without holding a repository
lock throughout research. AI research adds no persistent index, response files
or extra symbol properties. Successful pin saves use the existing atomic library
transaction and local Git commit behavior.

## Optional live smoke test

The automated tests use fake API responses and do not require a real key.
After entering a key in Settings, explicitly test a real part with:

```powershell
./.venv/Scripts/python.exe scripts/check_ai_pin_matching.py --library "C:/path/to/library" --symbol "ExactSymbolName" --live
```

Omit `--live` for a local request/schema preview with no network access. This
script never saves assignments or changes library files. On Linux/macOS use
`.venv/bin/python`.
