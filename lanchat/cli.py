"""
lanchat/cli.py - diem khoi dong (NGUOI B giu, ca hai cung sua phan lenh cua minh)

Chay:
    python -m lanchat --name Quang --port 5001
    python -m lanchat --name Minh  --port 5002            (cua so thu 2, cung may)
    python -m lanchat --name Huy   --port 5003 --bcast 127.255.255.255   (khong co mang)
"""
import argparse

from . import chat
from . import discovery
from . import filetransfer
from . import protocol
from . import state
from . import ui

HELP = """Commands:
  /list                     show online users
  /chat <name|number>       open a chat
  <any text>                send a message to the current partner
  /send <file>              send a file to the current partner
  /leave                    close the current chat
  /status <online|away>     change your status
  /help                     show this help
  /quit                     exit"""


def handle(line: str) -> bool:
    """Xu ly 1 dong nguoi dung go. Tra ve False khi /quit."""
    line = line.strip()
    if not line:
        return True
    if not line.startswith("/"):
        chat.send_text(line)
        return True

    cmd, _, arg = line.partition(" ")
    arg = arg.strip()

    if cmd == "/list":                                     # A
        peers = discovery.get_peers()
        if not peers:
            ui.info("No one online yet")
        for i, p in enumerate(peers, 1):
            ui.show(f"  {i}. {p.name:<10} ({p.ip}:{p.tcp_port})  {p.status}")
    elif cmd == "/chat" and arg:                           # B
        peer = discovery.find_peer(arg)
        if peer is None:
            ui.error(f"No online user '{arg}'. Use /list")
        else:
            chat.open_chat(peer)
    elif cmd == "/send" and arg:                           # A
        with state.lock:
            partner = state.current_partner
        peer = discovery.find_peer(partner) if partner else None
        if peer is None:
            ui.error("Open a chat first with /chat <name>")
        else:
            filetransfer.send_file(peer, arg.strip('"'))
    elif cmd == "/leave":                                  # B
        chat.leave()
    elif cmd == "/status" and arg in ("online", "away"):   # A
        discovery.set_status(arg)
        ui.info(f"Status set to {arg}")
    elif cmd == "/help":
        ui.show(HELP)
    elif cmd == "/quit":
        return False
    else:
        ui.error("Unknown command or missing argument. Type /help")
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--bcast", default="255.255.255.255")
    args = ap.parse_args()

    try:
        protocol._validate_name(args.name)
    except ValueError as e:
        ap.error(str(e))

    state.my_name = args.name
    state.my_tcp_port = args.port

    with ui.screen():
        chat.start_acceptor(args.port)
        discovery.start(args.bcast)
        ui.info("Type /help for commands")
        while True:
            try:
                line = ui.prompt()
            except (KeyboardInterrupt, EOFError):
                break
            if not handle(line):
                break

        state.running = False
        chat.close_all()
        discovery.stop()
    print("[*] Bye!")


if __name__ == "__main__":
    main()
