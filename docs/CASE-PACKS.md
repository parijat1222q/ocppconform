# Case packs

A case pack is a case set that lives outside this repository and is loaded at run time.
It exists for case sets that cannot be published with the suite - a set derived from a paid
standard, or one written under NDA for a customer - so the tool can run them while this
repository stays free of their text.

Nothing about a pack is special: its cases use the same decorator, the same context, the
same checks and the same reports as the built-in ones.

## What a pack is

A directory with a `pack.json` manifest and the Python modules it names:

```
my-pack/
  pack.json
  cases.py
```

```json
{
  "name": "acme-pre-cert",
  "protocol": "2.1",
  "part6_edition": 4,
  "modules": ["cases.py"]
}
```

| Key | Meaning |
| --- | --- |
| `name` | The pack's name, as the report records it. Required. |
| `protocol` | `2.0.1`, `2.1` or `1.6`. Required. |
| `part6_edition` | The Part 6 edition the cases belong to, when it matters. Optional. |
| `modules` | Files in the pack directory to import, in order. Required, at least one. |

A module registers cases with the same decorator the built-in ones use:

```python
from ocppconform.cases21 import case21

@case21(
    id="ACME_01_CS",
    title="The connector reports the state the vendor documents",
    purpose="...",
    assertions=("the connector reports Available",),
)
async def acme_01_cs(ctx) -> None:
    await ctx.cp.boot()
    ctx.check("the connector reports Available", True)
```

## Loading one

Any of these, and they combine:

- `run.case_packs` in the configuration file, a list of directories;
- `OCPPCONFORM_CASE_PACKS`, a `:`-separated list of directories;
- `--case-pack DIR` on `ocppconform run` and `ocppconform ci`, repeatable.

```sh
ocppconform run --protocol 2.1 --case-pack ~/packs/acme-pre-cert
OCPPCONFORM_CASE_PACKS=~/packs/acme-pre-cert ocppconform list --protocol 2.1
```

## What the report says

The report records every pack it loaded, under `run.case_packs`: its name, its path, its
protocol and the case ids it contributed. A report that ran with a pack therefore cannot be
read as the whole built-in set, and a report with an empty list ran the built-in cases only.

## When a pack is wrong

A pack that cannot be loaded stops the run with an error that names the pack and the reason -
a missing manifest, a module named but absent, an import that raised, or a pack that
registered no cases. It is never skipped quietly: a run that half-loaded a pack would report
on cases it never ran.

## What a pack is not

A pack cannot change the built-in cases, and it does not make this repository carry anything
from a document it may not publish. Keep the pack's own text - titles, requirements, case
lists - inside the pack, and keep the pack out of this tree.
