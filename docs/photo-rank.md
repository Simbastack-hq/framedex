# Photo suggestions for offline review

Experimental and unreleased. Run it from source. The scoring may change.

`framedex.photo_rank` puts the review previews of a shoot in a useful first order: strong frames first, one from each scene before a second from any, near repeats late. It runs on your machine with Pillow only. No model, no network, no cost per photo.

To review a folder, use [`python -m framedex.shoot`](shoot.md), which calls this for you. This page is for calling it from code and for how the order is made.

It hides nothing. Every frame you pass in comes back exactly once. The order says which frames are technically clear and visually different. It does not know which ones you will like.

## Use

It needs the `images` extra (`uv pip install -e '.[images]'`).

```python
from framedex.photo_rank import freeze_trial, rank

ranked = rank(previews, budget=100)  # previews: {frame id: JPEG bytes}
first_pass = ranked[:100]
```

Previews must already be upright JPEGs, at most 2048 pixels on the long edge. Make them all the same size, because detail scores are only comparable at one size. Frame ids can be any nonempty strings.

Each result holds:

- `id`: the frame id you passed in
- `reason`: one plain sentence on why the frame sits where it does
- `sharpness`: variance of the Laplacian over the whole preview, higher is sharper. It is measured on a preview of at most 512 pixels, so do not compare it with the score the indexer writes.
- `scene`: a label shared by frames that look related, such as `scene-0001`

`budget` is how many frames you plan to look at first. It changes only the wording of reasons. A larger budget extends the same list and never reshuffles it. The order of the input does not matter either, and equal scores are settled by frame id.

## How the order is made

1. Detail is measured in the most detailed quarter of the picture, so a soft background does not count against a sharp subject. Frames with more than a quarter of their pixels pure black or white lose some of that score.
2. Frames are compared by coarse layout and colour. Almost the same as a stronger frame is a near repeat. Similar to a scene's strongest frame is a distinct moment in that scene. Anything else starts a new scene.
3. The list runs in this order:
   - the strongest frame of each scene
   - further distinct moments, one per scene in turn
   - frames with very little detail or heavy clipping for this shoot
   - near repeats, one per scene in turn
   - previews that could not be read

A damaged, oversized, tiny or non-JPEG preview gets sharpness `0.0`, a scene of its own such as `unreadable-0001`, and a reason that says it was not scored. Treat it as unknown, not as a bad photo.

A bad budget, an empty or non-string id, or more than 12,000 frames raises `ValueError`.

## Blind comparison

`freeze_trial` prepares a [blind cull trial](cull-trial.md) of this ranking against plain sharpness.

```python
lists, key = freeze_trial(ranked, budget=100)
```

- `lists` is ready to save as `lists.json` for `python -m framedex.cull_trial score`. Both lists have exactly `budget` frames from the same pool. It replaces the `prepare` step, which ranks by model ratings instead.
- `key` maps each pseudonym to your frame id, so you can write `picks.json`. Keep it away from the frozen lists.

The ranking never sees ratings or picks. `freeze_trial` reads only `id`, `sharpness` and `scene`. Pseudonyms follow sorted frame ids, so give frames ids that do not reveal your picks. Unreadable frames stay in the pool but in neither list, and a budget larger than the readable frames is refused. Equal scores are settled by frame id in both lists.

`framedex.shoot` writes these lists for you under its own ids, see [Compare it with your own picks](shoot.md#compare-it-with-your-own-picks).

## Speed

Measuring took about 9 ms per 800-pixel preview on the development machine. Grouping 8,000 frames took 4 to 6 seconds in made-up worst cases, where no frame repeats another. That suggests about a minute and a half for 8,000 frames. A full run of that size has not been timed.

## Limits

- The similarity limits were set on drawn test images, not on a real shoot. Expect some scenes to be split or merged wrongly until they are checked on one.
- Detail favours busy subjects. Foliage outscores a calm portrait, and strong noise can pass for detail. Fog, silhouettes and night frames can land later than they deserve.
- It does not see faces, closed eyes, expressions, composition or story.
- A small change, such as a blink or a glance, still counts as a near repeat. Look through the repeats when expression matters.
- Capture times are not used. Two visits to the same place can share a scene, and a large exposure change or a big camera move can split one.
- The tests use drawn images only.
