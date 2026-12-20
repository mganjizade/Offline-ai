"""Private, line-framed channel for the Qt client. Ordinary output is never a prompt."""

import json
import os
import secrets
import sys

channel = None


def connect(fd=None):
    global channel
    if fd is None:
        fd = os.dup(1)
        os.dup2(2, 1)
    channel = os.fdopen(fd, "w", encoding="utf-8")
    return fd


def emit(kind, text, **fields):
    if channel:
        print(
            json.dumps(dict(kind=kind, text=text, **fields), ensure_ascii=False),
            file=channel,
            flush=True,
        )


def show_sources(locations):
    emit("sources", "", files=locations)


def approved(kind, preview):
    token = secrets.token_hex(16)
    emit("approval", preview, action=kind, token=token)
    try:
        answer = json.loads(sys.stdin.readline())
    except (ValueError, OSError):
        return False
    return isinstance(answer, dict) and answer.get("token") == token and answer.get("yes") is True


def attach(fd):
    from aider.coders.base_coder import Coder
    from aider.io import InputOutput

    connect(fd)
    stream = Coder.show_send_output_stream
    report = Coder.show_usage_report
    error = InputOutput.tool_error

    def stream_to_ui(coder, completion):
        def chunks():
            for chunk in completion:
                if chunk.choices:
                    message = getattr(chunk.choices[0].delta, "content", None)
                    if message:
                        emit("chunk", message)
                yield chunk

        yield from stream(coder, chunks())

    def usage(coder):
        emit(
            "stats",
            str(coder.message_tokens_received),
            sent=coder.message_tokens_sent,
            rate=getattr(coder, "last_rate", ""),
        )
        return report(coder)

    def notify(io, message, *args, **kwargs):
        emit("error", str(message))
        return error(io, message, *args, **kwargs)

    # Prompts from the text field must never become Aider or shell commands.
    Coder.preproc_user_input = lambda coder, message: message
    Coder.show_send_output_stream = stream_to_ui
    Coder.show_usage_report = usage
    InputOutput.tool_error = notify
    InputOutput.confirm_ask = lambda *args, **kwargs: False
