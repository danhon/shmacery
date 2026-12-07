# Shmacery

Shmacery is a local browser workbench for Tracery grammars. Generate a draft from a repeatable seed, follow its expansion tree, and inspect the JSON5 rule that supplied each choice.

## Run the demo

With [uv](https://docs.astral.sh/uv/) and Python 3.11 or later, run this from the repository:

```sh
uv run --locked shmacery
```

Open [http://127.0.0.1:38480](http://127.0.0.1:38480). The bundled Night Market grammar shows how to bind a value once and use it in several places.

You can also install from the checkout into a Python virtual environment with `python -m pip install .` and then run `shmacery`. The browser UI and demo files are included in the installed package.

- **Draft lab** generates seeded drafts, shows their expansion trees, and lets you accept or reject drafts. Reviews stay in the current browser and can be exported as JSON.
- **Draft animation** plays the expansion in order. **Mad Libs** lets you reveal each blank yourself. Both show the actual alternatives for each rule.
- **Explore the tree** searches rule names and values, navigates the full expansion, and connects each saved value to the places that reuse it.
- **Source & lint** shows rule definitions with file and line locations, flags missing rules and other lint findings, and identifies repeated choices that affect weighting.
- **Length report** samples seeded drafts and measures the longest part of each draft. Set `--samples` to adjust the sample size.

## Open your own grammar

Shmacery accepts JSON or JSON5 grammar objects with an `origin` rule. Use Tracery tags, actions, and its built-in English modifiers.

```sh
uv run --locked shmacery --grammar path/to/grammar.json5
```

Add `--threaded` to treat each nonempty output line as a separate part. Use `python -m tracery_workbench` as an alternative to the `shmacery` command in an environment with the project installed.

## Organize a grammar across files

A JSON5 project manifest lets you load multiple grammars and share corpora across them.

```json5
{
  'night-market': {
    directory: 'grammars',
    grammar_json: 'market.json5',
    corpora: ['places.json5', 'vendors.json5'],
  },
  'field-notes': {
    grammar_json: 'notes.json5',
    threaded: true,
  },
}
```

```sh
uv run --locked shmacery --config path/to/projects.json5 --project field-notes
```

Paths are relative to the manifest. Inside each project, `directory` defaults to the manifest's directory. The primary grammar loads first, then the corpora load in their listed order. If two files define the same rule, the last definition supplies its choices and source location. Rule order and repeated choices within a rule are preserved.

The `corpora` field can also be an object with a manifest-relative `corpora_directory` and a `corpora_files` array. The optional `threaded` setting defaults to `false`.

## Compare variations of a conversation

Give related threaded projects the same `comparison_group`. Each can load its own corpus for inputs such as the weather reading. A `focus_rule` names the rule that chooses a family. For example, a grammar with `exchange: ['#clock_check#', '#awkward_exit#']` can use this manifest.

```json5
{
  cold: {grammar_json: 'dialogue.json', corpora: ['cold.json'], threaded: true,
         comparison_group: 'mornings', focus_rule: 'exchange'},
  mild: {grammar_json: 'dialogue.json', corpora: ['mild.json'], threaded: true,
         comparison_group: 'mornings', focus_rule: 'exchange'},
}
```

In **Compare projects**, enter a seed and choose **Run seed** to read every project's thread in manifest order. An identical opening appears once above the replies. When the openings differ, each appears in its own thread. Select a project title to inspect that draft's expansion tree.

Choose a **Family** and run the seed to pin that branch while generating the rest of the draft normally. **All families** uses the grammar's original weights, including repeated choices. The focus rule takes direct tags naming existing rules, such as `#awkward_exit#`. To compare a focused family, include it in each project in the group. After editing a grammar or corpus, restart Shmacery and reopen the seeded URL.

## Run the tests

```sh
uv run --locked python -m unittest discover -s tests -v
```
