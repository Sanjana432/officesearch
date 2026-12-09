# Engineering walkthrough

## Reproduce the comparison

Use the [README setup](README.md) to start the bundled demo and run the checks.

Run a quoted phrase and the same individual words. Inspect the text of a top result and change the query limit.

## Verify the result

The sample yields two phrase matches and three unquoted matches. The document view must agree with the returned result ID and title.

## Explain the tradeoff

SQLite FTS5 gives a compact single-host index. Versioned incremental updates and explicit tokenization matter when extending it to more sources or languages.
