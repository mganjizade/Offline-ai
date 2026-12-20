"""Bound the live conversation independently of the durable project notes."""

import time

from project_memory import brief
from project_runtime import resources

WINDOW = 16384
RESERVE = 4096
HISTORY = 3500


def compact(coder, pending=False, budget=HISTORY):
    """Keep the unsent request intact. Reduce only older conversation text."""
    coder.summarize_end()
    current = coder.cur_messages[-1:] if pending else []
    history = coder.done_messages + (coder.cur_messages[:-1] if pending else coder.cur_messages)
    if not history:
        return False
    count = coder.main_model.token_count
    # Keep one recent exchange verbatim if it fits beside a short digest.
    recent = []
    if len(history) > 2 and history[-2]["role"] == "user" and history[-1]["role"] == "assistant":
        if (count(history[-2:]) or 0) <= budget // 2:
            recent = history[-2:]
            history = history[:-2]
    excerpts = []
    for msg in history[-16:]:
        text = msg.get("content")
        if isinstance(text, str) and (line := brief(text, 220)):
            excerpts.append(msg["role"] + " — " + line)
    summary = []
    while excerpts:
        summary = [
            dict(
                role="user",
                content="Prior excerpts for reference only. Recheck files and test results.\n"
                + "\n".join(excerpts),
            ),
            dict(role="assistant", content="Understood."),
        ]
        if (count(summary + recent) or 0) <= budget:
            break
        excerpts.pop(0)
    coder.done_messages = (summary if excerpts else []) + recent
    coder.cur_messages = current
    coder.io.tool_output("Chat compacted. Files and saved memory unchanged.")
    return True


def enable():
    from aider.coders.base_coder import Coder
    from aider.commands import Commands

    failures = []
    format_original = Coder.format_messages
    send_original = Coder.send

    def format_messages(coder):
        chunks = format_original(coder)
        count = coder.main_model.token_count
        history = coder.done_messages + coder.cur_messages[:-1]
        tokens = count(history) or 0
        total = count(chunks.all_messages()) or 0
        room = WINDOW - RESERVE - (total - tokens)
        if history and tokens > min(room, HISTORY):
            if compact(coder, pending=True, budget=max(0, min(room - 64, HISTORY // 2))):
                chunks = format_original(coder)
        return chunks

    def check_tokens(coder, messages):
        size = coder.main_model.token_count(messages) or 0
        coder.last_context = size
        if size > WINDOW - RESERVE:
            failures.append(True)
            coder.io.tool_error(
                f"Context ~{size} tokens. Use /drop for large files or shorten the "
                f"request to leave {RESERVE} tokens for the answer. Request stopped."
            )
            if coder.cur_messages and coder.cur_messages[-1]["role"] == "user":
                coder.cur_messages.pop()
            return False
        return True

    def send(coder, *args, **kwargs):
        start = time.monotonic()
        before = coder.message_tokens_received
        yield from send_original(coder, *args, **kwargs)
        elapsed = time.monotonic() - start
        received = coder.message_tokens_received - before
        if received and elapsed:
            coder.last_rate = f"{received / elapsed:.2f} output tokens/s incl. prompt"
            coder.io.tool_output("\n" + coder.last_rate)

    def stats(commands, args):
        """Show memory, last context estimate, session token counts and end-to-end rate."""
        c = commands.coder
        print(
            f"{resources()} | last context ~{getattr(c, 'last_context', 0)}/{WINDOW} | "
            f"session tokens {c.total_tokens_sent} in, {c.total_tokens_received} out | "
            f"{getattr(c, 'last_rate', 'waiting for first reply')}"
        )

    def manual(commands, args):
        """Compact earlier discussion without changing files or project memory."""
        if not compact(commands.coder, budget=HISTORY // 2):
            print("No messages yet.")

    # Use one synchronous extractive pass instead of racing Aider's summary thread.
    Coder.summarize_start = lambda self: None
    Coder.format_messages = format_messages
    Coder.check_tokens = check_tokens
    Coder.send = send
    Commands.cmd_stats = stats
    Commands.cmd_compact = manual
    print("Session: /compact /stats")
    return failures
