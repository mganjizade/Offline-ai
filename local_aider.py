"""Keep Aider's Python HTTP requests local and ignore project-supplied configuration."""
import os
import socket
import sys


def local_only(event, args):
    if event == 'socket.connect' and args[0].family in (socket.AF_INET, socket.AF_INET6):
        if args[1][:2] != ('127.0.0.1', 8080):
            raise PermissionError('Local Aider only connects to 127.0.0.1:8080')


sys.addaudithook(local_only)
from aider import main as app

# Aider also searches the current project and home even with --env-file.
# Keep the wrapper's explicit settings and credentials authoritative.
parser_factory = app.get_parser
app.get_parser = lambda defaults, git_root: parser_factory([], git_root)
app.load_dotenv_files = lambda *args, **kwargs: []
app.generate_search_path_list = lambda name, git_root, explicit: [explicit] if explicit else []
failures = []
context_errors = []
if os.environ.get("LOCAL_AIDER_PROJECT"):
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import project_review
    project = Path(os.environ["LOCAL_AIDER_PROJECT"])
    from project_work import Work
    import project_tools
    work = Work(project, Path(os.environ["LOCAL_AIDER_HISTORY"]))
    memory = None
    record = None
    if os.environ.get("LOCAL_AIDER_MEMORY"):
        import project_memory
        memory = project_memory.Memory(project, Path(os.environ["LOCAL_AIDER_MEMORY"]))
        record = project_memory.enable(memory)
    project_review.enable(project, record, work)
    project_tools.enable(work, memory, os.environ["LOCAL_AIDER_MODEL"], record,
                         bool(os.environ.get("LOCAL_AIDER_RAG")))
    if os.environ.get("LOCAL_AIDER_SANDBOX"):
        import project_sandbox
        project_sandbox.enable(project)
    import project_context
    context_errors = project_context.enable()
    if os.environ.get("LOCAL_AIDER_FIX"):
        import project_cycle
        failures = project_cycle.enable(work, int(os.environ["LOCAL_AIDER_FIX"]), memory, record)
    if os.environ.get("LOCAL_AIDER_CHANNEL"):
        import desktop_io
        desktop_io.attach(int(os.environ["LOCAL_AIDER_CHANNEL"]))
    if "--no-git" in sys.argv:
        app.get_git_root = lambda: None
elif os.environ.get("LOCAL_AIDER_ASK"):
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from project_harness import enable_questions
    enable_questions(os.environ["LOCAL_AIDER_ASK"])
status = app.main()
raise SystemExit(status or (1 if (failures or context_errors) and any(arg.split("=")[0] == "--message" for arg in sys.argv) else 0))
