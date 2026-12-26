# Background research (first bounded agent)

FRIDAY has a single-slot research worker. The queue is created only when used; there is no idle polling thread at startup. It stores task state and source titles/URLs in private SQLite `.data/background_jobs.db`.

## Voice or text

- "Research Python API documentation in the background": queue a job.
- "Background status": view the five most recent jobs.
- "Background result 1": display source titles and URLs from job 1.
- "Pause background tasks": stop claiming additional work in this process.
- "Resume background tasks": resume queued jobs when allowed.
- "Cancel background task 1": cancel queued work. For a running job, discard its eventual result; its in-flight network request may finish.

The worker uses a separate instance of the existing bounded research provider. It never launches an application, accesses the foreground mouse, executes shell commands, runs arbitrary code, or auto-deploys anything. Live requests send only the explicitly asked research query to the configured provider and are subject to the existing research enable switch and real-execution/search permission. The queue has at most ten active entries; one worker claim across processes at a time.

If the resource policy denies live research (gaming/entertainment mode, insufficient RAM, high CPU), requests stay queued and retry their admission after five seconds, not their actual search. Switch to developer or agent mode to allow research again. Failed requests are not silently retried; submit a new explicit request. A terminated process's running job is marked interrupted, not automatically replayed. Pending jobs persist and are resumed only by an explicit enqueue or resume command after restarting; running reads cannot always be interrupted mid-request. Pause is process-local, so use one CLI/dashboard owner for the assistant.

This is an initial typed research agent, not autonomous project building. Coding, unrestricted shell execution, browser workflows and automatic Git deployment require separate scoped tool implementation and validation.
