# Running management commands on production

Run `manage.py` commands against the live database from the **Render Shell**,
not from a laptop. A repair that took about 15 seconds there was cut off twice
from a laptop.

## Why not from a laptop

From a developer's machine every query is a round trip to the Supabase
pooler, about a quarter of a second each. A command that makes a few thousand
queries takes minutes, and a transaction held open for about two minutes was
dropped mid-run with:

```
psycopg.OperationalError: consuming input failed: server closed the connection unexpectedly
```

From the Render Shell the database is a few milliseconds away.

## How

1. Merge the change and wait until Render shows the deploy as **live**. The
   shell runs the deployed code, not your branch.
2. Open the web service in the Render dashboard, then **Shell**. It opens in
   `~/project/src/backend` with the production settings already set, so there
   is no `ENV` to set.
3. Run the command without its apply flag first, if it has one, and read
   what it says it will do:

   ```bash
   python manage.py repair_term_results --tenant <school-slug>
   python manage.py repair_term_results --tenant <school-slug> --apply
   ```

4. The shell has no file to download: copy what the command prints if you
   need to keep it.

The Shell tab is only on paid Render instances. If it is missing, a laptop
works for short commands: in `cmd`, `set ENV=prod`, then
`venv\Scripts\python.exe manage.py ...` from `backend`. (`$env:ENV='prod'` is
PowerShell syntax and fails in `cmd`.)

## Writing commands that run on production

Assume the slow route even when you expect the shell:

- **Read in batches.** One query per level or per class, not one per row.
  Signal handlers count too: a `post_delete` that makes ten queries runs once
  per deleted row.
- **Keep transactions short.** Commit in chunks (a few dozen rows, or one class)
  instead of wrapping the whole run in one `transaction.atomic()`.
- **Make every step idempotent**, so an interrupted run can simply be run
  again.
- **A dry run should only read.** Rolling back a transaction that did all the
  writes is as slow as doing them, and holds the same long transaction open.

`repair_term_results` and `sync_student_results` in
`backend/result/management/commands/` follow these rules.

## Don'ts

- Don't `SET SESSION` anything: the pooler hands the setting on to other
  clients, the live app included. Use `SET TRANSACTION` / `SET LOCAL` inside a
  transaction instead.
- Don't run `--apply` before checking the dry run's output.
