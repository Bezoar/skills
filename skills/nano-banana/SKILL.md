---
name: nano-banana
description: "Create new images or edit existing ones with Google's Nano Banana 3 through the Gemini API, then show the result as a private artifact. Use when the user asks for a generated picture, photo, illustration or realistic render, asks to change an existing image file in words, or mentions Nano Banana or Gemini images. Not for charts, diagrams, SVG or screenshots."
---

# Nano Banana images

The user asks for an image and gets it back. Write the prompt, run it and show the result yourself; don't hand them prompts or links to carry to Gemini.

`SCRIPT` below is `scripts/nano_banana.py` in this skill's folder. It needs only `python3` and macOS.

## Make or edit

```bash
python3 SCRIPT make --prompt-file prompt.txt --out path/to/name --size 2K --aspect 16:9
python3 SCRIPT make --prompt-file changes.txt --image original.jpg --out path/to/name-edited
```

- `--image` makes it an edit, or gives a visual reference. Repeat it for up to 14 images; the prompt can refer to them by order ("the first image").
- For an edit, look at the original first. In the prompt, list the exact changes and say that everything else stays the same.
- For a short prompt, use `--prompt "..."`. For a long one, use a file to avoid shell quoting problems.
- Save in the project the image belongs to; otherwise `~/Pictures/nano-banana/`. The script never overwrites: it adds `-2`, `-3`. It writes the prompt beside each image as `name.prompt.md`.
- `--dry-run` shows the request and cost and sends nothing.
- Images and prompts go to Google. Requests are sent with `store: false`, so Google doesn't keep them as retrievable interactions. Ask before sending an image that looks private or sensitive.

## Cost

Per image: 1K $0.0336, 2K $0.0504, 4K $0.113, 8K $0.3402, plus a little for input and thinking tokens. There is no free tier. Use 2K unless the user asks otherwise, or 1K for quick drafts.

Before anything larger than 2K, or more than 3 images for one request (counting retries and separate runs), tell the user the size, number and total cost, and wait for their OK. Only then pass `--cost-approved`. A failed or timed-out request may have been billed, so don't repeat it in a loop.

## Show the result

1. Open the saved image with Read and check it against the request. If it misses, say how. One corrected retry is fine within the limit above.
2. Build a page in a new scratch folder: `python3 SCRIPT page --title "Garden walk" --out <folder> image.jpg`. For an edit, list the new image first and then the original.
3. Publish every file it prints with the claude-artifacts `publish_files` tool, using each file's name as `as` (call that server's `guide`, topic `pages`, first if you haven't this session). New artifacts are private. For another version of the same picture, republish to the same artifact.
4. Give the user the artifact link, the saved file's path and the cost.

## Key setup

The key is in the macOS Keychain under `gemini-api-key`. Never ask the user to paste it into a chat, never print it, and never put it in a file, command or environment variable. If the script reports it missing, tell the user to do this themselves:

1. Create a key at https://aistudio.google.com/apikey, in a project with billing turned on.
2. In the Terminal app (not in a Claude session), run the command below and paste the key at the hidden prompt, twice. The same command replaces an old key.

   ```bash
   security add-generic-password -U -a "$USER" -s gemini-api-key -w
   ```

To check that it exists without showing it: `security find-generic-password -s gemini-api-key >/dev/null && echo saved`

## If the API changes

Docs: https://aistudio.google.com/docs/image-generation and https://aistudio.google.com/docs/pricing. The model, price table and API revision are constants at the top of the script.
