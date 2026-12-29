"""Run the local BioSeeki Draw connector."""
import argparse
import hmac
from pathlib import Path
from .bridge import create


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel", choices=["codex","deepseek","workbuddy"], default="codex")
    parser.add_argument("--codex-app", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--root", type=Path, default=Path.home()/"Projects"/"DrawFigures")
    parser.add_argument("--data-dir", type=Path, default=Path.home()/".local/share/bioseeki_draw/paired")
    parser.add_argument("--transport", choices=["stdio","streamable-http"], default="stdio")
    parser.add_argument("--http-token-file", type=Path)
    parser.add_argument("--http-port", type=int)
    args = parser.parse_args()
    server = create(args.root, args.data_dir, args.panel)
    if args.transport == "stdio":
        server.run(transport="stdio")
        return
    if args.panel != "workbuddy" or not args.http_token_file or not 1024 <= (args.http_port or 0) <= 65535:
        parser.error("The WorkBuddy connector requires a private token and unprivileged local port.")
    from .pair import load_http_token
    import uvicorn
    from starlette.responses import JSONResponse
    expected = ("Bearer " + load_http_token(args.http_token_file)).encode()
    app = server.streamable_http_app(stateless_http=True, json_response=True)

    async def authenticated(scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            if not hmac.compare_digest(headers.get(b"authorization", b""), expected):
                return await JSONResponse({"error":"unauthorized"}, status_code=401)(scope, receive, send)
        await app(scope, receive, send)

    uvicorn.run(authenticated, host="127.0.0.1", port=args.http_port, access_log=False)


if __name__ == "__main__":
    main()
