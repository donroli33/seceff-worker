"""Opens 1 page in Chromium, runs steps and prints the text.

  page.py <url>                                      text of the page
  page.py <url> --elements                           clickable elements with their selector
  page.py <url> --fill "input[name=q]=word" --click "button" --text

Steps run in the order of the command line. Selectors: CSS or Playwright (text=…).
With no --text and no --elements, the text of the last page comes at the end.
Exit 0 = success, 1 = failed, 2 = wrong call.
"""
import argparse, asyncio, sys
from urllib.parse import urlsplit

ELEMENTS_JS = r"""() => {
  const esc = (s) => s.replace(/(["\\])/g, '\\$1');
  const sel = (el) => {
    if (el.id && document.querySelectorAll('#' + CSS.escape(el.id)).length === 1) return '#' + CSS.escape(el.id);
    const tag = el.tagName.toLowerCase();
    const name = el.getAttribute('name');
    if (name) {
      const s = tag + '[name="' + esc(name) + '"]';
      if (document.querySelectorAll(s).length === 1) return s;
    }
    const parts = [];
    let e = el;
    while (e && e.nodeType === 1 && e !== document.body) {
      const p = e.parentElement;
      const same = p ? Array.from(p.children).filter((c) => c.tagName === e.tagName) : [];
      const t = e.tagName.toLowerCase();
      parts.unshift(same.length > 1 ? t + ':nth-of-type(' + (same.indexOf(e) + 1) + ')' : t);
      e = p;
    }
    return 'body > ' + parts.join(' > ');
  };
  return Array.from(document.querySelectorAll('a[href], button, input, select, textarea, [role=button]'))
    .filter((el) => el.getAttribute('type') !== 'hidden')
    .map((el) => {
      const type = el.getAttribute('type');
      const text = el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('href') || '';
      return {tag: el.tagName.toLowerCase() + (type ? '[' + type + ']' : ''), text: text.replace(/\s+/g, ' ').trim().slice(0, 80), selector: sel(el)};
    });
}"""


class Step(argparse.Action):
    """Adds each step to args.steps in the order of the call."""

    def __call__(self, parser, namespace, values, option_string=None):
        namespace.steps = (getattr(namespace, "steps", None) or []) + [(self.dest, values)]


def split_at(value):
    """Position of the first '=' outside of [...] and quotes, else -1. `input[name=q]=x` splits before x."""
    depth, quote = 0, ""
    for i, ch in enumerate(value):
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth = max(0, depth - 1)
        elif ch == "=" and depth == 0:
            return i
    return -1


def pair(value):
    i = split_at(value)
    return value[:i].strip(), value[i + 1:]


# Fallback if an element is covered or not visible
CLICK_JS = "(el) => el.click()"
FILL_JS = """(el, v) => { el.focus(); el.value = v;
  for (const t of ['input', 'change']) el.dispatchEvent(new Event(t, {bubbles: true})); }"""
CHECK_JS = "(el) => { if (!el.checked) el.click(); }"


SENT = "The click was sent, but the page did not finish loading in time. Do not repeat the click. Read the page first."


async def press(locator, action, js):
    """The trial shows if the element is ready. Thus a slow page never gets a second click."""
    await locator.wait_for(state="attached")
    if await locator.is_disabled():
        raise RuntimeError("The element is disabled")
    try:
        await action(trial=True, timeout=5000)
    except Exception:  # noqa: BLE001 - for example "element is not visible"
        return await locator.evaluate(js)
    try:
        await action()
        await locator.page.wait_for_load_state("load")
    except Exception as e:
        if "Timeout" in type(e).__name__:
            raise RuntimeError(SENT) from None
        raise


async def fill(locator, text):
    await locator.wait_for(state="attached")
    try:
        await locator.fill(text, timeout=5000)
    except Exception:  # noqa: BLE001 - for example "element is not visible"
        await locator.evaluate(FILL_JS, text)


async def evaluate(page, js):
    for attempt in (1, 2):
        try:
            return await page.evaluate(js)
        except Exception as e:  # noqa: BLE001 - a click by script started a navigation
            if attempt == 2 or "context was destroyed" not in str(e):
                raise
            await page.wait_for_load_state("load")


async def page_text(page):
    return (await evaluate(page, "document.body ? document.body.innerText : ''")).strip()


async def run(a, out):
    from playwright.async_api import async_playwright
    ms = int(a.timeout * 1000)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(timeout=ms)
        page = await browser.new_page()
        page.set_default_timeout(ms)
        await page.goto(a.url, wait_until="load")
        for i, (step, value) in enumerate(a.steps, 1):
            if step == "click":
                e = page.locator(value).first
                await press(e, e.click, CLICK_JS)
                await page.wait_for_load_state("load")
            elif step == "fill":
                selector, text = pair(value)
                await fill(page.locator(selector).first, text)
            elif step == "check":
                e = page.locator(value).first
                await press(e, e.check, CHECK_JS)
            elif step == "select":
                selector, option = pair(value)
                await page.locator(selector).first.select_option(option)
            elif step == "scroll":
                if value == "bottom":
                    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                else:
                    await page.mouse.wheel(0, int(value))
                await page.wait_for_timeout(300)
            elif step == "wait":
                if value.isdigit():
                    await page.wait_for_timeout(int(value))
                else:
                    await page.locator(value).first.wait_for(state="visible")
            elif step == "text":
                out.append((f"Text after step {i - 1}, {page.url}", await page_text(page)))
            elif step == "elements":
                items = await evaluate(page, ELEMENTS_JS)
                out.append((f"Elements after step {i - 1}, {page.url}", "\n".join(
                    f"[{n}] {e['tag']} \"{e['text']}\" -> {e['selector']}" for n, e in enumerate(items, 1)) or "none"))
            await page.wait_for_timeout(100)
        if not any(s in ("text", "elements") for s, _ in a.steps):
            out.append((page.url, await page_text(page)))
        await browser.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("url")
    for name, meta in (("click", "SEL"), ("fill", "SEL=VALUE"), ("check", "SEL"), ("select", "SEL=VALUE"),
                       ("scroll", "bottom|PIXELS"), ("wait", "SEL|MS")):
        ap.add_argument(f"--{name}", action=Step, metavar=meta)
    ap.add_argument("--text", action=Step, nargs=0)
    ap.add_argument("--elements", action=Step, nargs=0)
    ap.add_argument("--timeout", type=float, default=30, help="seconds for each step (default 30)")
    a = ap.parse_args()
    a.steps = getattr(a, "steps", None) or []
    if urlsplit(a.url).scheme not in ("http", "https"):
        ap.error("only http and https")
    for step, value in a.steps:
        if step == "scroll" and value != "bottom" and not value.lstrip("-").isdigit():
            ap.error(f"--scroll needs 'bottom' or pixels, got {value!r}")
        if step in ("fill", "select") and split_at(value) < 0:
            ap.error(f"--{step} needs SEL=VALUE, got {value!r}")
    out = []
    try:
        asyncio.run(run(a, out))
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"Failed: {type(e).__name__}: {str(e)[:300]}\n")
        sys.exit(1)
    print(out[0][1] if len(out) == 1 else "\n\n".join(f"--- {title} ---\n{text}" for title, text in out))


if __name__ == "__main__":
    main()
