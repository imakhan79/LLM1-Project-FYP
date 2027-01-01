# Database setup

The schema is in `database/schema.sql`. It has already been applied to the
project's Supabase database. Follow these steps only for a **new, empty** project.

1. Open the Supabase dashboard and select the project.
2. Open **SQL Editor** and create a new query.
3. Paste all of `database/schema.sql` and click **Run**. It is one transaction, so
   an error leaves nothing half-created.
4. Open **Table Editor** and check that 15 tables are listed.
5. Put the project URL and publishable key in `.env.local`, then run
   `python -m scripts.diagnose`.

## Access control test

Paste `database/tests/rls_test.sql` into the SQL Editor and run it. It creates two
temporary users, tries to read and change one user's data as the other, and then
always cancels everything with an intentional error. The expected message is:

```
RLS TEST PASSED (everything was rolled back)
```

## Design

- Every row has a `user_id`. Policies allow access only when it equals the
  signed-in user's id.
- Composite foreign keys stop a row from being attached to another user's meeting.
- A trigger numbers summary versions, so earlier versions are kept.
- Sharing logs cannot be edited or deleted on their own. They are deleted with
  their meeting.
- The app uses only the publishable key. Never use the service role key or the
  database password in it.
