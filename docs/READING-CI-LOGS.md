# Reading a CI log without a token

The job page truncates a large step ("This step has been truncated due to its large size"), and the
API's log endpoint answers 403 "Must have admin rights to Repository" even on a public repo. Both
cost real time on 28 Dec, twice, while a red run sat there with its cause invisible.

The route that works, with the browser signed in:

1. Open the failing job: `https://github.com/<owner>/<repo>/actions/runs/<run_id>/job/<job_id>`.
2. Collect the log links from the page:
   `[...document.querySelectorAll("a")].map(a => a.getAttribute("href")).filter(h => /log|raw|download/.test(h))`
   One of them is `/commit/<sha>/checks/<check_run_id>/logs`.
3. Navigate to `https://github.com/<owner>/<repo>/commit/<sha>/checks/<check_run_id>/logs`. It
   redirects to a `productionresultssa*.blob.core.windows.net` URL serving `text/plain` - the whole
   job log, untruncated.
4. Read it with `document.body.innerText` and search for `FAIL:` / `ERROR:`, printing the block
   around the first hit.

That is how `dd051aa`'s red was named: one failure in 900 tests, in
`test_a_fast_preflight_says_ok_and_clears_its_pid_file`, caused by a generated document that had
gone stale. Before that the run had been red for twenty minutes with no visible cause.

The same trick reads a job's per-step conclusions from
`https://api.github.com/repos/<owner>/<repo>/actions/runs/<run_id>/jobs`, which needs no token.
