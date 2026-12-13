"""Rules for the Claude Code job tools. Needs no server:  python test_claude_code_tools.py"""
import claude_code_tools as c

failed = 0


def check(name, ok):
    global failed
    if not ok:
        failed += 1
    print(("ok   " if ok else "FAIL ") + name)


def raises(fn, *a):
    try:
        fn(*a)
    except c.CCError:
        return True
    return False


jid = c.new_id()
check("new id matches pattern", bool(c.ID_RE.match(jid)))
task = "Build a new container for X in folder Y on port 9000, pin tags, report URL. " * 2
cmd = c.build_start_command(jid, task)
check("command runs the job script as claude-code", cmd.startswith(f"sudo -H -u claude-code {c.CC_JOB} start {jid} <<'CC_TASK_EOF'\n"))
check("command ends with the heredoc marker", cmd.endswith("\nCC_TASK_EOF"))
check("task text is shown unchanged", task.strip() in cmd)
check("too short task refused", raises(c.build_start_command, jid, "do it"))
check("too long task refused", raises(c.build_start_command, jid, "x" * (c.MAX_TASK + 1)))
check("marker line inside task refused", raises(c.build_start_command, jid, task + "\nCC_TASK_EOF\nrm -rf /"))
check("bad id refused", raises(c.build_start_command, "x; rm -rf /", task))
check("status refuses bad id", raises(c.status_commands, "../../etc"))
cmds = [x[1] for x in c.status_commands(jid)]
check("status commands only cat/tail the job folder", all(x.split()[0] in ("cat", "tail") and f"/tmp/cc/{jid}/" in x for x in cmds))
check("description says big jobs, not containers only", "big job" in c.DESC_ASK and "container-build" not in c.DESC_ASK)
print("all good" if not failed else f"{failed} failed")
raise SystemExit(1 if failed else 0)
