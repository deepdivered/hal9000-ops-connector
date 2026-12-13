"""Claude Code job tools for the hal9000 connector (Ed's rule: use it for big jobs, whenever Claude judges a job is big).

ask_claude_code starts ONE headless Claude Code run (model Opus) on hal9000 for a big job.
It goes through the approval service like run_command, so Ed taps Approve once for the whole task.
claude_code_status is look-only (it only reads the job's files) and never needs a tap.
The runner script is tools/claude-code/cc-job in /portainer/Files/AppData/Config/hal9000-ops/ (copy of ops/host/cc-job)."""
import re
import secrets
import time

BASE = "/portainer/Files/AppData/Config/hal9000-ops"
CC_JOB = f"{BASE}/tools/claude-code/cc-job"
JOBS = f"{BASE}/tmp/cc"
EOF_MARK = "CC_TASK_EOF"
MAX_TASK = 8000
ID_RE = re.compile(r"^cc[0-9a-f-]{6,40}$")

DESC_ASK = (
    "Hand ONE big job to Claude Code (Opus) running headless on hal9000. Ed's rule: use it for big jobs, whenever you "
    "judge the job is big (many steps or files, a build, a long fix-and-test loop, a large rebuild, work that would take "
    "many approval taps or exceed the command size limits). Do NOT use it for small jobs: single commands, lookups, "
    "config tweaks, restarts or anything run_command does fine. Ed taps Approve once for the whole task; inside the job "
    "Claude Code works on its own with no per-command approvals, so write a complete task: goal, folders, ports, image "
    "tags, constraints (pin tags, Postgres not SQLite, secrets in credentials files, protected containers "
    "ubooquity-companion/Ubooquity/caddy untouched) and what to report. It cannot ask questions mid-run. "
    "It returns a job id at once; follow progress with claude_code_status. Long jobs are normal (no 5 minute limit)."
)


class CCError(Exception):
    pass


def new_id():
    return "cc" + time.strftime("%m%d%H%M") + "-" + secrets.token_hex(3)


def build_start_command(job_id, task):
    task = str(task or "").strip()
    if not ID_RE.match(job_id):
        raise CCError("bad job id")
    if len(task) < 40:
        raise CCError("The task is too short. Describe the goal, folder, ports, constraints and what to report.")
    if len(task) > MAX_TASK:
        raise CCError(f"The task is {len(task)} characters; keep it under {MAX_TASK}. Put long specs in a file in the temp folder and refer to it.")
    if "\x00" in task or any(line.strip() == EOF_MARK for line in task.splitlines()):
        raise CCError("The task contains characters that are not allowed.")
    return f"sudo -H -u claude-code {CC_JOB} start {job_id} <<'{EOF_MARK}'\n{task}\n{EOF_MARK}"


def status_commands(job_id):
    if not ID_RE.match(job_id or ""):
        raise CCError("That is not a valid job id (it looks like cc12121705-ab12cd).")
    d = f"{JOBS}/{job_id}"
    return [("exit code", f"cat {d}/exit"), ("progress", f"tail -n 30 {d}/progress.log"), ("output", f"tail -c 4000 {d}/out.log")]


def register(server, _j):
    import shell
    if not shell.ENABLED:
        return

    @server.tool(description=DESC_ASK)
    def ask_claude_code(task: str, job_name: str, reason: str) -> str:
        """job_name = a short name for the job (shown on the approval page). reason = one plain sentence for Ed on why this job is big."""
        try:
            job_id = new_id()
            cmd = build_start_command(job_id, task)
            why = f"Claude Code (Opus) big job \"{str(job_name)[:80]}\": {str(reason)[:300]}"
            undo = f"sudo -H -u claude-code {CC_JOB} stop {job_id}"
            r = shell.request(cmd, why, undo)
            out = shell.wait(r["id"])
            out["job_id"] = job_id
            out["next"] = f"If started, follow it with claude_code_status job_id={job_id}. Its undo commands will be in {JOBS}/{job_id}/undo.txt."
            return _j(out)
        except (CCError, shell.ShellError) as e:
            return f"Error: {e}"

    @server.tool()
    def claude_code_status(job_id: str) -> str:
        """Look-only: exit code (empty until the job ends), the last progress lines and the end of the output of a Claude Code job. Never needs a tap."""
        try:
            res = {}
            for label, cmd in status_commands(job_id):
                r = shell.request(cmd, "Read a Claude Code job's status files", "no undo needed")
                st = shell.wait(r["id"], 20)
                res[label] = (st.get("result") or {}).get("stdout") or (st.get("result") or {}).get("stderr") or st.get("status")
            res["finished"] = bool(str(res["exit code"]).strip().isdigit())
            return _j(res)
        except (CCError, shell.ShellError) as e:
            return f"Error: {e}"
