# Scripts

Anything you do in editbrain a script can do, with the engine alone: no window opens. A script makes a project, ingests a folder, cuts a sequence by marks or by the words said, renders it.

The page to start from is `docs/api-start.md`, in the folder editbrain is installed in (or its source): each common job as a few lines of Python, each kept as a script in `python/recipes/` that runs by itself. `--help` on any of them says what it takes:

```
python/recipes/03_ingest.py --help
```

A script that works in the editbrain you have open changes the project you have open, as you would; one that starts an engine of its own (the first recipe) never touches yours.

For an AI assistant working with you in the app, see [AI in a production](help:task/ai-in-a-production).
