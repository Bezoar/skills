#!/usr/bin/env python3
"""Create and edit images with Google's Nano Banana 3 (Gemini Interactions API).

Standard library only. The API key is read from the macOS Keychain and is never
printed, saved, or accepted as an argument.
"""
import argparse
import base64
import datetime
import html
import json
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

MODEL = "gemini-nano-banana-3"
URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_REVISION = "2026-05-20"
KEYCHAIN_SERVICE = "gemini-api-key"
# US dollars per output image, from https://aistudio.google.com/docs/pricing (checked 2026-12-26).
PRICES = {"1K": 0.0336, "2K": 0.0504, "4K": 0.113, "8K": 0.3402}
ASPECTS = ["1:1", "1:4", "1:8", "2:3", "3:2", "3:4", "4:1", "4:3", "4:5", "5:4",
           "8:1", "9:16", "16:9", "21:9"]
MAX_UNCONFIRMED_COUNT = 3
MAX_REFS = 14
MAX_REF_BYTES = 14 * 1024 * 1024
TIMEOUT_SECONDS = 600


class Failure(Exception):
    """A problem to report to the user in plain words."""


def sniff(data):
    """Return (mime type, file extension) from the file's first bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    raise Failure("Only PNG, JPEG and WebP images are supported. Convert others first, "
                  "for example: sips -s format jpeg in.heic --out out.jpg")


def read_key():
    result = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
        capture_output=True, text=True)
    key = result.stdout.strip()
    if result.returncode or not key:
        raise Failure(f'No API key in the Keychain under "{KEYCHAIN_SERVICE}" (or the '
                      "Keychain is locked). See the Key setup section of SKILL.md.")
    return key


def build_request(prompt, refs, size, aspect):
    parts, total = [], 0
    for ref in refs:
        data = pathlib.Path(ref).read_bytes()
        total += len(data)
        parts.append({"type": "image", "mime_type": sniff(data)[0],
                      "data": base64.b64encode(data).decode()})
    if total > MAX_REF_BYTES:
        raise Failure(f"The input images total {total / 1048576:.1f} MB; the limit is 14 MB. "
                      "Shrink copies with: sips -Z 2048 in.jpg --out smaller.jpg")
    parts.append({"type": "text", "text": prompt})
    output = {"type": "image", "image_size": size}
    if aspect:
        output["aspect_ratio"] = aspect
    # store=False: otherwise Google keeps the prompt and images for 55 days.
    return {"model": MODEL, "input": parts, "response_format": output, "store": False}


def send(body, key):
    request = urllib.request.Request(
        URL, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": key,
                 "Api-Revision": API_REVISION})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        text = error.read().decode(errors="replace").replace(key, "[key]")
        raise Failure(f"Google returned HTTP {error.code}: {text[:1500]}") from None
    except (urllib.error.URLError, TimeoutError) as error:
        # Not retried: a request that timed out may still have been billed.
        raise Failure(f"Could not complete the request: {error}") from None


def final_image(response):
    """Return the last image in the model's output, skipping interim 'thought' images."""
    images, texts = [], []
    for step in response.get("steps") or []:
        if step.get("type") != "model_output":
            continue
        for block in step.get("content") or []:
            if block.get("type") == "image" and block.get("data"):
                images.append(block["data"])
            elif block.get("type") == "text":
                texts.append(block.get("text", ""))
    if not images:
        detail = " ".join(texts).strip() or json.dumps(response.get("errors") or "no reason given")
        raise Failure(f"No image came back (status: {response.get('status')}). "
                      f"Google said: {detail[:1500]}")
    return base64.b64decode(images[-1])


def free_path(out, ext):
    """Return out with ext, adding -2, -3... rather than overwriting anything."""
    base = out.with_suffix("") if out.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else out
    number = 1
    while True:
        stem = base.name if number == 1 else f"{base.name}-{number}"
        path = base.with_name(stem + ext)
        if not path.exists() and not prompt_path(path).exists():
            return path
        number += 1


def prompt_path(image):
    return image.with_name(image.stem + ".prompt.md")


def save(data, out, prompt, refs, size, aspect):
    path = free_path(out, sniff(data)[1])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall("`+", prompt)), default=0))
    ref_lines = "".join(f"- Input image: {pathlib.Path(ref).name}\n" for ref in refs)
    prompt_path(path).write_text(
        f"# {path.name}\n\n"
        f"- Model: {MODEL}\n- Size: {size}, shape {aspect or 'automatic'}\n"
        f"- Listed price: ${PRICES[size]:.4f}\n"
        f"- Made: {datetime.datetime.now().astimezone():%Y-%m-%d %H:%M %Z}\n{ref_lines}\n"
        f"{fence}\n{prompt}\n{fence}\n")
    return path


