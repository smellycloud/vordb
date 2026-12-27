# Write documentation for `vordb`

**Start with one reader question.** “How can I correct a measurement without
creating a second record?” gives the reader a reason to learn `Data.identity()`.

[Package home](../README.md) · [Page template](#page-template) ·
[Worked example](#worked-example) · [Review checks](#review-checks)

## Choose the page the reader needs

Use [Diátaxis](https://diataxis.fr/), as the [Python developer guide](https://devguide.python.org/documentation/style-guide/#diataxis)
does. Pick one main purpose. Link to the others where the reader needs them.

| Reader question | Form | What to write |
| --- | --- | --- |
| “Can I get a first result?” | Tutorial | Starting state, one small example, visible checkpoints, one next action. |
| “How do I do this task?” | How-to | Prerequisites, numbered actions, success check, recovery if it fails. |
| “What does this call guarantee?” | Reference | Public name, contract, example, errors and limits. Use the template below. |
| “Why does it work this way?” | Explanation | Pipeline map, design choice, alternatives and a case where the difference matters. |

Keep pages in `docs/`. Link each from the [package README](../README.md) or an
existing page reachable from it. Use relative links and descriptive titles. A
reader who lands on a method from search needs a route back to its class and task.

## Check the behavior before writing

1. Find the public import in [the exports](../src/vordb/__init__.py). Read the
   definition, one real caller and the [tests](../tests/) for the behavior.
   Distinguish a supported entry point from a private helper.
2. Trace one input to its result. Identify which step computes, reads or writes
   each value. Name required services and what works offline.
3. Apply the [package implementation gate](../AGENTS.md#non-negotiable-implementation-gate)
   to examples, including Python. Check version-specific claims against
   [the manifest](../pyproject.toml) and official upstream documentation.
4. If sources disagree, report the discrepancy. A passing example establishes
   that case, not a guarantee for every input, provider or resolution.

## Make the page easy to resume

Apply the [i-have-adhd writing style](https://github.com/ayghri/i-have-adhd)
even when the skill is unavailable:

- **Answer first.** Start a procedure with the first action, a reference with
  the result, an explanation with the reason. Skip introductions and recaps.
- **One action per numbered step.** Keep lists to five items per group. Split
  longer tasks at a visible checkpoint. Say what the reader should see there.
- **Put the condition beside the action.** Before a write, state what changes
  and what a repeat run does. Give timings only with measured scope and units.
- **Keep the nuance.** Define unfamiliar terms once. Put exceptions that change
  the answer beside the rule. Move deeper reasoning under a named heading.
- **Make errors useful.** Give the symptom, cause, fix and how to verify it.
  End an unfinished task with one small next action.

For example, replace “The writer is idempotent” with “Save the same record
twice. The second call returns `skipped` if its key and content hash match.”

## Page template

Copy this outline for a class, function or method. Replace the prompts with
facts. Group small methods under their class and link shared explanations once.
Use the exact public name in the heading so readers can search for it.

````markdown
# `<public.name>`: <what the reader can do>

<What it is, what it returns or changes, and why a caller needs it.>

## Where it fits
You are here: <previous stage> → <this operation> → <next consumer>.
<Link a real caller. Name the input, the output and who uses it next.>
<Include the relevant pipeline diagram or link to the shared map.>

## Try it
<Required setup, working directory, services and side effects.>
```python
<Imports, small input, one call and a visible result.>
```
<Expected output and what it means.>

## Contract
<Signature. Required and optional inputs, defaults, units and valid ranges.>
<Return or yield type, shape, nulls, ordering, writes and repeat behavior.>
<Exception or surprising result → trigger → fix.>

## What to avoid
<One plausible mistake, its consequence and the supported approach.>

## Extend or change it
<Supported hook or composition point, invariant to preserve, affected callers.>
<Link the definition and a regression test. Give the check and expected result.>

Next: <one linked action>.
````

**For a class**, describe construction, state, ownership and lifecycle. Show
which methods to call first. Separate the interface for subclass authors from
the interface for users. If there is no supported hook, say so and explain where
a contributor would change the implementation.

**For a function or method**, show a complete call, including how to get the
receiver. Explain mutation, I/O and failure behavior. Show an edge case if it
changes the caller's decision.

**For docstrings**, keep the contract available in editor hover. Follow
[PEP 257](https://peps.python.org/pep-0257/) and the
[Google Python style guide](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings):
one-line summary, then `Args:`, `Returns:` or `Yields:`, `Raises:` and class
`Attributes:` as applicable. Put walkthroughs and diagrams in Markdown.
For `MetadataRetriever`, update [the schema definitions](../src/vordb/retrievers/schemas.py)
and run `python _tools/render_schema_docs.py` from the package root to regenerate
the column descriptions.

## Draw the pipeline

1. Show the whole **relevant path**, from input to reader. Keep stage names
   stable across pages. Label arrows with what moves or what triggers the step.
2. Put **You are here** inside one node. Repeat the key relationship in text
   next to the diagram. Include `accTitle` and `accDescr` in Mermaid flowcharts.
   The reader must be able to follow the path without color or a renderer.
3. Choose the visual that answers the question. Use a flowchart for handoffs,
   a sequence diagram for call order, or a decision table for competing outcomes.
   Label whether arrows mean data flow, calls or stored graph edges.

For spatial pages, distinguish a point from a footprint. Name coordinate order,
units, resolution and the denominator of any share. For example, a polity's
share of a cell and a cell's share of an asset answer different questions.
Label estimates and derived values at the point of use.

## Worked example

### `Data.identity()`: recognize a corrected observation

Use `record.identity()` to see which fields identify an observation. A corrected
reading can have the same identity and different content.

**You are here: record construction.** [`Data.__init__`](../src/vordb/data.py)
calls `identity()` and combines the result with the dataset to build the lookup
key. When you save, [`GraphWriter.save`](../src/vordb/graph/writer.py) uses
that key to find the record and the content hash to decide whether to write.

```mermaid
flowchart TD
    accTitle: How a reading reaches the graph
    accDescr: Data builds a key from the dataset and identity fields. The writer checks the key and hash. Only new or changed records are written. GraphReader reads stored records.
    Input["Source reading"] -->|construct| Here["You are here: Data.identity()"]
    Here -->|identity fields| Key["Dataset + fields = identity_key"]
    Key -->|on save| Writer["GraphWriter.save"]
    Input -->|content hash via Data| Writer
    Writer -->|insert or update| DB[(ArcadeDB)]
    Writer -->|same key and hash| Skip["Skip the write"]
    DB -->|stored record| Reader["GraphReader.by_identity"]
```

**Try it offline.** With `vordb` installed, run this in Python. It constructs two
records in memory. It does not open a database connection.

```python
from vordb import Data


class Reading(Data):
    """One sensor reading identified by its source ID."""

    dataset = "demo_readings"
    identity_fields = ("reading_id",)

    def __init__(self, reading_id: int, value: float) -> None:
        self.reading_id = reading_id
        super().__init__({"reading_id": reading_id, "value": value})


original = Reading(7, 12.0)
corrected = Reading(7, 14.0)
print(corrected.identity())
print(original.identity_key == corrected.identity_key)
print(original.hash_value == corrected.hash_value)
```

```text
{'reading_id': 7}
True
False
```

The source still calls this reading `7`. Only its value changed. If you had
already saved the original, saving the correction would return `updated`.

| Stored key | Content hash | `GraphWriter.save()` returns |
| --- | --- | --- |
| Absent | No previous hash | `inserted` |
| Present | Same | `skipped` |
| Present | Different | `updated` |

**Contract.** `Data.identity(self) -> dict[str, Any]` returns the declared
identity fields. If none are declared, it derives fields from the supplied
space and time. The [key builder](../src/vordb/hashing.py) rejects an empty
identity. A declared field set to `None` raises `ValidationError` during
construction. Supply the missing identifier before constructing the record.

**Avoid putting `value` in `identity_fields`.** A correction would then get a
new key and insert another reading. Use an ID that stays stable across edits.

**Extend it.** Set each declared identity attribute before `super().__init__()`:
the constructor reads it immediately. A payload entry alone does not create
the attribute. When adding a record type, test that a correction preserves the
key and changes the hash. See [identity tests](../tests/test_data.py) and
[writer decisions](../tests/test_graph.py).

**Next:** Change the second ID to `8` and run the example again. The key
comparison now prints `False`.

## Review checks

- [ ] A newcomer can find the page, run the first example and recognize success.
- [ ] An experienced caller can find the signature, limits, errors and side effects by heading.
- [ ] A contributor can follow the caller, locate the change and identify the test that protects it.
- [ ] Run complete examples in the stated environment. Compare actual output with the page. Label excerpts and report any unverified example.
- [ ] Follow relative links, render diagrams and check the plain-text explanation. Remove stale claims and unresolved template prompts.

## Further guidance

- [Django: writing documentation](https://docs.djangoproject.com/en/6.0/internals/contributing/writing-documentation/) explains how to connect tutorials, topics and reference pages without repeating them.
- [Grafana: write for developers](https://grafana.com/docs/writers-toolkit/write/style-guide/write-for-developers/) supplies the API reference fields behind the template.
- [Google: code samples](https://developers.google.com/style/code-samples) covers copyable examples and how to mark omissions.
- [Mermaid flowcharts](https://mermaid.js.org/syntax/flowchart.html) and [accessibility syntax](https://mermaid.js.org/intro/syntax-reference.html#accessibility) cover labels, titles and descriptions.
- [W3C: complex images](https://www.w3.org/WAI/tutorials/images/complex/) explains how to provide an equivalent text description for a diagram.
