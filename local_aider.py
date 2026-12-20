"""Keep Aider's Python HTTP requests local and ignore project-supplied configuration."""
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
raise SystemExit(app.main())