def make(args):
    prompt = (pathlib.Path(args.prompt_file).read_text() if args.prompt_file else args.prompt).strip()
    if not prompt:
        raise Failure("The prompt is empty.")
    if len(args.image) > MAX_REFS:
        raise Failure(f"At most {MAX_REFS} input images are allowed.")
    if args.count < 1:
        raise Failure("--count must be at least 1.")
    cost = PRICES[args.size] * args.count
    summary = (f"{args.count} image(s) at {args.size}, {len(args.image)} input image(s): about "
               f"${cost:.4f}, plus a little for input and thinking tokens")
    body = build_request(prompt, args.image, args.size, args.aspect)
    if args.dry_run:
        for part in body["input"]:
            if part["type"] == "image":
                part["data"] = f"[{len(part['data'])} base64 characters]"
        print(json.dumps(body, indent=2))
        print(f"Dry run, nothing sent. {summary}.")
        return
    if (args.size in ("4K", "8K") or args.count > MAX_UNCONFIRMED_COUNT) and not args.cost_approved:
        raise Failure(f"Needs the user's OK first: {summary}. Tell them the size and cost; "
                      "once they agree, run again with --cost-approved.")
    print(f"Requesting {summary}.", flush=True)
    key = read_key()
    for _ in range(args.count):
        response = send(body, key)
        path = save(final_image(response), pathlib.Path(args.out).expanduser(), prompt,
                    args.image, args.size, args.aspect)
        print(f"Saved {path.resolve()}")
        print(f"Prompt {prompt_path(path).resolve()}")
        print(f"Usage {json.dumps(response.get('usage'))}", flush=True)


PAGE = """<!DOCTYPE html>
<html lang="en" data-theme="dark"><head><meta charset="utf-8">
<title>{title}</title>
<meta name="claude:search" content="A private viewing page for generated images. It shows each picture full width on a dark background, with the prompt that made it in a fold-out below, and a light theme option.">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root {{ --bg: #121314; --text: #e9e7e2; --muted: #a09d96; --line: #34363a; color-scheme: dark; }}
[data-theme=light] {{ --bg: #faf9f6; --text: #1f2022; --muted: #63615b; --line: #d6d3cb; color-scheme: light; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--text); font: 17px/1.5 system-ui, sans-serif; }}
main {{ max-width: 1600px; margin: auto; padding: 16px; }}
header {{ display: flex; justify-content: space-between; align-items: center; gap: 16px; }}
h1 {{ font-size: 1.3rem; font-weight: 600; }}
button {{ min-height: 44px; padding: 0 16px; font: inherit; color: inherit; background: none; border: 1px solid var(--line); border-radius: 8px; }}
figure {{ margin: 0 0 32px; }}
img {{ display: block; max-width: 100%; height: auto; margin: auto; }}
figcaption, summary {{ color: var(--muted); padding: 8px 0; }}
pre {{ white-space: pre-wrap; overflow-wrap: anywhere; font: 15px/1.5 ui-monospace, monospace; }}
</style></head><body><main>
<header><h1>{title}</h1><button id="theme" type="button">Light theme</button></header>
{figures}
</main><script>
const root = document.documentElement, button = document.getElementById("theme");
function show(theme) {{
  root.dataset.theme = theme;
  button.textContent = theme === "dark" ? "Light theme" : "Dark theme";
}}
try {{ show(localStorage.getItem("theme") === "light" ? "light" : "dark"); }} catch {{}}
button.addEventListener("click", () => {{
  const theme = root.dataset.theme === "dark" ? "light" : "dark";
  show(theme);
  try {{ localStorage.setItem("theme", theme); }} catch {{}}
}});
</script></body></html>
"""


def page(args):
    out = pathlib.Path(args.out)
    if out.exists() and any(out.iterdir()):
        raise Failure(f"{out} is not empty. Choose a new folder.")
    out.mkdir(parents=True, exist_ok=True)
    figures = []
    for number, name in enumerate(args.images, 1):
        source = pathlib.Path(name)
        served = f"image-{number}{sniff(source.read_bytes())[1]}"
        shutil.copyfile(source, out / served)
        details = ""
        if prompt_path(source).exists():
            text = html.escape(prompt_path(source).read_text())
            details = f"<details><summary>Prompt</summary><pre>{text}</pre></details>"
        label = html.escape(source.name)
        figures.append(f'<figure><img src="{served}" alt="{label}">'
                       f"<figcaption>{label}</figcaption>{details}</figure>")
    (out / "index.html").write_text(
        PAGE.format(title=html.escape(args.title), figures="\n".join(figures)))
    for path in sorted(out.iterdir()):
        print(path.resolve())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("make", help="create an image, or edit one given with --image")
    source = sub.add_mutually_exclusive_group(required=True)
    source.add_argument("--prompt")
    source.add_argument("--prompt-file")
    sub.add_argument("--image", action="append", default=[], help="input image; repeatable, in order")
    sub.add_argument("--out", required=True, help="where to save; the extension follows the format returned")
    sub.add_argument("--size", choices=list(PRICES), default="2K")
    sub.add_argument("--aspect", choices=ASPECTS, help="default: same as the input image, else 1:1")
    sub.add_argument("--count", type=int, default=1)
    sub.add_argument("--cost-approved", action="store_true", help="the user has agreed to this size and cost")
    sub.add_argument("--dry-run", action="store_true", help="show the request and cost, send nothing")
    sub.set_defaults(run=make)
    sub = commands.add_parser("page", help="build a dark viewing page to publish as an artifact")
    sub.add_argument("--title", required=True)
    sub.add_argument("--out", required=True, help="new folder for the page")
    sub.add_argument("images", nargs="+")
    sub.set_defaults(run=page)
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (Failure, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
