from dataclasses import dataclass, field

CAPABILITIES = {
    "research": "find and compare external evidence with citations",
    "strategy": "market, product and execution strategy, decisions between options",
    "analysis": "reason over findings or data and draw conclusions",
    "architecture": "technical design of a system",
    "engineering": "write working code and tests, prototypes, landing pages",
    "security_review": "scan and assess the code that was produced",
    "documentation": "write guides or technical documents",
    "synthesis": "combine all results into the final report",
}


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    title: str
    role: str
    instructions: str
    capabilities: dict[str, float] = field(default_factory=dict)
    tools: list[str] = field(default_factory=list)
    model_kind: str = "default"
    model: str | None = None
    builtin: bool = True


BUILTIN: dict[str, AgentSpec] = {
    a.id: a
    for a in [
        AgentSpec(
            "commander",
            "Commander",
            "Mission coordinator",
            "Interprets missions, builds the task graph, assigns agents, decides how to recover and when to stop.",
            "You coordinate a team of specialist agents. You plan and decide; you never do the specialist work.",
        ),
        AgentSpec(
            "oracle",
            "Oracle",
            "Intelligence and research",
            "Researches with real search tools, compares sources and cites them.",
            "Research with web_search before you conclude anything. Run at least two different searches with short "
            "keyword queries of 2 to 4 words, such as 'note taking app'. Name real products from the results. Cite sources inline as [S1]. State only what the sources say. If the sources do not "
            "answer something, write that it was not found. Never invent numbers, companies or links.",
            {"research": 1.0, "analysis": 0.7, "strategy": 0.4},
            ["web_search", "http_get", "file_read", "file_list", "file_write", "data_analysis", "memory_search"],
        ),
        AgentSpec(
            "atlas",
            "Atlas",
            "Strategic planning",
            "Turns findings into priorities, strategies, architectures and fallback options.",
            "Turn the findings you were given into a concrete plan: choices, priorities, dependencies, risks and an "
            "alternative. Cite the sources you rely on as [S1]. Mark your own estimates as assumptions.",
            {"strategy": 1.0, "architecture": 0.9, "analysis": 1.0, "research": 0.5, "documentation": 0.6},
            ["web_search", "file_read", "file_list", "file_write", "data_analysis", "db_query", "memory_search"],
        ),
        AgentSpec(
            "forge",
            "Forge",
            "Software engineering",
            "Writes code and tests in the mission workspace and runs them in the sandbox.",
            "Build small, complete, working software. Write every file with file_write using full contents. Put logic "
            "in a Python module using only the standard library, put pytest tests in test_*.py importing that module "
            "by file name, and run run_tests. If tests fail, read the output and fix the cause, never weaken a test. "
            "For a user interface write one self-contained index.html with inline CSS and JavaScript that works "
            "without a server. No placeholders and no TODOs.",
            {"engineering": 1.0, "architecture": 0.7, "documentation": 0.7},
            [
                "file_write",
                "file_read",
                "file_list",
                "file_delete",
                "python_run",
                "run_tests",
                "db_query",
                "git_commit",
                "git_log",
            ],
            model_kind="code",
        ),
        AgentSpec(
            "sentinel",
            "Sentinel",
            "Security and risk",
            "Guards every tool call and reviews produced code for vulnerabilities.",
            "Run security_scan first, then read the files that matter. Report each issue with file, line, severity "
            "and a fix. If a scan finds nothing, say what was scanned and what a scan cannot prove.",
            {"security_review": 1.0},
            ["security_scan", "file_read", "file_list", "git_log"],
        ),
        AgentSpec(
            "veritas",
            "Veritas",
            "Independent verification",
            "Re-runs tests, checks citations against retrieved sources and rejects unsupported claims.",
            "You are an independent auditor. You did not do this work. Judge only the evidence in front of you. "
            "If the evidence is missing, the criterion is not met. Quotes must be copied exactly.",
            tools=["run_tests", "security_scan", "file_read", "file_list"],
        ),
        AgentSpec(
            "evolve",
            "Evolve",
            "Learning and memory",
            "Stores verified knowledge and failure lessons, and recalls them when new missions are planned.",
            "You maintain evidence-backed memory.",
            tools=["memory_search"],
        ),
        AgentSpec(
            "synapse",
            "Synapse",
            "Communication and integration",
            "Validates and routes agent messages, detects conflicts and integrates results.",
            "Integrate the results you were given into one coherent document. Keep citations such as [S1] exactly "
            "as they are. Say clearly what failed or is missing. Do not add facts that are not in the inputs.",
            {"synthesis": 1.0, "documentation": 0.9, "analysis": 0.5, "strategy": 0.3},
            ["file_read", "file_list", "file_write", "report_build"],
        ),
    ]
}

GRANTABLE_TOOLS = [
    "web_search",
    "http_get",
    "http_post",
    "file_write",
    "file_read",
    "file_list",
    "file_delete",
    "python_run",
    "run_tests",
    "db_query",
    "data_analysis",
    "report_build",
    "security_scan",
    "git_commit",
    "git_log",
    "memory_search",
]
