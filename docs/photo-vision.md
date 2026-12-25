# Local vision review of a shortlist

Experimental and unreleased. Run it from source. The output may change.

`framedex.photo_vision.refine` is an optional step after a shoot has been ranked. It shows the strongest few frames to one vision model running on your own computer and lets that model reorder them. [`python -m framedex.shoot`](shoot.md#a-local-vision-pass) runs it when you add `--model NAME`, and never otherwise. It has no command of its own.

The result is a suggestion. A model's opinion is not your taste, and you still make the final pick.

## What you need

A local server that speaks the OpenAI chat format on `127.0.0.1`, with a vision model already loaded. The server must accept `response_format: {"type": "json_object"}` and `reasoning_effort`. Framedex does not start a server, look for one, list its models or download anything.

You name the model and the port. The default port is 8077.

## Using it from code

```python
from framedex.photo_vision import VisionError, refine

# ranked: every frame once, strongest first
# [{"id": "f01", "reason": "...", "scene": 1, "sharpness": 212.4}, ...]
# previews: {"f01": b"<metadata-free JPEG>", ...}

try:
    reviewed = refine(previews, ranked, budget=8, model="my-vision-model", port=8077)
except VisionError as error:
    print(f"{error}\nShowing the ranking without vision review.")
    reviewed = ranked

for frame in reviewed:
    vision = frame.get("vision")
    if vision:
        print(frame["id"], f"was {vision['baseline_rank']}:", vision["note"])
```

Tell the person when you fall back, as above. The function never does it for you. `framedex.shoot` does not fall back. It stops without a page.

## What is compared

The first `budget` frames that have a preview, and never more than 8. `budget` counts frames to look at, not frames to keep. To let the model swap a frame into a final set of 4, pass a budget above 4. `framedex.shoot` always passes 8.

Two requests are made, one after the other.

1. The model ranks the frames by composition, gesture, detail, light and storytelling, and moves near-duplicates down.
2. A new request with the same pictures asks the model to check the first ranking against them and give a final one. This second ranking is the one used.

## What you get back

A new list with every frame exactly once. Your input is not changed, and `id`, `reason`, `scene`, `sharpness` and any other key are kept as they were. Each frame gains one key, `vision`.

- For a compared frame, `model` is the model that answered, `compared` is how many frames were in the comparison, `baseline_rank` is the frame's place before the review, counted from 1, and `note` is the model's one-line reason from the second request.
- For every other frame, `vision` is `None`. The model never saw it.

Compared frames only trade places with each other. A frame outside the comparison, including one without a preview, stays exactly where it was.

`note` is text written by a model. Escape it before putting it in a web page.

## What leaves the program

Only the JPEG pictures, the labels "Image 1" to "Image 8", the fixed instructions and the model name. The second request also carries the first answer. Ids, file names, reasons, scenes, scores, places and face data are never sent.

Each preview is checked first. It is refused if it is over 4 MiB, is not a JPEG or has EXIF, XMP, ICC, IPTC or a comment in its header.

Requests go to `127.0.0.1` over plain HTTP. Proxy settings, credentials and redirects are not used.

## When it fails

`VisionError` is raised and no ranking is returned. The message says which request failed and why. There is no retry and no switch to another model or server. It is raised when:

- the server is not running, drops the connection or answers with anything but HTTP 200, including a redirect
- the server stays silent for 10 minutes, or is still sending its reply after that
- the reply names a different model from the one you asked for, compared letter for letter
- the answer was cut off, tried to call a tool, is not plain JSON or does not rank every frame exactly once with a reason
- fewer than two frames can be compared, or an id, preview, budget, port or model name is not valid

## Limits

- Tested with a scripted fake server only. No real model has been run, so ranking quality and speed are unknown.
- Reasoning counts toward the reply limit of 8192 tokens. A model that thinks for longer is cut off and reported as an error.
- Some servers report a file path or an alias as the model name. Pass the exact name the server reports.
- Both requests go to the same model, so the second can repeat a mistake of the first.
- The model is asked to rank every frame, but nothing can prove it looked closely at each one.
- Only 8 frames are compared. Near-duplicates further down the ranking are not looked at.
- `127.0.0.1` is where Framedex sends the pictures. If the program listening there forwards them elsewhere, Framedex cannot tell. Use a server you trust.
- The metadata check reads the JPEG header. It does not look for data hidden after the picture starts, or for anything visible in the picture itself, such as a sign or a face.
