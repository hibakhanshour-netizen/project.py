import socket
import threading
import json
import time
import os
from urllib.parse import urlparse, parse_qs

HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT") or 8080)
ONLINE_TIMEOUT = 10

messages = []
users = {}
active_connections = 0
lock = threading.Lock()

REASONS = {200: "OK", 204: "No Content", 400: "Bad Request",
           404: "Not Found", 409: "Conflict", 500: "Internal Server Error"}


def log(msg):
    t = time.strftime("%H:%M:%S")
    print(f"[{t}] [{threading.current_thread().name}] {msg}", flush=True)


def build_response(status, data=None):
    body = b"" if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
    headers = [
        f"HTTP/1.1 {status} {REASONS.get(status, 'OK')}",
        "Content-Type: application/json; charset=utf-8",
        f"Content-Length: {len(body)}",
        "Access-Control-Allow-Origin: *",
        "Access-Control-Allow-Methods: GET, POST, OPTIONS",
        "Access-Control-Allow-Headers: Content-Type",
        "Connection: close",
        "", "",
    ]
    return "\r\n".join(headers).encode("utf-8") + body


def recv_request(conn):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            return None
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1").split("\r\n")
    method, target, _version = lines[0].split(" ", 2)
    headers = {}
    for line in lines[1:]:
        k, _, v = line.partition(":")
        headers[k.strip().lower()] = v.strip()
    length = int(headers.get("content-length", 0))
    while len(body) < length:
        chunk = conn.recv(4096)
        if not chunk:
            break
        body += chunk
    return method, target, headers, body


def touch(username):
    if username:
        users[username] = time.time()


def route(method, target, body):
    url = urlparse(target)
    path = url.path
    query = parse_qs(url.query)

    if method == "OPTIONS":
        return 204, None

    # الصفحة الرئيسية (Render health check)
    if method in ("GET", "HEAD") and path == "/":
        return 200, {"status": "ok", "service": "chat server"}

    # POST /api/join
    if method == "POST" and path == "/api/join":
        try:
            username = json.loads(body or b"{}").get("username", "").strip()
        except json.JSONDecodeError:
            return 400, {"error": "Invalid JSON"}
        if not username:
            return 400, {"error": "username required"}
        with lock:
            now = time.time()
            if username in users and now - users[username] < ONLINE_TIMEOUT:
                return 409, {"error": "username already taken"}
            users[username] = now
        log(f"JOIN {username}")
        return 200, {"status": "joined", "username": username}

    # POST /api/send
    if method == "POST" and path == "/api/send":
        try:
            d = json.loads(body or b"{}")
        except json.JSONDecodeError:
            return 400, {"error": "Invalid JSON"}
        username = str(d.get("username", "")).strip()
        text = str(d.get("text", "")).strip()
        if not username or not text:
            return 400, {"error": "username and text required"}
        with lock:
            msg = {"id": len(messages) + 1, "username": username,
                   "text": text, "time": time.strftime("%H:%M:%S")}
            messages.append(msg)
            touch(username)
        log(f"MSG #{msg['id']} from {username}: {text}")
        return 200, msg

    # GET /api/messages?since=5&user=ali
    if method == "GET" and path == "/api/messages":
        try:
            since = int(query.get("since", ["0"])[0])
        except ValueError:
            return 400, {"error": "since must be a number"}
        user = query.get("user", [""])[0]
        with lock:
            touch(user)
            return 200, {"messages": [m for m in messages if m["id"] > since]}
[20/06/48 09:10 م] Hiba khanshour ~: # GET /api/users
    if method == "GET" and path == "/api/users":
        now = time.time()
        with lock:
            online = [u for u, t in users.items() if now - t < ONLINE_TIMEOUT]
        return 200, {"online": online}

    # GET /api/stats
    if method == "GET" and path == "/api/stats":
        with lock:
            return 200, {"active_connections": active_connections,
                         "total_messages": len(messages)}

    # أي مسار ثاني
    return 404, {"error": "Not found"}


def handle_client(conn, addr):
    global active_connections
    with lock:
        active_connections += 1
    try:
        conn.settimeout(10)
        req = recv_request(conn)
        if req is None:
            return
        method, target, headers, body = req
        log(f"{addr[0]}:{addr[1]} -> {method} {target}")
        status, data = route(method, target, body)
        conn.sendall(build_response(status, data))
    except Exception as e:
        log(f"ERROR {addr}: {e}")
        try:
            conn.sendall(build_response(500, {"error": str(e)}))
        except OSError:
            pass
    finally:
        conn.close()
        with lock:
            active_connections -= 1


def main():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(50)
    print(f"Server listening on {HOST}:{PORT}  (Ctrl+C to stop)")
    try:
        while True:
            conn, addr = server.accept()
            t = threading.Thread(target=handle_client, args=(conn, addr), daemon=True)
            t.start()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.close()


if name == "main":
    main()
