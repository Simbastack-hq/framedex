# Retrieval evaluation

Experimental and unreleased. The evaluator is in the source tree after v0.2, is not part of a tagged release and has no installed command. Run it from a source checkout with `python -m framedex.edit_eval`. Progress is tracked in [issue #32](https://github.com/Simbastack-hq/framedex/issues/32).

`python -m framedex.edit_eval` scores results you already have against labels you wrote by hand. It runs on your machine with no network and no model. It never opens media or runs a search. The same input always gives the same report.

## Keep labels away from the picker

1. Write the labels in one file and keep it out of reach of the picker.
2. Run the picker on the queries alone and save what it returns.
3. Join the labels and the saved results into one run document.
4. Pipe that document into the evaluator.

Fix a baseline run before you tune any picker. Compare later runs against it.

## Run document

The document is one JSON object with these fields.

- `format` must be `framedex-edit-eval/1`.
- `k` is optional and sets how many ranked results count for positive and negative queries. It defaults to 5.
- `confident_at` is optional and defaults to 0.5. A negative query result with confidence at or above it is a confident false match.
- `labels` is a nonempty list with one entry per query.
- `results` has exactly one entry for each labelled query. A missing or extra query ID is an error.

Every ID is up to 64 ASCII letters, digits, dots, dashes, colons or underscores, and the first character must be an ASCII letter or digit. Spaces and slashes are rejected so full file paths cannot slip in. The grammar alone cannot make an ID anonymous: a bare file name such as `IMG_0412.CR3` or a person's name still passes. Choosing pseudonyms is up to you.

The document must be UTF-8. These are rejected with exit code 2.

- Unknown fields and repeated keys
- Invalid UTF-8 and lone surrogate escapes
- NaN, Infinity, numbers that overflow a float and number literals longer than 32 characters
- Lists and objects nested more than 64 levels deep

Error messages name a position in the document and never repeat an input value.

### Labels

- A `positive` query lists `expected` alternatives. Each one names a `shot` and may give a `start` and `end` in seconds. Any one alternative counts as a hit.
- A `negative` query has no answer in the archive. It only has `query` and `kind`.
- A `shortlist` query lists the editor's `picks` and maps every scene ID to its shots in `scenes`. Each pick must sit in exactly one scene.

### Results

Each result has a `query` and a `ranked` list, best first. Each ranked item has a `shot` and may add `start`, `end` and a `confidence` from 0 to 1. Set `abstain` to true with an empty list when the picker declines to answer. An empty list also counts as abstaining.

### Intervals

Times are half-open, so a span covers its start but not its end. Both ends must be finite, start must be zero or more and start must be less than end. Spans that only touch, such as 3 to 5 and 5 to 8, do not overlap.

## What the report counts

- Positive queries report asset hits and moment hits within the top `k`. An asset hit means an expected shot appears. A moment hit also needs a returned span that overlaps the expected span. An alternative with no span counts as a moment once the shot matches. A result with no span cannot hit a timed alternative.
- Negative queries report how many returned a confident result within the top `k`. A result with no confidence counts as confident.
- Shortlist queries report exact recall and scene recall separately. For one query, exact recall is picks found over picks labelled and scene recall is scenes with at least one returned shot over scenes that hold a pick. The report also gives how many shots came back so you can compare shortlists of equal size.
- Every result is scored at the rank it was submitted. A repeat of an earlier shot and span still takes a slot in the top `k`, so it never pulls a later hit forward. On a negative query a confident repeat inside the top `k` counts, even when an earlier copy had low confidence. Shortlists count each returned shot once.
- `duplicates_ignored` counts entries that repeat an earlier entry with the same shot and the same span in one result, across the whole ranked list. Counting them changes no rank and frees no top `k` slot. The same shot with a different span is not counted as a repeat.
- Positive and negative rates divide by the number of labelled queries of that kind, including abstentions.
- Shortlist rates are pooled over all shortlist queries. Exact recall is the total picks found over the total picks labelled. Scene recall is the total scenes covered over the total scenes that hold a pick. A query with more picks therefore weighs more.
- A rate with a zero denominator is null rather than zero.
- `per_query` lists each query in ID order.

## Synthetic example

All IDs here are made up.

```json
{
  "format": "framedex-edit-eval/1",
  "k": 5,
  "confident_at": 0.5,
  "labels": [
    {
      "query": "q01",
      "kind": "positive",
      "expected": [
        {"shot": "shot-a1", "start": 10, "end": 14},
        {"shot": "shot-b7"}
      ]
    },
    {
      "query": "q02",
      "kind": "positive",
      "expected": [{"shot": "shot-c2", "start": 3, "end": 5}]
    },
    {"query": "q03", "kind": "negative"},
    {"query": "q04", "kind": "negative"},
    {
      "query": "q05",
      "kind": "shortlist",
      "picks": ["shot-d1", "shot-e1"],
      "scenes": {"scene-d": ["shot-d1", "shot-d2"], "scene-e": ["shot-e1"]}
    }
  ],
  "results": [
    {
      "query": "q01",
      "ranked": [
        {"shot": "shot-x9", "confidence": 0.9},
        {"shot": "shot-a1", "start": 13, "end": 20, "confidence": 0.8},
        {"shot": "shot-a1", "start": 13, "end": 20, "confidence": 0.8}
      ]
    },
    {
      "query": "q02",
      "ranked": [{"shot": "shot-c2", "start": 5, "end": 8, "confidence": 0.7}]
    },
    {"query": "q03", "ranked": [], "abstain": true},
    {"query": "q04", "ranked": [{"shot": "shot-x1", "confidence": 0.6}]},
    {"query": "q05", "ranked": [{"shot": "shot-d2"}, {"shot": "shot-z3"}]}
  ]
}
```

Save it as `run.json` and run `python -m framedex.edit_eval < run.json`. The report shows these results.

- Two of two positive queries hit the right asset. One of two hits the right moment because q02 only touches its expected span.
- One of two negative queries returned a confident false match. The other abstained.
- The shortlist found none of the exact picks but covered one of two scenes.
- One duplicate result was ignored.

The command exits with 0 on success and 2 on bad input.

## Limits

- It scores results you supply. It does not search, rank or judge images.
- It does not time anything or measure disk use. Record those by hand for private tests.
- Labels and results must not hold real file names, paths or free text. Keep private runs off shared machines.
