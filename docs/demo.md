# Demo walkthrough

1. Start NEXUS with `NEXUS_DEMO_ENABLED=true` and choose **Enter with the demo account**.
2. On the overview, choose **The Autonomous Startup Factory**. Turn on **Inject a controlled failure**.
3. Launch. Commander's plan appears as a task graph, and independent research tasks run at the same time.
4. Watch the recovery. The first web searches are forced to time out. Each one is labelled as injected in the trace, and the agent retries or Commander reassigns the task.
5. Open a task to see its tool calls, the messages between agents and the decision of Veritas with quotes.
6. When it ends, open the report. The verification record at the end is computed from the database, including what failed.
7. Use **Replay** to step through the mission again.

On a CPU the full mission is slow. Run it in advance and present the finished mission, then launch a small one live. **Evidence brief** is the shortest.

A mission marked **Partial** finished with gaps. The report lists them.
