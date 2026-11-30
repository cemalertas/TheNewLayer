# Connector fixtures

Real answers captured with `uv run tnl fetch "<url>" --out tests/connectors/fixtures/<name>`,
then trimmed by hand to at most 3 records and 30 KB with their structure kept. Tests read
these files; they never use the network.

One line per file: the file name, the URL as requested (no key, no contact address), the
capture date, and what was trimmed. When a field name in a capture differs from the plan, the
capture wins and the difference is noted here.

| File | URL | Captured | Trimmed |
|---|---|---|---|
